import pandas as pd
import re
import calendar
from decimal import Decimal
from django.utils import dateparse
from datetime import datetime, time, timedelta
from .models import Timesheet, Project, LeaveApplication


def is_timesheet_date_within_employment(employee, work_date):
    joining_date = getattr(employee, 'date_of_joining', None)
    relieving_date = getattr(employee, 'relieving_date', None)

    if joining_date and work_date < joining_date:
        return False
    if relieving_date and work_date > relieving_date:
        return False
    return True

def check_approved_leave(employee, date):
    """Check if there's an approved leave for the given date"""
    return LeaveApplication.objects.filter(
        employee=employee,
        start_date__lte=date,
        end_date__gte=date,
        status='approved'
    ).first()

def process_timesheet_file(file_obj, employee, ignore_employment_range=False):
    """
    Parses an uploaded timesheet file and creates/updates Timesheet records.
    Returns a summary dict with metadata: {
        'created': int, 'updated': int, 'errors': list, 'dates_processed': [],
        'metadata': {'month': int, 'year': int, 'present_days': int, 'leave_days': int, 'total_days': int}
    }
    """
    summary = {
        'created': 0, 
        'updated': 0, 
        'errors': [], 
        'dates_processed': [],
        'metadata': {
            'month': None,
            'year': None,
            'present_days': 0,
            'leave_days': 0,
            'total_days': 0
        }
    }
    
    def infer_order_from_date_token(d_str):
        """Infer token order from a date-like string: dmy, mdy, or None if ambiguous."""
        token = str(d_str).strip().replace('-', '/')
        match = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{2,4})$', token)
        if not match:
            return None
        first_num = int(match.group(1))
        second_num = int(match.group(2))
        if first_num > 12 and second_num <= 12:
            return 'dmy'
        if second_num > 12 and first_num <= 12:
            return 'mdy'
        return None

    # Helper to parse flexible date strings
    def parse_flex_date(d_str, preferred_order=None):
        token = str(d_str).strip()
        token = re.sub(r'\b(mon|tue|wed|thu|fri|sat|sun)(?:day)?\b', '', token, flags=re.IGNORECASE).strip()
        token = re.sub(r'\b(\d{1,2})(st|nd|rd|th)\b', r'\1', token, flags=re.IGNORECASE)
        token = token.replace('–', '/').replace('—', '/').replace('\u2013', '/').replace('\u2014', '/')

        # Extract the first date-like substring if the cell contains extra text/weekday
        date_match = re.search(r'(\d{1,2}[/-][A-Za-z]{3,9}[/-]\d{2,4})', token)
        if not date_match:
            date_match = re.search(r'(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})', token)
        if date_match:
            token = date_match.group(1)

        token = token.replace('-', '/').strip()

        # ISO-style forms are unambiguous.
        for fmt in ('%Y/%m/%d', '%Y-%m-%d'):
            try:
                return datetime.strptime(token, fmt).date()
            except ValueError:
                continue

        # Check standard format with word months (e.g. 01-Jun-26)
        for fmt in ('%d/%b/%y', '%d/%b/%Y', '%d-%b-%y', '%d-%b-%Y', '%d/%B/%y', '%d/%B/%Y', '%d-%B-%y', '%d-%B-%Y', '%b/%d/%y', '%b/%d/%Y', '%Y/%b/%d'):
            try:
                return datetime.strptime(token, fmt).date()
            except ValueError:
                continue

        match = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{2,4})$', token)
        if not match:
            try:
                if not str(d_str).strip().isdigit():
                    return pd.to_datetime(d_str).date()
            except Exception:
                pass
            return None

        first_num = int(match.group(1))
        second_num = int(match.group(2))
        year_num = int(match.group(3))
        if year_num < 100:
            year_num += 2000

        order_candidates = []
        if preferred_order == 'dmy':
            order_candidates = [('dmy', first_num, second_num), ('mdy', second_num, first_num)]
        elif preferred_order == 'mdy':
            order_candidates = [('mdy', second_num, first_num), ('dmy', first_num, second_num)]
        else:
            if first_num > 12:
                order_candidates = [('dmy', first_num, second_num), ('mdy', second_num, first_num)]
            elif second_num > 12:
                order_candidates = [('mdy', second_num, first_num), ('dmy', first_num, second_num)]
            else:
                # Ambiguous values like 02/07/2026 should not be guessed without a preference.
                return None

        for _, day_num, month_num in order_candidates:
            try:
                return datetime(year_num, month_num, day_num).date()
            except ValueError:
                continue
        return None

    def build_partial_date(first_part, second_part, year=None, candidate_dates=None, preferred_order=None):
        """Parse day/month or month/day tokens, preferring dates within the detected period."""
        try:
            first_num = int(first_part)
            second_num = int(second_part)
            target_year = int(year) if year else detected_year
        except (TypeError, ValueError):
            return None

        order_candidates = []
        if preferred_order == 'dmy':
            order_candidates = [('dmy', first_num, second_num), ('mdy', second_num, first_num)]
        elif preferred_order == 'mdy':
            order_candidates = [('mdy', second_num, first_num), ('dmy', first_num, second_num)]
        else:
            order_candidates = [('dmy', first_num, second_num), ('mdy', second_num, first_num)]

        years_to_try = [target_year]
        if candidate_dates:
            for y in sorted({d.year for d in candidate_dates}):
                if y not in years_to_try:
                    years_to_try.append(y)

        candidates = []
        for y in years_to_try:
            for _, day_num, month_num in order_candidates:
                try:
                    candidate = datetime(y, month_num, day_num).date()
                except ValueError:
                    continue
                if candidate not in candidates:
                    candidates.append(candidate)

        if not candidates:
            return None

        if candidate_dates:
            candidate_set = set(candidate_dates)
            for candidate in candidates:
                if candidate in candidate_set:
                    return candidate

            # Match by day/month from detected period even if parsed year differs.
            month_day_lookup = {(d.month, d.day): d for d in candidate_dates}
            for candidate in candidates:
                mapped = month_day_lookup.get((candidate.month, candidate.day))
                if mapped:
                    return mapped

        if preferred_order in ('dmy', 'mdy'):
            return candidates[0]

        if first_num > 12:
            return candidates[0]
        if second_num > 12 and len(candidates) > 1:
            return candidates[1]

        return candidates[0]

    def infer_order_from_weekday_tokens(line_text, year_hint):
        """Infer dd/mm vs mm/dd from tokens like '2/01 Sun' by weekday consistency."""
        weekday_map = {'mon': 0, 'tue': 1, 'wed': 2, 'thu': 3, 'fri': 4, 'sat': 5, 'sun': 6}
        matches = re.findall(r'(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\s*(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b', line_text, re.IGNORECASE)
        if len(matches) < 2:
            return None

        score = {'dmy': 0, 'mdy': 0}
        for first_str, second_str, year_str, weekday_str in matches:
            expected_weekday = weekday_map.get(weekday_str.lower())
            if expected_weekday is None:
                continue

            try:
                y = year_hint
                if year_str:
                    y = 2000 + int(year_str) if len(year_str) == 2 else int(year_str)

                first_num = int(first_str)
                second_num = int(second_str)

                try:
                    dmy_candidate = datetime(y, second_num, first_num).date()
                    if dmy_candidate.weekday() == expected_weekday:
                        score['dmy'] += 1
                except ValueError:
                    pass

                try:
                    mdy_candidate = datetime(y, first_num, second_num).date()
                    if mdy_candidate.weekday() == expected_weekday:
                        score['mdy'] += 1
                except ValueError:
                    pass
            except (TypeError, ValueError):
                continue

        if score['dmy'] > score['mdy']:
            return 'dmy'
        if score['mdy'] > score['dmy']:
            return 'mdy'
        return None
    
    # Helper to extract metadata from text
    def extract_metadata_from_text(text):
        """Extract present days and leave days from text content"""
        meta = {'present_days': None, 'leave_days': None}
        
        # Pattern: "Present Days: 5" or "Days Present: 5" or "Present: 5"
        present_match = re.search(r'(?:Present\s*Days?|Days?\s*Present)[\s:]+(\d+)', text, re.IGNORECASE)
        if present_match:
            meta['present_days'] = int(present_match.group(1))
        
        # Pattern: "Leave Days: 2" or "Days Leave: 2" or "Leaves: 2"
        leave_match = re.search(r'(?:Leave\s*Days?|Days?\s*Leave|Leaves)[\s:]+(\d+)', text, re.IGNORECASE)
        if leave_match:
            meta['leave_days'] = int(leave_match.group(1))
        
        return meta

    def parse_aligned_hour_row(line_text, expected_count):
        """Parse rows like '- 8h 0m 8h 0m ... 32h 0m' preserving day alignment."""
        text = str(line_text).replace('–', '-').replace('—', '-')
        hour_chunks = re.findall(r'\d+\s*h\s*\d+\s*m', text, re.IGNORECASE)
        if not hour_chunks:
            return []

        tokens = re.findall(r'(\d+\s*h\s*\d+\s*m|-)', text, re.IGNORECASE)
        parsed = []
        for token in tokens:
            t = token.strip()
            if t == '-':
                parsed.append(Decimal('0'))
                continue
            hm = re.match(r'(\d+)\s*h\s*(\d+)\s*m', t, re.IGNORECASE)
            if hm:
                h = Decimal(hm.group(1))
                m = Decimal(hm.group(2))
                parsed.append(h + (m / Decimal(60)))

        if not parsed:
            return []

        # Weekly rows often end with a total column (e.g., 32h 0m / 48h 0m).
        if len(parsed) == (expected_count + 1):
            parsed = parsed[:-1]

        # Some extracts drop the leading '-' placeholder and keep only day values + total.
        if expected_count and len(parsed) == expected_count and parsed[-1] > Decimal('16'):
            parsed = [Decimal('0')] + parsed[:-1]

        # Trim trailing totals so only day-wise values map to pending dates.
        if expected_count and len(parsed) > expected_count:
            parsed = parsed[:expected_count]

        return parsed

    try:
        filename = file_obj.name.lower()
        # print(f"DEBUG: Processing file: {filename}")
        
        # --- PDF HANDLING ---
        if filename.endswith('.pdf'):
            text_content = ""
            try:
                import pdfplumber
                with pdfplumber.open(file_obj) as pdf:
                    for page in pdf.pages:
                        text_content += page.extract_text() + "\n"
            except ImportError:
                 # Fallback to PyPDF2 or pypdf if pdfplumber not found
                 try:
                     import pypdf
                     reader = pypdf.PdfReader(file_obj)
                     for page in reader.pages:
                         text_content += page.extract_text() + "\n"
                 except ImportError:
                     try:
                         import PyPDF2
                         reader = PyPDF2.PdfReader(file_obj)
                         for page in reader.pages:
                             text_content += page.extract_text() + "\n"
                     except ImportError:
                         summary['errors'].append("PDF Parsing libraries (pdfplumber, pypdf) not installed.")
                         return summary

            # 1. Broad Year Scan (at the top of text)
            detected_year = datetime.now().year
            date_order_preference = None
            # Look for 4-digit years starting with 20
            years_found = re.findall(r'\b(20[12]\d)\b', text_content[:1000])
            if years_found:
                from collections import Counter
                detected_year = int(Counter(years_found).most_common(1)[0][0])
            
            # 2. Extract metadata from text
            text_meta = extract_metadata_from_text(text_content)
            
            # 3. Metadata Scan (Period) on PDF Text
            date_pattern = r'(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})'
            sep_pattern = r'\s*(?:to|-)\s*'
            period_regex = r'Period.*?' + date_pattern + sep_pattern + date_pattern
            match_period = re.search(period_regex, text_content, re.IGNORECASE)
            
            period_dates = []
            if match_period:
                d1_str = match_period.group(1)
                d2_str = match_period.group(2)

                inferred_order = infer_order_from_date_token(d1_str) or infer_order_from_date_token(d2_str)
                if inferred_order:
                    date_order_preference = inferred_order

                start_date = parse_flex_date(d1_str, preferred_order=date_order_preference)
                end_date = parse_flex_date(d2_str, preferred_order=date_order_preference)
                if start_date and end_date:
                    if start_date.year > 2000: detected_year = start_date.year
                    curr = start_date
                    while curr <= end_date:
                        period_dates.append(curr)
                        from datetime import timedelta
                        curr += timedelta(days=1)
                    if period_dates:
                        summary['dates_processed'].extend(
                            [d for d in period_dates if is_timesheet_date_within_employment(employee, d)]
                        )

            # 3. Row Parsing (Text Regex Strategy)
            # Pattern: 11/24 Mon ... 8h 0m
            # Or: 11/24 ... 8.0
            lines = text_content.split('\n')
            present_count = 0
            leave_count = 0
            
            # State for horizontal layouts
            pending_dates = []
            in_time_worked_section = False
            
            for line in lines:
                clean_line = line.strip()
                if not clean_line: continue
                lowered_line = clean_line.lower()

                if 'time sheet rate group' in lowered_line:
                    in_time_worked_section = False

                if lowered_line == 'time worked' or lowered_line.startswith('time worked '):
                    in_time_worked_section = True

                if 'st /hr' in lowered_line or 'st/hr' in lowered_line:
                    continue

                if date_order_preference is None:
                    inferred_from_weekday = infer_order_from_weekday_tokens(clean_line, detected_year)
                    if inferred_from_weekday:
                        date_order_preference = inferred_from_weekday
                
                # State 1: Look for Date Headers
                date_headers_raw = re.findall(r'(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?', clean_line)
                if len(date_headers_raw) >= 3:
                    new_dates = []
                    for first_str, second_str, y_str in date_headers_raw:
                        parsed_date = build_partial_date(
                            first_str,
                            second_str,
                            year=(2000 + int(y_str) if y_str and len(y_str) == 2 else int(y_str) if y_str else None),
                            candidate_dates=period_dates,
                            preferred_order=date_order_preference,
                        )
                        if parsed_date:
                            new_dates.append(parsed_date)
                    if new_dates:
                        pending_dates = new_dates
                        continue 
                
                # State 2: Look for Hours Row (if we have pending dates)
                hour_vals = []
                aligned_vals = parse_aligned_hour_row(clean_line, len(pending_dates)) if pending_dates else []
                hour_matches = re.findall(r'(\d+)h\s*(\d+)m', clean_line, re.IGNORECASE)
                
                if aligned_vals:
                    hour_vals = aligned_vals
                    # # print(f"DEBUG: Found aligned_vals: {hour_vals}")
                elif hour_matches:
                    hour_vals = [Decimal(h) + (Decimal(m)/60) for h, m in hour_matches]
                    # # print(f"DEBUG: Found hour_matches: {hour_vals}")
                else:
                    vals = re.findall(r'\b(\d+\.\d+|\d+)\b', clean_line)
                    # Simple heuristic: only pick if we have enough values that look like hours
                    candidate_hours = [Decimal(v) for v in vals if float(v) <= 24]
                    if pending_dates and len(candidate_hours) >= len(pending_dates):
                        hour_vals = candidate_hours[:len(pending_dates)]
                        # # print(f"DEBUG: Found candidate_hours: {hour_vals}")

                if hour_vals and pending_dates:
                    is_total_row = lowered_line.startswith('total')
                    is_dash_aligned_row = bool(aligned_vals) and clean_line.startswith('-')
                    is_time_worked_row = 'time worked' in lowered_line or 'variance' in lowered_line
                    
                    # # print(f"DEBUG: Row candidates found. is_total={is_total_row}, is_time={is_time_worked_row}, section={in_time_worked_section}")
                    
                    if not in_time_worked_section:
                         # Still process if it's clearly a total row even if section wasn't detected perfectly
                         if not is_total_row:
                             continue

                    if not (is_total_row or is_dash_aligned_row or is_time_worked_row):
                        continue

                    # print(f"DEBUG: Processing row: {clean_line[:60]}... with {len(hour_vals)} values")
                    count_to_match = min(len(hour_vals), len(pending_dates))
                    for i in range(count_to_match):
                        d_obj = pending_dates[i]
                        if not ignore_employment_range and not is_timesheet_date_within_employment(employee, d_obj):
                            continue

                        hrs = hour_vals[i]
                        if hrs > 24: continue

                        # Avoid overwriting existing work with 0 hours
                        existing = Timesheet.objects.filter(employee=employee, date=d_obj).first()
                        if existing and hrs == 0 and existing.hours_worked > 0:
                            continue

                        approved_leave = check_approved_leave(employee, d_obj)
                        if hrs > 0:
                            # If they worked, they are present, even if a leave was approved
                            if 0 < hrs <= 4: status = 'half_day'
                            else: status = 'present'
                            task_desc = f"PDF Import: {clean_line[:50]}"
                            worked_for, project = 'Timesheet PDF Upload', None
                        elif approved_leave:
                            # Only apply leave if they didn't work (hrs == 0)
                            status, hrs = 'leave', 0
                            task_desc = f"Leave: {approved_leave.leave_type.title()} - {approved_leave.reason}"
                            worked_for, project = "Leave", None
                        else:
                            # No work and no leave
                            status = 'leave'
                            task_desc = f"PDF Import (No Hours): {clean_line[:50]}"
                            worked_for, project = 'Timesheet PDF Upload', None
                        
                        # Auto-approve for non-internal employees (Contract/Consultants)
                        ts_status = 'pending'
                        if not employee.is_internal or (employee.employee_id and employee.employee_id.startswith('CONS-')):
                            ts_status = 'approved'

                        Timesheet.objects.update_or_create(
                            employee=employee, date=d_obj,
                            defaults={'hours_worked': hrs, 'attendance_status': status,
                                      'task_description': task_desc,
                                      'worked_for': worked_for, 'project': project,
                                      'status': ts_status}
                        )
                        summary['created'] += 1
                        if d_obj not in summary['dates_processed']: summary['dates_processed'].append(d_obj)
                    
                    # If this was a total row, we can clear pending_dates to avoid re-processing same week
                    if is_total_row:
                        pending_dates = []
                    continue

                # State 3: Fallback - Single line match (date and hours together)
                if any(kw in lowered_line for kw in ["submit", "approve", "period", "file"]):
                    continue

                if not in_time_worked_section:
                    continue
                
                single_match = re.search(r'(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?', clean_line)
                if single_match:
                    first_str, second_str, y_str = single_match.groups()
                    h_match = re.search(r'(\d+)h\s*(\d+)m', clean_line, re.IGNORECASE)
                    if not h_match:
                        h_match = re.search(r'\s+(\d+\.\d+|\d+)\s*$', clean_line)
                    
                    if h_match:
                        try:
                            if len(h_match.groups()) == 2:
                                hrs = Decimal(h_match.group(1)) + (Decimal(h_match.group(2))/60)
                            else:
                                hrs = Decimal(h_match.group(1))
                            if hrs > 24: continue 
                            parsed_year = 2000 + int(y_str) if y_str and len(y_str) == 2 else int(y_str) if y_str else None
                            d_obj = build_partial_date(
                                first_str,
                                second_str,
                                year=parsed_year,
                                candidate_dates=period_dates,
                                preferred_order=date_order_preference,
                            )
                            if not d_obj:
                                continue
                            if not is_timesheet_date_within_employment(employee, d_obj):
                                continue

                            # Check for approved leave first
                            approved_leave = check_approved_leave(employee, d_obj)
                            if approved_leave:
                                status = 'leave'
                                hrs = 0
                                task_desc = f"Leave: {approved_leave.leave_type.title()} - {approved_leave.reason}"
                                worked_for = "Leave"
                                project = None
                            else:
                                # Status mapping rule: any 0-hour entry is leave.
                                if 0 < hrs <= 4:
                                    status = 'half_day'
                                elif hrs > 0:
                                    status = 'present'
                                else:
                                    status = 'leave'
                                
                                task_desc = f"PDF Import: {clean_line[:50]}"
                                worked_for = 'Timesheet PDF Upload'
                                project = None
                            # Auto-approve for non-internal employees (Contract/Consultants)
                            ts_status = 'pending'
                            if not employee.is_internal or (employee.employee_id and employee.employee_id.startswith('CONS-')):
                                ts_status = 'approved'

                            Timesheet.objects.update_or_create(
                                employee=employee, date=d_obj,
                                defaults={'hours_worked': hrs, 'attendance_status': status,
                                          'task_description': task_desc,
                                          'worked_for': worked_for, 'project': project,
                                          'status': ts_status}
                            )
                            summary['created'] += 1
                            if d_obj not in summary['dates_processed']: summary['dates_processed'].append(d_obj)
                        except Exception as e:
                            print(f"Error processing timesheet line: {clean_line}", e)
                            pass
            
            # print(f"DEBUG: PDF Processing completed for {filename}. Created {summary['created']} entries.")
            # Skip Excel processing
            raise Exception("PDF_COMPLETE")

        # --- EXCEL/CSV HANDLING ---
        elif filename.endswith('.csv'):
            df = pd.read_csv(file_obj, header=None)
        elif filename.endswith('.xlsx'):
            df = pd.read_excel(file_obj, header=None, engine='openpyxl')
        elif filename.endswith('.xls'):
            try:
                df = pd.read_excel(file_obj, header=None, engine='xlrd')
            except ImportError:
                 df = pd.read_excel(file_obj, header=None)
        elif not filename.endswith('.pdf'):
             # Fallback for truly unsupported formats
            summary['errors'].append(f"Unsupported file format: {filename}")
            return summary

        # print(f"DEBUG: Processing Excel/CSV with {len(df)} rows")
        
        # --- Strategy 0: Global Metadata Scan (Fallback & Context) ---
        metadata_text = " ".join(df.head(20).astype(str).stack().tolist())
        # print(f"DEBUG: Metadata text (first 20 rows): {metadata_text[:500]}...") 

        period_dates = []
        date_order_preference = None
        
        # Robust Regex for "Period <Date> to <Date>"
        date_pattern = r'(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/-]\d{1,2}[/-]\d{4})'
        sep_pattern = r'\s*(?:to|-)\s*'
        period_regex = r'Period.*?' + date_pattern + sep_pattern + date_pattern
        
        match_period = re.search(period_regex, metadata_text, re.IGNORECASE)
        
        if match_period:
            try:
                d1_str = match_period.group(1)
                d2_str = match_period.group(2)

                inferred_order = infer_order_from_date_token(d1_str) or infer_order_from_date_token(d2_str)
                if inferred_order:
                    date_order_preference = inferred_order
                
                start_date = parse_flex_date(d1_str, preferred_order=date_order_preference)
                end_date = parse_flex_date(d2_str, preferred_order=date_order_preference)
                
                if start_date and end_date:
                    curr = start_date
                    while curr <= end_date:
                        period_dates.append(curr)
                        from datetime import timedelta
                        curr += timedelta(days=1)
                    
                    if period_dates:
                        summary['dates_processed'].extend(period_dates)
                        
            except Exception as e:
                print(f"Error parsing period dates: {e}")

        # Check for Month/Year in header text
        # Example: "Daily Time Sheet for the month January 2026"
        month_yr_regex = r'(?:month(?:\s+of)?|for)\s+([A-Z][a-z]+)\s+(\d{4})'
        match_my = re.search(month_yr_regex, metadata_text, re.IGNORECASE)
        if match_my:
            m_name = match_my.group(1).capitalize()
            y_val = match_my.group(2)
            try:
                # Convert month name to number
                month_num = list(calendar.month_name).index(m_name)
                summary['metadata']['month'] = month_num
                summary['metadata']['year'] = int(y_val)
                # print(f"DEBUG: Found Month/Year in header: {m_name} {y_val}")
            except: pass

        # Additional search for Month/Year in cell values (e.g. Month: 26-Jun or Month: Jun-26)
        if not summary['metadata']['month']:
            for r_idx, row in df.head(10).iterrows():
                row_vals = [x for x in row.values if not pd.isna(x)]
                for c_idx, val in enumerate(row_vals):
                    val_str = str(val).strip()
                    val_lower = val_str.lower()
                    if 'month' in val_lower or 'period' in val_lower:
                        # Look at next cells in the same row
                        for next_cell in row.values[c_idx+1:]:
                            if pd.isna(next_cell):
                                continue
                            if isinstance(next_cell, (datetime, pd.Timestamp)):
                                summary['metadata']['month'] = next_cell.month
                                summary['metadata']['year'] = next_cell.year
                                break
                            next_val = str(next_cell).strip()
                            my_match = re.search(r'\b(\d{2,4})[/-]([A-Za-z]{3})\b', next_val)
                            if not my_match:
                                my_match = re.search(r'\b([A-Za-z]{3})[/-](\d{2,4})\b', next_val)
                            if my_match:
                                part1, part2 = my_match.groups()
                                m_name = part2 if part2.isalpha() else part1
                                num_part = int(part1 if part1.isdigit() else part2)
                                try:
                                    m_idx = list(calendar.month_abbr).index(m_name.capitalize())
                                    summary['metadata']['month'] = m_idx
                                    summary['metadata']['year'] = 2000 + num_part if num_part < 100 else num_part
                                    break
                                except ValueError:
                                    try:
                                        m_idx = list(calendar.month_name).index(m_name.capitalize())
                                        summary['metadata']['month'] = m_idx
                                        summary['metadata']['year'] = 2000 + num_part if num_part < 100 else num_part
                                        break
                                    except ValueError:
                                        pass
                        if summary['metadata']['month']:
                            break

        # --- Strategy 1: Horizontal Calendar (Dates in Header Row) ---
        horizontal_header_idx = None
        date_col_map = {} # {col_idx: date_obj}
        
        for idx, row in df.iterrows():
            row_date_map = {}
            valid_dates_in_row = 0
            
            for col_idx, cell_val in enumerate(row):
                cell_str = str(cell_val).strip()
                if not cell_str or cell_str.lower() == 'nan': continue
                
                dt = None
                
                # Check for ISO format (YYYY-MM-DD)
                match_iso = re.search(r'(\d{4})-(\d{1,2})-(\d{1,2})', cell_str)
                if match_iso:
                    y, m, d = match_iso.groups()
                    try:
                        dt = datetime(int(y), int(m), int(d)).date()
                    except: pass
                else:
                    # Check for day/month or month/day format
                    match_mmdd = re.search(r'(\d{1,2})/(\d{1,2})', cell_str)
                    if match_mmdd:
                        first_part, second_part = match_mmdd.groups()
                        inferred_year = period_dates[0].year if period_dates else datetime.now().year
                        dt = build_partial_date(
                            first_part,
                            second_part,
                            year=inferred_year,
                            candidate_dates=period_dates,
                            preferred_order=date_order_preference,
                        )
                
                if dt:
                    row_date_map[col_idx] = dt
                    valid_dates_in_row += 1
            
            # Check if this row looks like a calendar header (Mon, Tue, etc.) or a grid of dates
            # Require at least 5 dates for a horizontal layout, or the presence of multiple day names
            day_names_found = re.findall(r'\b(mon|tue|wed|thu|fri|sat|sun)\b', str(row.values).lower())
            
            if valid_dates_in_row >= 5:
                horizontal_header_idx = idx
                date_col_map = row_date_map
                break
            elif valid_dates_in_row >= 1 and len(set(day_names_found)) >= 3:
                horizontal_header_idx = idx
                date_col_map = row_date_map
                break
        
        # print(f"DEBUG: Strategy 1 (Horizontal) header index: {horizontal_header_idx}")
        if horizontal_header_idx is not None:
            # print(f"DEBUG: Strategy 1 found {len(date_col_map)} date columns")
            # Parse Rows
            data_rows = df.iloc[horizontal_header_idx + 1:]
            
            for r_idx, row in data_rows.iterrows():
                for col_idx, date_obj in date_col_map.items():
                    val = row.iloc[col_idx] if col_idx < len(row) else None
                    if pd.isna(val): continue
                    
                    val_str = str(val).lower().strip()
                    if not val_str or val_str == 'nan': continue
                    
                    hours = Decimal('0')
                    status = 'present' 
                    
                    try:
                        if 'h' in val_str:
                            val_clean = val_str.replace('m','').replace('rs','')
                            parts = val_clean.split('h')
                            h = float(parts[0].strip()) if parts[0].strip() else 0
                            m = 0
                            if len(parts) > 1 and parts[1].strip():
                                m = float(parts[1].strip())
                            hours = Decimal(h) + (Decimal(m) / Decimal(60))
                        else:
                            hours = Decimal(val_str)
                    except:
                        continue 

                    if hours > 24:
                        summary['errors'].append(f"Skipped invalid hours '{hours}' on {date_obj}")
                        continue
                        
                    if hours == 0:
                        status = 'leave'
                    elif hours <= 4:
                        status = 'half_day'
                    else: status = 'present'
                    
                    # Auto-approve for non-internal employees (Contract/Consultants)
                    ts_status = 'pending'
                    if not employee.is_internal or (employee.employee_id and employee.employee_id.startswith('CONS-')):
                        ts_status = 'approved'

                    Timesheet.objects.update_or_create(
                        employee=employee,
                        date=date_obj,
                        defaults={
                            'hours_worked': hours,
                            'attendance_status': status,
                            'task_description': f"Row {r_idx} Import",
                            'worked_for': 'Timesheet Upload',
                            'status': ts_status
                        }
                    )
                    summary['created'] += 1
            
            if date_col_map:
                 summary['dates_processed'].extend(list(date_col_map.values()))
            
            # print(f"DEBUG: Strategy 1 created {summary['created']} entries")
            return summary


        # --- Strategy 2: Vertical List Parsing (Fallback) ---
        header_row_idx = None
        for idx, row in df.iterrows():
            vals = [str(x).lower().strip() for x in row.values if x and not pd.isna(x)]
            has_date = any('date' in v or 'day' in v or 'day ' in v or 'day-' in v for v in vals)
            has_status = any(any(kw in v for kw in ['attendance', 'status', 'type', 'activity']) for v in vals)
            has_hours = any(any(kw in v for kw in ['hours', 'hrs', 'duration', 'time', 'start', 'end', 'break']) for v in vals)
            if has_date and (has_status or has_hours):
                header_row_idx = idx
                break
        
        # print(f"DEBUG: Strategy 2 (Vertical) header index: {header_row_idx}")
        
        if header_row_idx is not None:
            # Check if this is the only row or if we have data below
            if header_row_idx + 1 >= len(df):
                # print(f"DEBUG: Found header at {header_row_idx} but no data below")
                header_row_idx = None
            else:
                df_data = df.iloc[header_row_idx + 1:].copy()
            df_data.columns = [str(c).strip().lower() for c in df.iloc[header_row_idx]]
            col_map = {c: c for c in df_data.columns} # simple map

            def find_col_by_keywords(keywords, exclude=None):
                for c in col_map:
                    if all(kw in c for kw in keywords) and (not exclude or not any(ex in c for ex in exclude)):
                        return c
                return None

            # Prefer 'date' specifically, then fallback to general 'day' if no explicit date column is found
            tgt_date = find_col_by_keywords(['date']) or find_col_by_keywords(['day'])
            tgt_status = find_col_by_keywords(['attendance']) or find_col_by_keywords(['status']) or find_col_by_keywords(['type']) or find_col_by_keywords(['activity'])
            tgt_hours = next((x for x in col_map if any(kw in x for kw in ['total hours', 'hours', 'hrs', 'duration']) and not any(skip in x for skip in ['start', 'end', 'in', 'out', 'break'])), None)
            tgt_project = next((x for x in col_map if any(kw in x for kw in ['project', 'task', 'work']) and not any(kw in x for kw in ['hours', 'hrs', 'duration', 'time'])), None)
            tgt_remarks = next((x for x in col_map if any(kw in x for kw in ['remark', 'comment', 'note', 'description'])), None)
            tgt_start = next((x for x in col_map if any(kw in x for kw in ['start', 'start time', 'start_date', 'startdate', 'in', 'time in', 'clock in', 'login']) and not any(ex in x for ex in ['hours', 'hrs', 'duration'])), None)
            tgt_end = next((x for x in col_map if any(kw in x for kw in ['end', 'end time', 'end_date', 'enddate', 'out', 'time out', 'clock out', 'logout']) and not any(ex in x for ex in ['hours', 'hrs', 'duration'])), None)
            tgt_break = next((x for x in col_map if any(kw in x for kw in ['break', 'break hrs', 'break hours', 'break time', 'lunch', 'lunch break']) and not any(ex in x for ex in ['hours', 'hrs', 'duration'])), None)

            if tgt_date:
                for _, row in df_data.iterrows():
                    d_val = row[tgt_date]
                    if pd.isna(d_val): continue
                    
                    d_parsed = None
                    # Try Timestamp
                    if isinstance(d_val, (datetime, pd.Timestamp)): d_parsed = d_val.date()
                    else:
                        d_str = str(d_val).strip()
                        # Use the flexible parser for strings
                        d_parsed = parse_flex_date(d_str, preferred_order=date_order_preference)
                        if not d_parsed:
                            # Fallback: if d_str is just a number (e.g. day number 1-31), try to construct the date
                            if d_str.isdigit():
                                day_num = int(d_str)
                                if 1 <= day_num <= 31:
                                    h_month = summary['metadata'].get('month')
                                    h_year = summary['metadata'].get('year') or detected_year
                                    if h_month:
                                        try:
                                            d_parsed = datetime(h_year, h_month, day_num).date()
                                        except ValueError:
                                            pass
                        if not d_parsed:
                            # Try one last fallback for ISO specifically just in case
                            match_iso = re.search(r'(\d{4})-(\d{1,2})-(\d{1,2})', d_str)
                            if match_iso:
                                y,m,d = match_iso.groups()
                                d_parsed = datetime(int(y),int(m),int(d)).date()
                            else:
                                pass # Failed to parse date string

                    if d_parsed:
                        if not ignore_employment_range and not is_timesheet_date_within_employment(employee, d_parsed):
                            continue
                            
                        # Handle hours if a dedicated hours column exists
                        hours = Decimal('0')
                        if tgt_hours and not pd.isna(row[tgt_hours]):
                            try:
                                h_val = str(row[tgt_hours]).lower().strip()
                                if ':' in h_val and not re.search(r'\d+h', h_val):
                                    parts = re.split(r'[:\s]+', h_val.replace('hours','').replace('hrs','').strip())
                                    h = float(parts[0]) if parts and parts[0] else 0
                                    m = float(parts[1][:2]) if len(parts) > 1 and parts[1] else 0
                                    hours = Decimal(str(h)) + (Decimal(str(m)) / Decimal('60'))
                                elif 'h' in h_val and 'day' not in h_val:
                                    h_val_clean = re.sub(r'[^0-9h:\. ]', '', h_val).replace('hours','').replace('hrs','').strip()
                                    parts = re.split(r'[h\s]+', h_val_clean)
                                    h = float(parts[0]) if parts and parts[0] else 0
                                    m = 0
                                    if len(parts) > 1 and parts[1].strip():
                                        m_match = re.search(r'(\d+)', parts[1])
                                        if m_match:
                                            m = float(m_match.group(1))
                                    hours = Decimal(str(h)) + (Decimal(str(m)) / Decimal('60'))
                                else:
                                    hours = Decimal(str(float(h_val)))
                            except Exception:
                                pass

                        # If no explicit hours were found, infer from start/end/break columns
                        if (hours == 0 or hours is None) and tgt_start and tgt_end:
                            start_val = row.get(tgt_start, '')
                            end_val = row.get(tgt_end, '')
                            break_val = str(row.get(tgt_break, '')).strip().lower() if tgt_break else ''

                            def parse_time_value(value):
                                if isinstance(value, datetime):
                                    return value
                                if isinstance(value, time):
                                    return datetime.combine(datetime.today(), value)
                                if isinstance(value, pd.Timestamp):
                                    return value.to_pydatetime()
                                if isinstance(value, (int, float)) and not pd.isna(value):
                                    # Excel stores times as fractions of a day
                                    if 0 <= value < 1:
                                        total_seconds = int(round(value * 86400))
                                        return datetime.combine(datetime.today(), (datetime.min + timedelta(seconds=total_seconds)).time())
                                    # If it is a whole hour value like 9 or 17
                                    if value >= 1 and value < 24:
                                        return datetime.combine(datetime.today(), time(int(value), 0))
                                text = str(value).strip().lower()
                                if not text or text in ['nan', 'none']:
                                    return None
                                text = text.replace('.', ':').replace('am', ' am').replace('pm', ' pm').strip()
                                if text.isdigit():
                                    return datetime.strptime(text.zfill(2) + ':00', '%H:%M')
                                if re.match(r'^\d{1,2}:\d{2}(?:\s*[ap]m)?$', text):
                                    for fmt in ('%I:%M %p', '%H:%M'):
                                        try:
                                            return datetime.strptime(text, fmt)
                                        except ValueError:
                                            continue
                                if re.match(r'^\d{1,2}(?:\.\d+)?\s*(am|pm)$', text):
                                    try:
                                        return datetime.strptime(text.replace(' ', ''), '%I%p')
                                    except ValueError:
                                        pass
                                if re.match(r'^\d{1,2}(?:\.\d+)?$', text):
                                    try:
                                        hours_val = float(text)
                                        hours_int = int(hours_val)
                                        minutes = int(round((hours_val - hours_int) * 60))
                                        return datetime.strptime(f"{hours_int:02d}:{minutes:02d}", '%H:%M')
                                    except ValueError:
                                        pass
                                return None

                            start_dt = parse_time_value(start_val)
                            end_dt = parse_time_value(end_val)
                            if start_dt and end_dt:
                                diff = (end_dt - start_dt).seconds / 3600
                                if diff < 0:
                                    diff += 24
                                brk = 0
                                if break_val:
                                    brk_match = re.search(r'(\d+(?:\.\d+)?)', break_val)
                                    if brk_match:
                                        brk = float(brk_match.group(1))
                                hours = Decimal(str(max(0, diff - brk)))

                        # If explicit hours column exists but is empty, keep 0 and let status infer later
                        if hours == 0 and tgt_hours and pd.isna(row[tgt_hours]):
                            pass
                        
                        # Determine status
                        status = None
                        if tgt_status and not pd.isna(row[tgt_status]):
                            s_raw = str(row[tgt_status]).lower()
                            if 'half' in s_raw:
                                status = 'half_day'
                            elif 'holiday' in s_raw:
                                status = 'holiday'
                            elif 'day' in s_raw and 'off' in s_raw:
                                status = 'day_off'
                            elif any(kw in s_raw for kw in ['leave', 'absent', 'sick', 'vacation']):
                                status = 'leave'
                            elif any(kw in s_raw for kw in ['home', 'wfh']):
                                status = 'wfh'
                            else:
                                status = 'present'
                                
                        if not status:
                            # Infer status from hours worked
                            if hours == 0:
                                # Check if it is a weekend (Saturday=5, Sunday=6)
                                if d_parsed.weekday() >= 5:
                                    status = 'day_off'
                                else:
                                    # Check for approved leaves
                                    approved_leave = check_approved_leave(employee, d_parsed)
                                    if approved_leave:
                                        status = 'leave'
                                    else:
                                        status = 'leave' # Default for 0 hours on weekday
                            elif hours <= 4:
                                status = 'half_day'
                            else:
                                status = 'present'

                        if hours > 24:
                            summary['errors'].append(f"Skipped invalid hours '{hours}' on {d_parsed}")
                            continue

                        # Extract task details or remarks
                        proj_name_str = ""
                        if tgt_project and not pd.isna(row[tgt_project]):
                            proj_name_str = str(row[tgt_project]).strip()
                            
                        remarks_str = ""
                        if tgt_remarks and not pd.isna(row[tgt_remarks]):
                            remarks_str = str(row[tgt_remarks]).strip()
                            
                        # Build task description
                        desc_parts = []
                        if proj_name_str:
                            desc_parts.append(proj_name_str)
                        if remarks_str:
                            desc_parts.append(remarks_str)
                        
                        task_desc = " - ".join(desc_parts) if desc_parts else f"Vertical Import: {status.title() if status else 'Present'}"
                        worked_for = proj_name_str[:100] if proj_name_str else 'Timesheet Upload'
                        
                        # Match project in database if possible
                        project_obj = None
                        if proj_name_str:
                            from .models import Project
                            assigned_projects = Project.objects.filter(employeeproject__employee=employee)
                            matching_proj = assigned_projects.filter(project_name__iexact=proj_name_str).first()
                            if not matching_proj:
                                matching_proj = assigned_projects.filter(project_name__icontains=proj_name_str).first()
                            if matching_proj:
                                project_obj = matching_proj

                        # Auto-approve for non-internal employees (Contract/Consultants)
                        ts_status = 'pending'
                        if not employee.is_internal or (employee.employee_id and employee.employee_id.startswith('CONS-')):
                            ts_status = 'approved'

                        Timesheet.objects.update_or_create(
                            employee=employee, date=d_parsed,
                            defaults={'attendance_status': status, 'hours_worked': hours,
                                      'task_description': task_desc,
                                      'worked_for': worked_for, 'project': project_obj,
                                      'status': ts_status}
                        )
                        summary['created'] += 1
                        summary['dates_processed'].append(d_parsed)
                
                # print(f"DEBUG: Strategy 2 created {summary['created']} entries")
                return summary

        # Strategy 3: Just return Period Dates matches
        # print(f"DEBUG: Returning summary with {summary['created']} entries and {len(summary['dates_processed'])} dates")
        return summary
    
    except Exception as e:
         if str(e) == "PDF_COMPLETE":
             pass
         else:
             summary['errors'].append(f"File error: {str(e)}")
             # print(f"DEBUG: Processing Error: {e}")
    
    # --- FINAL METADATA CALCULATION (For all strategies) ---
    if summary['dates_processed']:
        try:
            from collections import Counter
            # Find the most frequent (month, year) in the processed dates
            month_year_pairs = Counter((d.year, d.month) for d in summary['dates_processed'])
            if month_year_pairs:
                best_year, best_month = month_year_pairs.most_common(1)[0][0]
                
                summary['metadata']['year'] = best_year
                summary['metadata']['month'] = best_month
                summary['metadata']['total_days'] = len([d for d in summary['dates_processed'] if d.month == best_month and d.year == best_year])
                
                # Use database counts for accuracy
                month_ts = Timesheet.objects.filter(
                    employee=employee, 
                    date__year=best_year, 
                    date__month=best_month
                )
                summary['metadata']['present_days'] = month_ts.filter(attendance_status__in=['present', 'half_day']).count()
                summary['metadata']['leave_days'] = month_ts.filter(attendance_status='leave').count()
                
                # Calculate total hours worked
                from django.db.models import Sum
                total_hrs = month_ts.aggregate(Sum('hours_worked'))['hours_worked__sum'] or 0
                summary['metadata']['total_hours'] = float(total_hrs)

                # print(f"DEBUG: Final metadata updated for {best_month}/{best_year}: {summary['metadata']}")
        except Exception as meta_err:
            pass # Error calculating final metadata
         
    return summary

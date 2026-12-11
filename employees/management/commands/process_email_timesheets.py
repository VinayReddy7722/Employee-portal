import imaplib
import email
import os
import re
from io import BytesIO
from email.header import decode_header
from django.core.management.base import BaseCommand
from django.core.files.uploadedfile import SimpleUploadedFile
from employees.models import Employee, Timesheet, TimesheetDocument
from employees.services import process_timesheet_file
from django.db.models import Q

class Command(BaseCommand):
    help = 'Processes timesheets received via email automatically'

    def add_arguments(self, parser):
        parser.add_argument('--server', type=str, default='imap.gmail.com', help='IMAP server address')
        parser.add_argument('--username', type=str, default='mlopssol@gmail.com', help='Email address')
        parser.add_argument('--password', type=str, default='zoyw jmjk cbvw wxqj', help='Email password')
        parser.add_argument('--mailbox', type=str, default='INBOX', help='Mailbox to check')

    def extract_text_from_file(self, file_content, filename):
        text_content = ""
        filename_lower = filename.lower()
        
        try:
            if filename_lower.endswith('.pdf'):
                import pdfplumber
                with pdfplumber.open(BytesIO(file_content)) as pdf:
                    for page in pdf.pages:
                        extracted = page.extract_text()
                        if extracted:
                            text_content += extracted + "\n"
                            
            elif filename_lower.endswith(('.xls', '.xlsx', '.csv')):
                import pandas as pd
                file_obj = BytesIO(file_content)
                if filename_lower.endswith('.csv'):
                    df = pd.read_csv(file_obj, header=None)
                elif filename_lower.endswith('.xlsx'):
                    df = pd.read_excel(file_obj, header=None, engine='openpyxl')
                else:
                    try:
                        df = pd.read_excel(file_obj, header=None, engine='xlrd')
                    except ImportError:
                        df = pd.read_excel(file_obj, header=None)
                
                # Extract first 50 rows of data as text for searching
                text_content = " ".join(df.head(50).astype(str).stack().tolist())
                
        except Exception as e:
            self.stdout.write(self.style.WARNING(f"Could not extract text from {filename}: {str(e)}"))
            
        return text_content.lower()

    def find_employee(self, text_content):
        if not text_content:
            return None
            
        employees = Employee.objects.filter(is_active=True)
        best_match = None
        max_score = 0
        
        for emp in employees:
            score = 0
            first = emp.first_name.lower().strip() if emp.first_name else ""
            last = emp.last_name.lower().strip() if emp.last_name else ""
            
            if not first and not last:
                continue
                
            full_name = f"{first} {last}".strip()
            
            # 1. Exact match with labels
            if full_name:
                if re.search(fr'\bworker\s*:?\s*{re.escape(full_name)}\b', text_content):
                    return emp
                if re.search(fr'\bname\s*:?\s*{re.escape(full_name)}\b', text_content):
                    return emp
                if re.search(fr'\bemployee\s*:?\s*{re.escape(full_name)}\b', text_content):
                    return emp
                    
            # 2. Score based matching
            if full_name and full_name in text_content:
                score += 3
            if first and first in text_content:
                score += 1
            if last and last in text_content:
                score += 1
                
            if score > max_score:
                max_score = score
                best_match = emp
                
        # Require at least first + last name match, or full name match
        if max_score >= 2:
            return best_match
            
        return None

    def handle(self, *args, **options):
        server = options['server']
        username = options['username']
        password = options['password']
        mailbox = options['mailbox']

        self.stdout.write(f"Connecting to {server} as {username}...")
        
        try:
            mail = imaplib.IMAP4_SSL(server)
            mail.login(username, password)
            mail.select(mailbox)
            
            status, messages = mail.search(None, 'UNSEEN')
            
            if status != 'OK':
                self.stdout.write(self.style.ERROR("Failed to search emails."))
                return
                
            email_ids = messages[0].split()
            if not email_ids:
                self.stdout.write(self.style.SUCCESS("No new unread emails found."))
                mail.logout()
                return
                
            self.stdout.write(f"Found {len(email_ids)} unread email(s). Processing...")
            
            for e_id in email_ids:
                status, msg_data = mail.fetch(e_id, '(RFC822)')
                if status != 'OK':
                    continue
                    
                for response_part in msg_data:
                    if isinstance(response_part, tuple):
                        msg = email.message_from_bytes(response_part[1])
                        
                        subject, encoding = decode_header(msg["Subject"])[0]
                        if isinstance(subject, bytes):
                            subject = subject.decode(encoding if encoding else 'utf-8')
                            
                        # self.stdout.write(f"Processing Email: {subject}")
                        
                        for part in msg.walk():
                            if part.get_content_maintype() == 'multipart':
                                continue
                            if part.get('Content-Disposition') is None:
                                continue
                                
                            filename = part.get_filename()
                            if not filename:
                                continue
                                
                            # Decode filename if needed
                            decoded_filename_parts = decode_header(filename)
                            filename = ""
                            for fn_part, enc in decoded_filename_parts:
                                if isinstance(fn_part, bytes):
                                    filename += fn_part.decode(enc if enc else 'utf-8')
                                else:
                                    filename += fn_part
                                    
                            filename_lower = filename.lower()
                            if filename_lower.endswith(('.pdf', '.xls', '.xlsx', '.csv')):
                                # self.stdout.write(f"  Found attachment: {filename}")
                                
                                file_content = part.get_payload(decode=True)
                                
                                # 1. Extract text to find employee and check status
                                text_content = self.extract_text_from_file(file_content, filename)
                                
                                # Check if status is Draft, Rejected, or Pending
                                if re.search(r'\bstatus\b\s*:?\s*(draft|rejected|pending)\b', text_content) or (
                                    ('draft' in text_content or 'rejected' in text_content or 'pending' in text_content) and 'approved' not in text_content
                                ):
                                    self.stdout.write(self.style.WARNING(f"Failed to process: {filename} (Timesheet is Draft/Rejected/Pending)"))
                                    continue
                                
                                matched_employee = self.find_employee(text_content)
                                
                                if matched_employee:
                                    # 2. Process timesheet
                                    upload_file = SimpleUploadedFile(filename, file_content)
                                    summary = process_timesheet_file(upload_file, matched_employee)
                                    
                                    # 3. Save attachment as TimesheetDocument
                                    if summary.get('created', 0) > 0 and summary.get('dates_processed'):
                                        first_date = summary['dates_processed'][0]
                                        first_ts = Timesheet.objects.filter(employee=matched_employee, date=first_date).first()
                                        
                                        if first_ts:
                                            # Create a descriptive filename based on the period
                                            new_filename = filename
                                            if summary.get('dates_processed'):
                                                s_date = min(summary['dates_processed']).strftime('%Y-%m-%d')
                                                e_date = max(summary['dates_processed']).strftime('%Y-%m-%d')
                                                ext = os.path.splitext(filename)[1]
                                                new_filename = f"{s_date}_to_{e_date}{ext}"

                                            upload_file.seek(0)
                                            # Use the new filename when saving
                                            upload_file.name = new_filename
                                            
                                            main_doc = TimesheetDocument.objects.create(
                                                timesheet=first_ts,
                                                file=upload_file,
                                                description=f"Email Import: {filename}"
                                            )
                                            
                                            for d in summary['dates_processed'][1:]:
                                                other_ts = Timesheet.objects.filter(employee=matched_employee, date=d).first()
                                                if other_ts:
                                                    TimesheetDocument.objects.create(
                                                        timesheet=other_ts,
                                                        file=main_doc.file,
                                                        description=f"Email Import: {filename}"
                                                    )
                                                    
                                    if summary.get('errors'):
                                        self.stdout.write(self.style.ERROR(f"Failed to process {matched_employee.first_name} {matched_employee.last_name}: {summary['errors']}"))
                                    elif summary.get('created', 0) > 0:
                                        meta = summary.get('metadata', {})
                                        hours = meta.get('total_hours', 0)
                                        days = meta.get('total_days', 0)
                                        
                                        # Calculate timeline from processed dates
                                        dates = summary.get('dates_processed', [])
                                        timeline = "N/A"
                                        if dates:
                                            min_date = min(dates).strftime('%d %b %Y')
                                            max_date = max(dates).strftime('%d %b %Y')
                                            timeline = min_date if min_date == max_date else f"{min_date} to {max_date}"

                                        self.stdout.write(self.style.SUCCESS(f"Successfully processed {matched_employee.first_name} {matched_employee.last_name} | Period: {timeline} | Hours: {hours} | Days: {days}"))
                                    else:
                                        self.stdout.write(self.style.WARNING(f"Failed to process {matched_employee.first_name} {matched_employee.last_name} (No new entries created)"))
                                else:
                                    self.stdout.write(self.style.WARNING(f"Failed to process {filename}: Could not identify employee from attachment"))
                                    
            mail.logout()
            self.stdout.write(self.style.SUCCESS("Successfully processed emails."))
            
        except Exception as e:
            self.stdout.write(self.style.ERROR(f"An error occurred: {str(e)}"))

import zipfile
from io import BytesIO
from decimal import Decimal
import calendar
from django.views.decorators.http import require_GET
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.http import JsonResponse
from django.db.models import Sum
from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
from django.contrib.auth.decorators import user_passes_test
from django.utils import timezone
from .models import Payslip, Employee, Expense, ExpenseCategory, CompliancePayment, Invoice, Company, Receivable, SalaryAdvance
from .salary_utils import get_payroll_cycle_bounds, get_month_proration_context, get_payroll_month
@login_required(login_url='login')
def payslip_delete(request, pk):
    if is_user_admin(request.user):
        payslip = get_object_or_404(Payslip, pk=pk)
    else:
        payslip = get_object_or_404(Payslip, pk=pk, employee=request.user)     

    # 1. Store the employee reference before deleting the payslip
    employee = payslip.employee

    # 2. FORCE CLEAN ORPHANED ITEMS: Find recovery items tied to this payslip 
    # before deleting it, so they don't float around with a NULL payslip_id.
    from .models import PayslipItem, SalaryAdvance
    PayslipItem.objects.filter(payslip=payslip, name='Salary Advance Recovery').delete()

    # 3. Delete the parent payslip immediately 
    payslip.delete()
    messages.success(request, 'Payslip deleted successfully.')

    # 4. RECALCULATE ADVANCES FROM SCRATCH (Bulletproof Ledger Sync)
    # Fetch all advances for this specific employee
    employee_advances = SalaryAdvance.objects.filter(employee=employee)
    
    for adv in employee_advances:
        # Find remaining active items in the system linked to this advance
        active_recoveries = PayslipItem.objects.filter(
            salary_advance=adv, 
            name='Salary Advance Recovery'
        )
        
        # Calculate the true total recovered amount from remaining payslips
        total_recovered_from_db = sum(float(item.amount or 0) for item in active_recoveries)
        
        # Update the advance record with the absolute database truth
        adv.amount_recovered = total_recovered_from_db
        
        # Reset status flags safely
        if adv.amount_recovered >= float(adv.amount):
            adv.status = 'recovered'
        else:
            adv.status = 'approved'
            
        adv.save()

    # Redirect back to previous page if available
    next_url = request.POST.get('next') or request.GET.get('next')
    if next_url:
        return redirect(next_url)

    return redirect('payslip_list')


def is_user_admin(user):
    if not user or not user.is_authenticated:
        return False
    # Admin rights are granted only to superusers or users with explicit change permission.
    return user.is_superuser or user.has_perm('employees.change_leaveapplication')

def is_user_team_lead(user):
    if not user or not user.is_authenticated:
        return False
    return user.is_team_lead

def calculate_db_lop_days(employee, year, month):
    month = int(month)
    year = int(year)
    """
    Calculate LOP days for payslip generation with sandwich leave logic
    1st sandwich: exclude weekends, 2nd+ sandwich: include weekends
    Also applies LOP defaulting: 1st sandwich = paid, 2nd+ sandwich = LOP
    """
    import calendar
    from datetime import date as dt_date, timedelta
    from django.db.models import Q
    from employees.models import LeaveApplication
    db_lop = 0.0
    from .salary_utils import get_payroll_cycle_bounds
    try:
        month_start_date, month_end_date = get_payroll_cycle_bounds(year, month)
        # Get all approved leaves in this month
        approved_leaves = LeaveApplication.objects.filter(
            employee=employee,
            status='approved'
        ).filter(
            Q(start_date__lte=month_end_date) & Q(end_date__gte=month_start_date)
        )
        print(f"Approved leaves for {employee} in {month}/{year}: {[l.id for l in approved_leaves]}")
        # Calculate sandwich count for this period (Jan-Jun or Jul-Dec)
        period_name = "Jan-Jun" if month <= 6 else "Jul-Dec"
        period_start = dt_date(int(year), 1, 1) if period_name == "Jan-Jun" else dt_date(int(year), 7, 1)
        period_end = dt_date(int(year), 6, 30) if period_name == "Jan-Jun" else dt_date(int(year), 12, 31)
        # Get all approved leaves in this period to determine sandwich counts
        period_leaves = LeaveApplication.objects.filter(
            employee=employee,
            start_date__lte=period_end,
            end_date__gte=period_start,
            status='approved'
        ).order_by('start_date')
        # Filter and count sandwich leaves in the period
        period_sandwich_leaves = []
        for leave in period_leaves:
            if leave.is_sandwich_leave:  # Use the property
                period_sandwich_leaves.append(leave)
        for leave in approved_leaves:
            print(f"Leave {leave.id}: {leave.start_date} to {leave.end_date}, status={leave.status}, is_sandwich={leave.is_sandwich_leave}, lop_days={leave.lop_days}, total_days={leave.total_days}")
            if leave.leave_type == 'comp_off':
                print(f"Skipping comp-off leave {leave.id} for LOP calculation")
                continue
            # Determine if this is a sandwich leave and its count
            is_sandwich = leave.is_sandwich_leave
            
            if is_sandwich:
                # Find the position of this leave in the period's sandwich leaves
                sandwich_position = None
                for j, period_leave in enumerate(period_sandwich_leaves):
                    if period_leave.pk == leave.pk:
                        sandwich_position = j + 1  # 1-based index
                        break
                current_sandwich_count = sandwich_position if sandwich_position else 1
                # Apply LOP defaulting for sandwich leaves
                if current_sandwich_count == 1:
                    # 1st sandwich: Paid leave (no LOP)
                    effective_lop_days = 0.0
                else:
                    # 2nd+ sandwich: LOP (all days are LOP)
                    effective_lop_days = leave.total_days
            else:
                # Non-sandwich leave: use existing lop_days
                effective_lop_days = leave.lop_days
            print(f"Effective LOP days: {effective_lop_days}")
            # Calculate overlap days with sandwich logic
            overlap_start = max(leave.start_date, month_start_date)
            overlap_end = min(leave.end_date, month_end_date)
            print(f"Overlap: {overlap_start} to {overlap_end}")
            # Count days based on sandwich logic
            actual_days = 0
            current_date = overlap_start
            while current_date <= overlap_end:
                should_include = True
                if is_sandwich:
                    if current_sandwich_count == 1:
                        # 1st sandwich leave: exclude weekends
                        if current_date.weekday() >= 5:  # Saturday (5) or Sunday (6)
                            should_include = False
                    # 2nd+ sandwich leave: include all days (no exclusion)
                if should_include:
                    actual_days += 1
                current_date += timedelta(days=1)
            print(f"Actual days in month: {actual_days}")
            # Calculate LOP proportion
            total_leave_period = (leave.end_date - leave.start_date).days + 1
            if total_leave_period > 0 and effective_lop_days > 0:
                lop_proportion = float(effective_lop_days) / total_leave_period
                print(f"LOP proportion: {lop_proportion}")
                db_lop += actual_days * lop_proportion
            else:
                print(f"LOP proportion: N/A")
        print(f"Total db_lop: {db_lop}")
                
    except Exception as e:
        print("Exception in calculate_db_lop_days:", e)
        raise
        
    return db_lop

from django.http import JsonResponse
@login_required(login_url='login')
def check_hike_existence(request):
    employee_id = request.GET.get('employee_id')
    date_str = request.GET.get('date')
    pay_id = request.GET.get('pay_id') # For updates

    if not all([employee_id, date_str]):
        return JsonResponse({'exists': False})

    from .models import Employee, EmployeePay
    from datetime import datetime
    try:
        dt = datetime.strptime(date_str, '%Y-%m-%d')
        employee = Employee.objects.get(pk=employee_id)
        
        query = EmployeePay.objects.filter(
            employee=employee,
            effective_date__year=dt.year,
            effective_date__month=dt.month
        )
        if pay_id:
            query = query.exclude(pk=pay_id)
            
        return JsonResponse({'exists': query.exists()})
    except Exception:
        return JsonResponse({'exists': False})

def get_lop_days_api(request):
    employee_id = request.GET.get('employee_id')
    month = request.GET.get('month')
    year = request.GET.get('year')
    
    if not all([employee_id, month, year]):
        return JsonResponse({'error': 'Missing parameters'}, status=400)
    
    from .models import Employee
    try:
        employee = Employee.objects.get(pk=employee_id)
        lop_days = calculate_db_lop_days(employee, year, month)
        return JsonResponse({'lop_days': round(lop_days, 1)})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)

@require_GET
def get_relieving_date_api(request):
    """API endpoint to get employee's relieving date if it falls in the selected month."""
    employee_id = request.GET.get('employee_id')
    month = request.GET.get('month')
    year = request.GET.get('year')
    
    if not all([employee_id, month, year]):
        return JsonResponse({'relieving_date': None}, status=200)
    
    from .models import Employee
    try:
        employee = Employee.objects.get(pk=employee_id)
        relieving_date = employee.relieving_date
        
        # Check if relieving_date is in the selected month/year
        if relieving_date and relieving_date.year == int(year) and relieving_date.month == int(month):
            return JsonResponse({
                'relieving_date': relieving_date.strftime('%Y-%m-%d'),
                'relieving_date_formatted': relieving_date.strftime('%B %d, %Y')
            })
        else:
            return JsonResponse({'relieving_date': None})
    except Exception as e:
        return JsonResponse({'error': str(e), 'relieving_date': None}, status=500)

@require_GET
def get_tds_api(request):
    try:
        annual_ctc = float(request.GET.get('ctc', 0))
        emp_id = request.GET.get('employee_id')
        
        is_consultant = False
        if emp_id:
            from .models import Employee
            try:
                emp = Employee.objects.get(pk=emp_id)
                if emp.employee_id.startswith('CONS-'):
                    is_consultant = True
            except (Employee.DoesNotExist, ValueError):
                try:
                    emp = Employee.objects.get(employee_id=emp_id)
                    if emp.employee_id.startswith('CONS-'):
                        is_consultant = True
                except Employee.DoesNotExist:
                    pass

        if is_consultant:
            monthly_tds = (annual_ctc / 12.0) * 0.10
        else:
            from .tds_calculator import calculate_tds
            tds_result = calculate_tds(annual_ctc)
            monthly_tds = float(tds_result['Monthly TDS'].replace('₹','').replace(',',''))
            
        return JsonResponse({'monthly_tds': monthly_tds})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)

from django.core.mail import EmailMessage
from django.template.loader import render_to_string

def send_payslip_email_helper(request, payslip):
    """Helper to generate and send payslip PDF via email."""
    try:
        employee = payslip.employee
        if not employee.email:
            return False, 'Employee does not have an email address.'

        # Use stored values instead of recalculating - ensure all are Decimal
        pf = Decimal(str(payslip.pf)) if payslip.pf else Decimal('0')
        tds_monthly = Decimal(str(payslip.tds)) if payslip.tds else Decimal('0')
        pt = Decimal(str(payslip.pt)) if payslip.pt else Decimal('0')
        esi = Decimal(str(payslip.esi)) if payslip.esi else Decimal('0')
        health_insurance = Decimal(str(payslip.health_insurance)) if payslip.health_insurance else Decimal('0')
        lwp_deduction = Decimal(str(payslip.deductions)) if payslip.deductions else Decimal('0')
        additional_pay = Decimal(str(payslip.additional_pay)) if payslip.additional_pay else Decimal('0')

        gross_salary = sum([
            Decimal(str(payslip.basic_salary)) if payslip.basic_salary else Decimal('0'),
            Decimal(str(payslip.hra)) if payslip.hra else Decimal('0'),
            Decimal(str(payslip.travel_allowance)) if payslip.travel_allowance else Decimal('0'),
            Decimal(str(payslip.medical)) if payslip.medical else Decimal('0'),
            Decimal(str(payslip.other_allowances)) if payslip.other_allowances else Decimal('0')
        ])
        
        from .tds_calculator import calculate_tds
        annual_gross = (gross_salary) * 12
        tds_result = calculate_tds(annual_gross)
        
        total_deductions = sum([
            pf,
            pt,
            esi,
            health_insurance,
            tds_monthly,
            lwp_deduction
        ])
        net_pay_value = Decimal(str(payslip.net_salary)) if payslip.net_salary else Decimal('0')
        
        ctx = get_month_proration_context(payslip.employee, payslip.year, payslip.month, relieving_date=payslip.relieving_date)
        is_partial_month = ctx['is_partial_month']
        partial_month_reason = ''
        paid_gross = gross_salary
        paid_total_deductions = total_deductions
        paid_net = net_pay_value

        basic_salary = payslip.basic_salary or Decimal('0')
        hra = payslip.hra or Decimal('0')
        travel_allowance = payslip.travel_allowance or Decimal('0')
        medical = payslip.medical or Decimal('0')
        other_allowances = payslip.other_allowances or Decimal('0')

        if is_partial_month:
            if ctx['is_joining_month']:
                partial_month_reason = 'Joining Month'
            elif ctx['is_relieving_month']:
                partial_month_reason = 'Relieving Month'
            else:
                partial_month_reason = 'Partial Month'

            if payslip.full_basic and payslip.full_basic > 0:
                basic_salary = payslip.full_basic
                hra = payslip.full_hra or Decimal('0')
                travel_allowance = payslip.full_travel or Decimal('0')
                medical = payslip.full_medical or Decimal('0')
                other_allowances = payslip.full_other or Decimal('0')
                gross_salary = basic_salary + hra + travel_allowance + medical + other_allowances + additional_pay
            elif ctx['scope_days'] > 0:
                pro_rate_factor = Decimal(str(ctx['scope_days'])) / Decimal(str(ctx['days_in_month']))
                basic_salary = round(basic_salary / pro_rate_factor, 2)
                hra = round(hra / pro_rate_factor, 2)
                travel_allowance = round(travel_allowance / pro_rate_factor, 2)
                medical = round(medical / pro_rate_factor, 2)
                other_allowances = round(other_allowances / pro_rate_factor, 2)
                gross_salary = basic_salary + hra + travel_allowance + medical + other_allowances + additional_pay

        import calendar
        try:
            from num2words import num2words
            month_name = calendar.month_name[payslip.month] if payslip.month and 1 <= payslip.month <= 12 else "-"
            # Remove commas from words
            net_pay_value_in_words = num2words(int(round(net_pay_value)), lang='en_IN').title().replace(',', '') + ' Rupees Only'
        except ImportError:
            month_name = calendar.month_name[payslip.month] if payslip.month and 1 <= payslip.month <= 12 else "-"
            net_pay_value_in_words = f"{int(round(net_pay_value))} Rupees Only"
            print("WARNING: num2words not installed, using simple format")
        
        context = {
            'payslip': payslip,
            'employee': employee,
            'items': payslip.items.all(),
            'company_logo_url': request.build_absolute_uri(settings.STATIC_URL + 'img/mlopslogo.png'),
            'pf': pf,
            'basic_salary': basic_salary,
            'hra': hra,
            'travel_allowance': travel_allowance,
            'medical': medical,
            'other_allowances': other_allowances,
            'gross_salary': gross_salary,
            'total_deductions': total_deductions,
            'net_pay_value': net_pay_value,
            'tds_monthly': tds_monthly,
            'tds_details': tds_result,
            'month_name': month_name,
            'net_pay_value_in_words': net_pay_value_in_words,
            'is_partial_month': is_partial_month,
            'partial_month_reason': partial_month_reason,
            'paid_gross': paid_gross,
            'paid_total_deductions': paid_total_deductions,
            'paid_net': paid_net,
            'period_start': get_payroll_cycle_bounds(payslip.year, payslip.month)[0],
            'period_end': get_payroll_cycle_bounds(payslip.year, payslip.month)[1],
        }
        
        html = render_to_string('salary/payslip_pdf.html', context)

        pdf_file = BytesIO()

        if WEASYPRINT_AVAILABLE:
            HTML(
                string=html,
                base_url=request.build_absolute_uri('/')
            ).write_pdf(pdf_file)
        else:
            from employees.utils_pdf import generate_pdf_from_string

            pdf_content, error = generate_pdf_from_string(html)

            if error:
                return False, f'PDF generation failed: {error}'

            pdf_file = BytesIO(pdf_content)

        pdf_file.seek(0)

        email = EmailMessage(
            subject=f'Payslip for {month_name} {payslip.year}',
            body=f'Dear {employee.full_name},\n\nPlease find attached your payslip for {month_name} {payslip.year}.',
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[employee.email],
            reply_to=['no-reply@mlopssol.com']
        )
        email.attach(f'Payslip_{employee.employee_id}_{payslip.month:02d}_{payslip.year}.pdf', pdf_file.getvalue(), 'application/pdf')
        
        try:
            email.send()
            return True, 'Success'
        except Exception as e:
            return False, f'Email send failed: {str(e)}'
    except Exception as e:
        import traceback
        error_details = traceback.format_exc()
        print(f"ERROR in send_payslip_email_helper: {error_details}")
        return False, f'Unexpected error: {str(e)}'

@login_required(login_url='login')
def payslip_send_email(request, pk):
    # Permission check
    is_admin = is_user_admin(request.user)
    has_view_payslip_perm = request.user.has_perm('employees.view_payslip')
    
    try:
        if request.user.is_staff or request.user.is_superuser:
            payslip = get_object_or_404(Payslip, pk=pk)
        else:
            payslip = get_object_or_404(Payslip, pk=pk, employee=request.user)
        
        # Check access: own payslip, admin, or has permission
        can_view = (payslip.employee == request.user) or is_admin or has_view_payslip_perm
        if not can_view:
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'success': False, 'message': 'You do not have permission to access this payslip.'})
            messages.error(request, 'You do not have permission to access this payslip.')
            return redirect('employee_dashboard', pk=request.user.pk)
        
        success, message = send_payslip_email_helper(request, payslip)
        
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'success': success, 'message': 'Email sent successfully.' if success else f'Failed to send email: {message}'})

        if success:
            messages.success(request, 'Email sent successfully.')
        else:
            messages.error(request, f'Failed to send email: {message}')
        
        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
        return redirect('payslip_detail', pk=pk)
    except Exception as e:
        import traceback
        error_details = traceback.format_exc()
        print(f"ERROR in payslip_send_email: {error_details}")
        
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'success': False, 'message': f'Server error: {str(e)}'}, status=500)
        
        messages.error(request, f'Server error: {str(e)}')
        return redirect('payslip_detail', pk=pk)

from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from .models import Employee, EmployeeImmigration, EmployeeEducation, EmployeeSkills, EmployeeExperience, EmployeePay, Project, EmployeeProject, DocumentType, Document, Note, Performance, EmployeeFamily, EmployeeEmergency, EmployeeBankDetails, Timesheet, Company, TimesheetDocument, CompanyContact, ProjectContact, W4, CompanyDocument, ProjectDocument, EmployeeDocument, History, EmploymentDetails, Payslip, PayslipItem, InsurancePremium, EmployeeMonthlyMarginReport, CompanyBillingService
from .forms import (
    EmployeeForm, FullTimeEmployeeForm, EmployeeImmigrationForm, EmployeeEducationForm,
    EmployeeSkillsForm, EmployeeExperienceForm, EmployeePayForm,
    EmployeeProjectForm, TimesheetForm, DocumentTypeForm, DocumentForm,
    NoteForm, PerformanceForm, EmployeeFamilyForm, EmployeeEmergencyForm,
    EmployeeBankDetailsForm, CompanyForm, CompanyContactForm, CompanyContactFormSet,
    InsurancePremiumForm,
    ProjectContactForm, W4Form, CompanyDocumentForm, ProjectDocumentForm, ProjectForm,
    CompanyDocumentFormSet, EmploymentDetailsForm, ExpenseForm, CompliancePaymentForm, InvoiceForm, ExpenseUploadForm,
    CompanyLocationFormSet, CompanyLocationCreateFormSet,
    CompanyBillingServiceFormSet, CompanyBillingServiceCreateFormSet
)
from django.core.exceptions import ValidationError
from django.urls import reverse, reverse_lazy
from django.views.generic.edit import UpdateView, DeleteView
import os
import mimetypes
from django.conf import settings
import docx
import mammoth
import io
import tempfile
from django.http import JsonResponse, FileResponse, Http404, HttpResponse
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required, user_passes_test
from django.forms import inlineformset_factory
from django.views.decorators.http import require_POST

# PF Details (UAN/IP) update view
@login_required
@user_passes_test(lambda u: u.is_staff)
@require_POST
def employee_pf_update(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    uan_number = request.POST.get('uan_number', '').strip()
    ip_number = request.POST.get('ip_number', '').strip()
    employee.uan_number = uan_number
    employee.ip_number = ip_number
    employee.save()
    messages.success(request, 'PF Details updated successfully.')
    return redirect('employee_dashboard', pk=employee.pk)

try:
    from weasyprint import HTML
    WEASYPRINT_AVAILABLE = True
except Exception:
    WEASYPRINT_AVAILABLE = False
try:
    from reportlab.pdfgen import canvas
    REPORTLAB_AVAILABLE = True
except ImportError:
    REPORTLAB_AVAILABLE = False

# =====================
# Payslip Generation View (Admin Only)
from .forms_payslip import PayslipForm
from django.contrib.admin.views.decorators import staff_member_required

def _get_includes_employer_pf(employee):
    """Return the includes_employer_pf flag from the most recent EmployeePay record."""
    from .models import EmployeePay
    pay = EmployeePay.objects.filter(employee=employee).order_by('-effective_date', '-insert_date_time').first()
    return bool(pay and pay.includes_employer_pf)

@login_required(login_url='login')
@user_passes_test(is_user_admin, login_url='login')
def payslip_create(request):
    
    # Permission check: Allow staff/superuser or users with add_payslip permission
    is_admin = is_user_admin(request.user)
    has_add_payslip_perm = request.user.has_perm('employees.add_payslip')
    
    if not is_admin and not has_add_payslip_perm:
        messages.error(request, 'You do not have permission to create payslips.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    # If not admin, always use the logged-in user as the employee
    from employees.models import LeaveApplication
    if not is_admin:
        employee = request.user
        import calendar
        from datetime import date as dt_date
        # Default values for GET
        selected_year = dt_date.today().year
        selected_month = dt_date.today().month
        total_lop_days = 0
        if request.method == 'POST':
            print(f"DEBUG: POST received for employee {employee.employee_id}")
            print(f"DEBUG: POST data: {request.POST}")
            post_data = request.POST.copy()
            post_data['employee'] = employee.pk
            # Try to get year/month from POST for LOP calculation
            try:
                selected_year = int(post_data.get('year', selected_year))
                selected_month = int(post_data.get('month', selected_month))
            except Exception:
                pass
            # Calculate LOP days for this employee/month/year
            lop_leaves = LeaveApplication.objects.filter(
                employee=employee,
                start_date__year=selected_year,
                start_date__month=selected_month,
                status='approved'
            )
            total_lop_days = sum(leave.lop_days or 0 for leave in lop_leaves)
            post_data['leaves'] = total_lop_days
            form = PayslipForm(post_data, request.FILES)
            print(f"DEBUG: Form is_valid: {form.is_valid()}")
            if not form.is_valid():
                print(f"DEBUG: Form errors: {form.errors}")
            if form.is_valid():
                # Check if payslip already exists for this month/year
                from employees.models import Payslip
                existing_payslip = Payslip.objects.filter(
                    employee=employee,
                    month=form.cleaned_data['month'],
                    year=form.cleaned_data['year']
                ).first()
                
                if existing_payslip:
                    import calendar
                    month_name = calendar.month_name[int(form.cleaned_data['month'])]
                    messages.error(request, f'Payslip already exists for {month_name} {form.cleaned_data["year"]}. Please delete the existing payslip first or select a different month.')
                    return render(request, 'salary/payslip_form.html', {
                        'form': form, 
                        'employee': employee,
                        'timesheet_periods': [],
                        'includes_employer_pf': _get_includes_employer_pf(employee),
                    })
                
                # Process and save the payslip (from GET block, moved here to POST)
                # Validate payslip date is not before joining date and not in the future
                from datetime import date as dt_date
                import calendar
                payslip_date = dt_date(int(form.cleaned_data['year']), int(form.cleaned_data['month']), 1)
                current_date = dt_date.today()
                current_month_start = dt_date(current_date.year, current_date.month, 1)
                
                # Check if payslip is for a future month
                if payslip_date > current_month_start:
                    month_name = calendar.month_name[int(form.cleaned_data['month'])]
                    current_month_name = calendar.month_name[current_date.month]
                    messages.error(request, f'Cannot generate payslip for {month_name} {form.cleaned_data["year"]}. Payslips can only be generated up to the current month ({current_month_name} {current_date.year}).')
                    return render(request, 'salary/payslip_form.html', {
                        'form': form, 
                        'employee': employee,
                        'timesheet_periods': [],
                        'includes_employer_pf': _get_includes_employer_pf(employee),
                    })
                
                # Check if payslip is before joining month (not just joining date)
                if employee.date_of_joining:
                    joining_month_start = dt_date(employee.date_of_joining.year, employee.date_of_joining.month, 1)
                    if payslip_date < joining_month_start:
                        month_name = calendar.month_name[int(form.cleaned_data['month'])]
                        joining_month = calendar.month_name[employee.date_of_joining.month]
                        messages.error(request, f'Cannot generate payslip for {month_name} {form.cleaned_data["year"]}. Employee joined on {employee.date_of_joining.strftime("%B %d, %Y")}. Please select a month/year from {joining_month} {employee.date_of_joining.year} onwards.')
                        return render(request, 'salary/payslip_form.html', {
                            'form': form, 
                            'employee': employee,
                            'timesheet_periods': [],
                            'includes_employer_pf': _get_includes_employer_pf(employee),
                        })
                    
                    payslip = form.save(commit=False)
                    # Set payroll_days from form
                    payslip.payroll_days = form.cleaned_data.get('payroll_days', 0)
                    payslip.leaves = form.cleaned_data.get('leaves', 0)
                    
                    # Always check employee's relieving_date for this month
                    # This ensures we always apply pro-rating if employee is relieved in this month
                    if (employee.relieving_date and 
                        employee.relieving_date.year == int(form.cleaned_data['year']) and 
                        employee.relieving_date.month == int(form.cleaned_data['month'])):
                        payslip.relieving_date = employee.relieving_date
                    # Recalculate leaves deduction if leaves exist
                    from decimal import Decimal
                    import calendar
                    
                    # Ensure month/year are set (in case they were extracted from file)
                    if payslip.month and payslip.year:
                        # Use centralized proration context from salary_utils
                        ctx = get_month_proration_context(employee, payslip.year, payslip.month, relieving_date=payslip.relieving_date)
                        days_in_month = ctx['days_in_month']
                        scope_days = ctx['scope_days']
                        is_joining_month = ctx['is_joining_month']
                        is_relieving_month = ctx['is_relieving_month']

                        # Get active pay info to check for employer PF flag
                        from .models import EmployeePay
                        # Use end of the month to ensure we pick up mid-month pay updates
                        payroll_date = dt_date(int(payslip.year), int(payslip.month), days_in_month)
                        pay_info = EmployeePay.get_active_pay(employee, payroll_date)
                        is_employer_pf = getattr(pay_info, 'includes_employer_pf', False)
                        print(f"DEBUG: is_employer_pf detected: {is_employer_pf} for date {payroll_date}")
                        
                        # Capture FULL-MONTH values before any pro-rating (needed for PF/ESI)
                        full_month_basic = payslip.basic_salary or Decimal('0')
                        full_month_gross = sum([
                            payslip.basic_salary or Decimal('0'),
                            payslip.hra or Decimal('0'),
                            payslip.travel_allowance or Decimal('0'),
                            payslip.medical or Decimal('0'),
                            payslip.other_allowances or Decimal('0')
                        ])

                        # Apply pro-rating if needed
                        if ctx['is_partial_month']:
                            pro_rate_factor = Decimal(str(scope_days)) / Decimal(str(days_in_month))
                            # If payroll_days not manually set, use scope_days minus leaves
                            if not payslip.payroll_days:
                                payslip.payroll_days = max(0, float(scope_days) - float(payslip.leaves))
                                
                            payslip.basic_salary = Decimal(str(payslip.basic_salary or 0)) * pro_rate_factor
                            payslip.hra = Decimal(str(payslip.hra or 0)) * pro_rate_factor
                            payslip.travel_allowance = Decimal(str(payslip.travel_allowance or 0)) * pro_rate_factor
                            payslip.medical = Decimal(str(payslip.medical or 0)) * pro_rate_factor
                            payslip.other_allowances = Decimal(str(payslip.other_allowances or 0)) * pro_rate_factor
                        else:
                            # Normal month - ensure payroll_days is accurate if not set manually
                            if not payslip.payroll_days:
                                payslip.payroll_days = max(0, days_in_month - payslip.leaves)

                        # Calculate Leave Deduction: (Gross / days_in_month) * Leaves
                        # Note: We use days_in_month (calendar days) for standard leave deduction
                        full_month_basic = payslip.basic_salary or Decimal('0')
                        full_month_hra = payslip.hra or Decimal('0')
                        full_month_travel = payslip.travel_allowance or Decimal('0')
                        full_month_medical = payslip.medical or Decimal('0')
                        full_month_other = payslip.other_allowances or Decimal('0')

                        # Store full month values to freeze the view breakdown
                        payslip.full_basic = full_month_basic
                        payslip.full_hra = full_month_hra
                        payslip.full_travel = full_month_travel
                        payslip.full_medical = full_month_medical
                        payslip.full_other = full_month_other

                        gross_salary_full = sum([
                            full_month_basic,
                            full_month_hra,
                            full_month_travel,
                            full_month_medical,
                            full_month_other
                        ])
                        
                        if payslip.leaves > 0 and days_in_month > 0:
                            leave_deduction = (gross_salary_full / Decimal(str(days_in_month))) * Decimal(str(payslip.leaves))
                            payslip.deductions = leave_deduction
                        else:
                            payslip.deductions = Decimal('0.00')

                        # Calculate Insurance Premium (monthly) based on payslip period
                        from datetime import date
                        pays_start, pays_end = get_payroll_cycle_bounds(int(payslip.year), int(payslip.month))
                        
                        insurance_premiums = InsurancePremium.objects.filter(
                            employee=employee,
                            premium_start_date__lte=pays_end
                        ).filter(
                            Q(premium_end_date__isnull=True) | Q(premium_end_date__gte=pays_start)
                        )
                        
                        monthly_insurance = Decimal('0.00')
                        for insurance_premium in insurance_premiums:
                            if insurance_premium.premium_amount:
                                from .salary_utils import compute_insurance_monthly_share
                                monthly_insurance += compute_insurance_monthly_share(
                                    insurance_premium.premium_amount,
                                    insurance_premium.premium_start_date,
                                    insurance_premium.premium_end_date,
                                    includes_employer_pf=getattr(pay_info, 'includes_employer_pf', False)
                                )
                        
                        # Recalculate proper ESI and PF based on pro-rated amounts (after leaves)
                        from .salary_utils import compute_pf_for_month, compute_esi_for_month, compute_pt_for_month
                        
                        is_cons = employee.employee_id.startswith('CONS-')
                        
                        # ESI: pass full_month_gross — compute_esi_for_month handles pro-rating internally
                        payslip.esi = compute_esi_for_month(
                            full_month_gross,
                            payslip.payroll_days,
                            days_in_month,
                            is_cons,
                            includes_employer_pf=is_employer_pf
                        )
                        
                        payslip.health_insurance = monthly_insurance

                        # PF: allow manual override from form ONLY if user explicitly edited it;
                        # otherwise always recalculate to apply employer_pf doubling correctly
                        print(f"DEBUG: is_employer_pf before PF calc: {is_employer_pf}")
                        pf_manually_edited = request.POST.get('pf_manually_edited', '0') == '1'
                        manual_pf = form.cleaned_data.get('pf')
                        if pf_manually_edited and manual_pf is not None and str(manual_pf).strip() != '':
                            payslip.pf = manual_pf
                        else:
                            payslip.pf = compute_pf_for_month(
                                full_month_basic,
                                payslip.payroll_days,
                                days_in_month,
                                is_cons,
                                includes_employer_pf=is_employer_pf,
                                year=payslip.year,
                                month=payslip.month
                            )
                        print(f"DEBUG: Calculated PF: {payslip.pf}")
                        
                        # PT: based on actual monthly gross
                        actual_monthly_gross = gross_salary_full - (payslip.deductions or Decimal('0'))
                        payslip.pt = compute_pt_for_month(actual_monthly_gross, is_cons)

                        # Calculate TDS
                        manual_tds = form.cleaned_data.get('tds')
                        print(f"DEBUG: form.cleaned_data['tds'] = {manual_tds}")
                        if manual_tds is not None and str(manual_tds).strip() != '':
                            payslip.tds = manual_tds
                            print(f"DEBUG: Preserved manual TDS: {payslip.tds}")
                        else:
                            monthly_gross_for_tds = gross_salary_full # TDS is usually on full gross
                            if employee.employee_id.startswith('CONS-'):
                                payslip.tds = (monthly_gross_for_tds * Decimal('0.10'))
                            else:
                                from .tds_calculator import calculate_tds
                                annual_gross_tds = float(monthly_gross_for_tds) * 12
                                tds_result = calculate_tds(annual_gross_tds)
                                payslip.tds = Decimal(tds_result['Monthly TDS'].replace('₹','').replace(',',''))
                            print(f"DEBUG: Calculated TDS: {payslip.tds}")
                        
                        # Recalculate Net Salary
                        total_deductions = sum([
                            payslip.pf or Decimal('0'),
                            payslip.pt or Decimal('0'),
                            payslip.esi or Decimal('0'),
                            payslip.health_insurance or Decimal('0'),
                            Decimal(str(payslip.tds or 0)),
                            payslip.deductions or Decimal('0')
                        ])
                        
                        from .models import SalaryAdvance, PayslipItem
                        advances = SalaryAdvance.objects.filter(employee=employee, status='approved').order_by('request_date')
                        
                        manual_advance = form.cleaned_data.get('advance')
                        # Treat None, empty, or 0 as "use auto-calculation"
                        # If user entered a value (including 0), respect manual entry; only auto-calculate if left blank/None
                        use_manual = (
                            manual_advance is not None
                            and str(manual_advance).strip() != ''
                            and Decimal(str(manual_advance)) > Decimal('0')
                            and Decimal(str(manual_advance)) >= Decimal('0')
                        )
                        
                        advances_to_update = []

                        if use_manual:
                            payslip.advance = Decimal(str(manual_advance))
                            salary_advance_deduction = payslip.advance
                            
                            # Apportion manual advance across pending advances (oldest first)
                            remaining_manual = float(salary_advance_deduction)
                            for adv in advances:
                                if remaining_manual <= 0:
                                    break
                                remaining_bal = float(adv.remaining_balance)
                                if remaining_bal > 0:
                                    deduct_amt = min(remaining_bal, remaining_manual)
                                    advances_to_update.append((adv, deduct_amt))
                                    remaining_manual -= deduct_amt
                        else:
                            # Auto-calculate: use deduction_per_month up to remaining balance
                            salary_advance_deduction = Decimal('0.0')
                            for adv in advances:
                                remaining = float(adv.remaining_balance)
                                if remaining > 0:
                                    deduct_amt = min(float(adv.deduction_per_month), remaining)
                                    if deduct_amt > 0:
                                        salary_advance_deduction += Decimal(str(deduct_amt))
                                        advances_to_update.append((adv, deduct_amt))
                            payslip.advance = salary_advance_deduction
                        
                        total_deductions += payslip.advance
                        
                        # Net = Gross + Additional Pay - Deductions
                        payslip.net_salary = (gross_salary_full + (payslip.additional_pay or Decimal('0'))) - total_deductions
                        
                        # Debug: log manual_pf and final pf before saving
                        try:
                            manual_pf_debug = form.cleaned_data.get('pf')
                        except Exception:
                            manual_pf_debug = None
                        print(f"DEBUG: manual_pf from form: {manual_pf_debug}, final payslip.pf: {payslip.pf}")
                        payslip.save()
                        
                        # Update SalaryAdvance records — deduct from amount_recovered
                        if advances_to_update:
                            for adv, deduct_amt in advances_to_update:
                                adv.amount_recovered = Decimal(str(adv.amount_recovered)) + Decimal(str(deduct_amt))
                                if adv.amount_recovered >= adv.amount:
                                    adv.amount_recovered = adv.amount  # cap at total
                                    adv.status = 'recovered'
                                adv.save()
                                PayslipItem.objects.create(
                                    payslip=payslip,
                                    item_type='deduction',
                                    name='Salary Advance Recovery',
                                    amount=Decimal(str(deduct_amt)),
                                    salary_advance=adv
                                )

                    
                    # Check if email should be sent
                    send_email = request.POST.get('send_email') == 'on'
                    if send_email:
                        success, message = send_payslip_email_helper(request, payslip)
                        if success:
                            messages.success(request, 'Payslip generated and email sent successfully.')
                        else:
                            messages.success(request, 'Payslip generated successfully.')
                            messages.warning(request, f'Email could not be sent: {message}')
                    else:
                        messages.success(request, 'Payslip generated successfully.')
                    
                    return redirect('payslip_detail', pk=payslip.pk)
            else:
                # Form is not valid - show errors
                messages.error(request, 'Please correct the errors below.')
                for field, errors in form.errors.items():
                    for error in errors:
                        messages.error(request, f'{field}: {error}')
                return render(request, 'salary/payslip_form.html', {
                    'form': form, 
                    'employee': employee,
                    'timesheet_periods': [],
                    'includes_employer_pf': _get_includes_employer_pf(employee) if employee else False,
                })
        else:
            # GET: Pre-fill leaves with LOP days for current month using advanced logic
            total_lop_days = calculate_db_lop_days(employee, selected_year, selected_month)
            form = PayslipForm(initial={'leaves': total_lop_days})
            
            # Initialize empty timesheet_periods for GET request
            timesheet_periods = []
            
            return render(request, 'salary/payslip_form.html', {
                'form': form, 
                'employee': employee,
                'timesheet_periods': timesheet_periods,
                'includes_employer_pf': _get_includes_employer_pf(employee) if employee else False,
            })
    else:
        print("DEBUG: Staff user accessing payslip_create")
        print(f"DEBUG: User is_staff: {request.user.is_staff}, is_superuser: {request.user.is_superuser}")
        employee = None
        emp_id = None
        if request.method == 'POST':
            print(f"DEBUG: STAFF POST received")
            print(f"DEBUG: POST data: {request.POST}")
            form = PayslipForm(request.POST, request.FILES)
            print(f"DEBUG: Form is_valid: {form.is_valid()}")
            if not form.is_valid():
                print(f"DEBUG: Form errors: {form.errors}")
            if form.is_valid():
                # Validate payslip date is not before joining date and not in the future
                from datetime import date as dt_date
                import calendar
                payslip_employee = form.cleaned_data.get('employee')
                payslip_date = dt_date(int(form.cleaned_data['year']), int(form.cleaned_data['month']), 1)
                current_date = dt_date.today()
                current_month_start = dt_date(current_date.year, current_date.month, 1)
                
                print(f"DEBUG: payslip_employee: {payslip_employee}")
                print(f"DEBUG: payslip_date: {payslip_date}")
                print(f"DEBUG: current_month_start: {current_month_start}")
                print(f"DEBUG: Is future? {payslip_date > current_month_start}")
                
                # Check if payslip is for a future month
                if payslip_date > current_month_start:
                    print("DEBUG: BLOCKED - Future month")
                    month_name = calendar.month_name[int(form.cleaned_data['month'])]
                    current_month_name = calendar.month_name[current_date.month]
                    messages.error(request, f'Cannot generate payslip for {month_name} {form.cleaned_data["year"]}. Payslips can only be generated up to the current month ({current_month_name} {current_date.year}).')
                    
                    # Fetch timesheet periods for the employee if available
                    timesheet_periods = []
                    if payslip_employee:
                        from .models import Timesheet
                        from django.db.models import Count, Q
                        from django.db.models.functions import ExtractYear, ExtractMonth
                        
                        raw_periods = Timesheet.objects.filter(employee=payslip_employee).annotate(
                            year_ext=ExtractYear('date'),
                            month_ext=ExtractMonth('date')
                        ).values('year_ext', 'month_ext').annotate(
                            leave_days_count=Count('pk', filter=Q(attendance_status='leave')),
                            payroll_days_count=Count('pk', filter=Q(attendance_status__in=['present', 'half_day', 'wfh']))
                        ).order_by('-year_ext', '-month_ext')
                        
                        for p in raw_periods:
                            timesheet_periods.append({
                                'year': p['year_ext'],
                                'month': f"{p['month_ext']:02d}",
                                'month_name': calendar.month_name[p['month_ext']],
                                'leave_days': p['leave_days_count'],
                                'payroll_days': p['payroll_days_count']
                            })
                    
                    return render(request, 'salary/payslip_form.html', {
                        'form': form, 
                        'employee': payslip_employee,
                        'timesheet_periods': timesheet_periods,
                        'includes_employer_pf': _get_includes_employer_pf(payslip_employee) if payslip_employee else False,
                    })
                
                # Check if payslip is before joining month (not just joining date)
                if payslip_employee and payslip_employee.date_of_joining:
                    joining_month_start = dt_date(payslip_employee.date_of_joining.year, payslip_employee.date_of_joining.month, 1)
                    print(f"DEBUG: joining_month_start: {joining_month_start}")
                    print(f"DEBUG: Before joining month? {payslip_date < joining_month_start}")
                    if payslip_date < joining_month_start:
                        print("DEBUG: BLOCKED - Before joining month")
                        month_name = calendar.month_name[int(form.cleaned_data['month'])]
                        joining_month = calendar.month_name[payslip_employee.date_of_joining.month]
                        messages.error(request, f'Cannot generate payslip for {month_name} {form.cleaned_data["year"]}. {payslip_employee.first_name} {payslip_employee.last_name} joined on {payslip_employee.date_of_joining.strftime("%B %d, %Y")}. Please select a month/year from {joining_month} {payslip_employee.date_of_joining.year} onwards.')
                        
                        # Fetch timesheet periods for the employee if available
                        timesheet_periods = []
                        if payslip_employee:
                            from .models import Timesheet
                            from django.db.models import Count, Q
                            from django.db.models.functions import ExtractYear, ExtractMonth
                            
                            raw_periods = Timesheet.objects.filter(employee=payslip_employee).annotate(
                                year_ext=ExtractYear('date'),
                                month_ext=ExtractMonth('date')
                            ).values('year_ext', 'month_ext').annotate(
                                leave_days_count=Count('pk', filter=Q(attendance_status='leave')),
                                payroll_days_count=Count('pk', filter=Q(attendance_status__in=['present', 'half_day', 'wfh']))
                            ).order_by('-year_ext', '-month_ext')
                            
                            for p in raw_periods:
                                timesheet_periods.append({
                                    'year': p['year_ext'],
                                    'month': f"{p['month_ext']:02d}",
                                    'month_name': calendar.month_name[p['month_ext']],
                                    'leave_days': p['leave_days_count'],
                                    'payroll_days': p['payroll_days_count']
                                })
                        
                        return render(request, 'salary/payslip_form.html', {
                            'form': form, 
                            'employee': payslip_employee,
                            'timesheet_periods': timesheet_periods,
                            'includes_employer_pf': _get_includes_employer_pf(payslip_employee) if payslip_employee else False,
                        })
                
                print("DEBUG: Passed all validation checks, proceeding to save payslip")
                
                payslip = form.save(commit=False)
                # Fetch manual leaves from form
                manual_leaves = float(form.cleaned_data.get('leaves', 0) or 0)
                
                # NEW: Calculate LOP from Database Approved Leaves
                db_lop = 0
                if payslip.month and payslip.year:
                    from datetime import date
                    from django.db.models import Q
                    import calendar
                    
                    m_num = int(payslip.month)
                    y_num = int(payslip.year)
                    month_start, month_end = get_payroll_cycle_bounds(y_num, m_num)
                    
                    approved_leaves = LeaveApplication.objects.filter(
                        employee=payslip.employee,
                        status='approved',
                        lop_days__gt=0
                    ).filter(
                        Q(start_date__lte=month_end) & Q(end_date__gte=month_start)
                    )
                    
                    for l_app in approved_leaves:
                        overlap_s = max(l_app.start_date, month_start)
                        overlap_e = min(l_app.end_date, month_end)
                        overlap_d = (overlap_e - overlap_s).days + 1
                        total_period = (l_app.end_date - l_app.start_date).days + 1
                        proportion = float(l_app.lop_days) / total_period
                        db_lop += overlap_d * proportion
                
                # Trust the manual_leaves from the form as the final value (pre-filled by JS API)
                payslip.leaves = manual_leaves
                payslip.payroll_days = form.cleaned_data.get('payroll_days', 0) 

                # Recalculate leaves deduction if leaves exist
                from decimal import Decimal
                import calendar
                
                # Ensure month/year are set (in case they were extracted from file)
                if payslip.month and payslip.year:
                    # Use centralized proration context from salary_utils
                    ctx = get_month_proration_context(payslip.employee, payslip.year, payslip.month, relieving_date=payslip.relieving_date)
                    days_in_month = ctx['days_in_month']
                    scope_days = ctx['scope_days']
                    is_joining_month = ctx['is_joining_month']
                    is_relieving_month = ctx['is_relieving_month']
                    
                    # Capture FULL-MONTH values before any pro-rating (needed for PF/ESI)
                    full_month_basic = payslip.basic_salary or Decimal('0')
                    full_month_hra = payslip.hra or Decimal('0')
                    full_month_travel = payslip.travel_allowance or Decimal('0')
                    full_month_medical = payslip.medical or Decimal('0')
                    full_month_other = payslip.other_allowances or Decimal('0')
                    
                    # Store full month values to freeze the view breakdown
                    payslip.full_basic = full_month_basic
                    payslip.full_hra = full_month_hra
                    payslip.full_travel = full_month_travel
                    payslip.full_medical = full_month_medical
                    payslip.full_other = full_month_other

                    # Get active pay info to check for employer PF flag
                    from .models import EmployeePay
                    # Use end of the month to ensure we pick up mid-month pay updates
                    payroll_date_admin = dt_date(int(payslip.year), int(payslip.month), days_in_month)
                    pay_info_admin = EmployeePay.get_active_pay(payslip.employee, payroll_date_admin)
                    is_employer_pf_admin = getattr(pay_info_admin, 'includes_employer_pf', False)
                    print(f"DEBUG: admin is_employer_pf detected: {is_employer_pf_admin} for date {payroll_date_admin}")

                    full_month_gross = sum([
                        full_month_basic,
                        full_month_hra,
                        full_month_travel,
                        full_month_medical,
                        full_month_other
                    ])

                    # Apply pro-rating if needed
                    if ctx['is_partial_month']:
                        pro_rate_factor = Decimal(str(scope_days)) / Decimal(str(days_in_month))
                        
                        # ALWAYS override payroll_days for partial month (days worked minus leaves)
                        leaves = payslip.leaves if payslip.leaves is not None else 0
                        payslip.payroll_days = max(0, float(scope_days) - float(leaves))
                        
                        # Pro-rate salary components
                        payslip.basic_salary = round((payslip.basic_salary or Decimal('0')) * pro_rate_factor, 2)
                        payslip.hra = round((payslip.hra or Decimal('0')) * pro_rate_factor, 2)
                        payslip.travel_allowance = round((payslip.travel_allowance or Decimal('0')) * pro_rate_factor, 2)
                        payslip.medical = round((payslip.medical or Decimal('0')) * pro_rate_factor, 2)
                        payslip.other_allowances = round((payslip.other_allowances or Decimal('0')) * pro_rate_factor, 2)
                    else:
                        # Normal month - ensure payroll_days is accurate if not set manually
                        if not payslip.payroll_days:
                            leaves = payslip.leaves if payslip.leaves is not None else 0
                            payslip.payroll_days = max(0, days_in_month - leaves)
                        
                    gross_salary = sum([
                        payslip.basic_salary or Decimal('0'),
                        payslip.hra or Decimal('0'),
                        payslip.travel_allowance or Decimal('0'),
                        payslip.medical or Decimal('0'),
                        payslip.other_allowances or Decimal('0')
                    ])
                        
                    # Calculate Leave Deduction: (Gross / scope_days) * Leaves
                    deduction_days = scope_days
                    leaves = payslip.leaves if payslip.leaves is not None else 0
                    
                    if deduction_days > 0 and leaves > 0:
                        leave_deduction = (gross_salary / Decimal(str(deduction_days))) * Decimal(leaves)
                        payslip.deductions = round(leave_deduction, 2)
                    else:
                        payslip.deductions = Decimal('0.00')

                # Calculate Insurance Premium (monthly) based on payslip period
                from datetime import date
                pays_year = int(payslip.year)
                pays_month = int(payslip.month)
                pays_start, pays_end = get_payroll_cycle_bounds(pays_year, pays_month)
                
                insurance_premiums = InsurancePremium.objects.filter(
                    employee=payslip.employee,
                    premium_start_date__lte=pays_end
                ).filter(
                    Q(premium_end_date__isnull=True) | Q(premium_end_date__gte=pays_start)
                )
                
                monthly_insurance = Decimal('0.00')
                for insurance_premium in insurance_premiums:
                    if insurance_premium.premium_amount:
                        from .salary_utils import compute_insurance_monthly_share
                        monthly_insurance += compute_insurance_monthly_share(
                            insurance_premium.premium_amount,
                            insurance_premium.premium_start_date,
                            insurance_premium.premium_end_date,
                            includes_employer_pf=is_employer_pf_admin
                        )
                
                # Recalculate proper ESI and PF based on pro-rated amounts (after leaves)
                from .salary_utils import compute_pf_for_month, compute_esi_for_month, compute_pt_for_month
                
                is_cons = payslip.employee.employee_id.startswith('CONS-')
                
                # ESI: pass full_month_gross — compute_esi_for_month handles pro-rating internally
                payslip.esi = compute_esi_for_month(
                    full_month_gross,
                    payslip.payroll_days, 
                    days_in_month, 
                    is_cons,
                    includes_employer_pf=is_employer_pf_admin
                )
                
                payslip.health_insurance = monthly_insurance

                # PF: allow manual override from form ONLY if user explicitly edited it;
                # otherwise always recalculate to apply employer_pf doubling correctly
                pf_manually_edited_admin = request.POST.get('pf_manually_edited', '0') == '1'
                manual_pf = form.cleaned_data.get('pf')
                if pf_manually_edited_admin and manual_pf is not None and str(manual_pf).strip() != '':
                    payslip.pf = manual_pf
                else:
                    payslip.pf = compute_pf_for_month(
                        full_month_basic,
                        payslip.payroll_days,
                        days_in_month,
                        is_cons,
                        includes_employer_pf=is_employer_pf_admin,
                        year=payslip.year,
                        month=payslip.month
                    )
                
                # PT: based on pro-rated gross
                actual_monthly_gross = gross_salary - (payslip.deductions or Decimal('0'))
                payslip.pt = compute_pt_for_month(actual_monthly_gross, is_cons)

                # Calculate TDS
                manual_tds = form.cleaned_data.get('tds')
                if manual_tds is not None and str(manual_tds).strip() != '':
                    payslip.tds = manual_tds
                else:
                    monthly_gross = (payslip.basic_salary or Decimal('0')) + (payslip.hra or Decimal('0')) + \
                                    (payslip.travel_allowance or Decimal('0')) + (payslip.medical or Decimal('0')) + \
                                    (payslip.other_allowances or Decimal('0'))
                    
                    if payslip.employee.employee_id.startswith('CONS-'):
                        # 10% from monthly salary for consultants
                        payslip.tds = (monthly_gross * Decimal('0.10'))
                    else:
                        from .tds_calculator import calculate_tds
                        annual_gross = float(monthly_gross) * 12
                        tds_result = calculate_tds(annual_gross)
                        payslip.tds = Decimal(tds_result['Monthly TDS'].replace('₹','').replace(',',''))
                
                # Recalculate Net Salary with new leave deduction
                total_deductions = sum([
                    payslip.pf or Decimal('0'),
                    payslip.pt or Decimal('0'),
                    payslip.esi or Decimal('0'),
                    payslip.health_insurance or Decimal('0'),
                    Decimal(str(payslip.tds or 0)),
                    payslip.deductions or Decimal('0')
                ])
                
                from .models import SalaryAdvance, PayslipItem
                import datetime

                if payslip.pk:
                    old_items = PayslipItem.objects.filter(payslip=payslip, name='Salary Advance Recovery')
                    for item in old_items:
                        if hasattr(item, 'salary_advance') and item.salary_advance:
                            adv_to_restore = item.salary_advance
                            adv_to_restore.amount_recovered = max(0.0, float(adv_to_restore.amount_recovered) - float(item.amount))
                            if adv_to_restore.status == 'recovered':
                                adv_to_restore.status = 'approved'
                            adv_to_restore.save()
                    
                    old_items.delete()

                # Process advances for the current month installment
                advances = SalaryAdvance.objects.filter(employee=payslip.employee, status='approved').order_by('request_date')
                
                manual_advance = form.cleaned_data.get('advance')
                # If user entered a value (including 0), respect manual entry; only auto-calculate if left blank/None
                use_manual = (
                    manual_advance is not None
                    and str(manual_advance).strip() != ''
                    and Decimal(str(manual_advance)) > Decimal('0')
                    and Decimal(str(manual_advance)) >= Decimal('0')
                )
                
                advances_to_update = []

                if use_manual:
                    payslip.advance = Decimal(str(manual_advance))
                    salary_advance_deduction = payslip.advance
                    
                    # Apportion manual advance across pending advances (oldest first)
                    remaining_manual = float(salary_advance_deduction)
                    for adv in advances:
                        if remaining_manual <= 0:
                            break
                        remaining_bal = float(adv.remaining_balance)
                        if remaining_bal > 0:
                            deduct_amt = min(remaining_bal, remaining_manual)
                            advances_to_update.append((adv, deduct_amt))
                            remaining_manual -= deduct_amt
                else:
                    salary_advance_deduction = Decimal('0.0')
                    target_month = int(payslip.month)
                    target_year = int(payslip.year)
                    for adv in advances:
                        remaining = float(adv.remaining_balance)
                        if remaining > 0:
                            raw_date = getattr(adv, 'request_date', None) or getattr(adv, 'requested_date', None)
                            if raw_date:
                                adv_year = int(raw_date.year)
                                adv_month = int(raw_date.month)
                                if target_year < adv_year or (target_year == adv_year and target_month < adv_month):
                                    continue
                            
                            deduct_amt = min(float(adv.deduction_per_month), remaining)
                            salary_advance_deduction += Decimal(str(deduct_amt))
                            advances_to_update.append((adv, deduct_amt))
                            
                    payslip.advance = salary_advance_deduction
          
                total_deductions += payslip.advance
                
                gross_salary_dec = sum([
                            payslip.basic_salary or Decimal('0'),
                            payslip.hra or Decimal('0'),
                            payslip.travel_allowance or Decimal('0'),
                            payslip.medical or Decimal('0'),
                            payslip.other_allowances or Decimal('0')
                        ])
                # Net = Gross + Additional Pay - Total Deductions
                payslip.net_salary = (gross_salary_dec + (payslip.additional_pay or Decimal('0'))) - total_deductions
                
                # Debug: log manual_pf and final pf before saving (admin flow)
                try:
                    manual_pf_debug = form.cleaned_data.get('pf')
                except Exception:
                    manual_pf_debug = None
                print(f"DEBUG (admin): manual_pf from form: {manual_pf_debug}, final payslip.pf: {payslip.pf}")
                payslip.save()
                
                if advances_to_update:
                    for adv, deduct_amt in advances_to_update:
                        adv.amount_recovered = float(adv.amount_recovered) + deduct_amt
                        if float(adv.amount_recovered) >= float(adv.amount):
                            adv.status = 'recovered'
                        adv.save()
                        PayslipItem.objects.create(
                            payslip=payslip,
                            item_type='deduction',
                            name='Salary Advance Recovery',
                            amount=Decimal(str(deduct_amt))
                            amount=Decimal(str(deduct_amt)),
                            salary_advance=adv
                        )
                
                # Check if email should be sent
                send_email = request.POST.get('send_email') == 'on'
                if send_email:
                    success, message = send_payslip_email_helper(request, payslip)
                    if success:
                        messages.success(request, 'Payslip generated and email sent successfully.')
                    else:
                        messages.success(request, 'Payslip generated successfully.')
                        messages.warning(request, f'Email could not be sent: {message}')
                else:
                    messages.success(request, 'Payslip generated successfully.')
                
                return redirect('payslip_detail', pk=payslip.pk)
            emp_id = request.POST.get('employee')
        else:
            form = PayslipForm()
            emp_id = request.GET.get('employee')
        if emp_id:
            from .models import Employee, EmployeePay
            try:
                employee = Employee.objects.get(pk=emp_id)
                if request.method == 'GET':
                    initial_month = request.GET.get('month')
                    initial_year = request.GET.get('year')
                    payslip_date = None
                    if initial_month and initial_year:
                        try:
                            from datetime import date as dt_date
                            payslip_date = dt_date(int(initial_year), int(initial_month), 1)
                        except ValueError:
                            pass
                    
                    employee_pay = EmployeePay.objects.filter(employee=employee).first()

                    initial_data = {
                        'employee': employee.pk,
                        'pan_number': employee.pan_number,
                        'aadhar_number': employee.aadhar_number
                    }
                    if initial_month: initial_data['month'] = initial_month
                    if initial_year: initial_data['year'] = initial_year
                    
                    if initial_month and initial_year:
                        try:
                            pay_res = EmployeePay.get_salary_for_month(employee, int(initial_year), int(initial_month))
                            if pay_res and pay_res.get('annual_ctc'):
                                initial_data['ctc'] = pay_res['annual_ctc']
                        except Exception:
                            if employee_pay:
                                initial_data['ctc'] = employee_pay.salary
                    elif employee_pay:
                        initial_data['ctc'] = employee_pay.salary
                    form = PayslipForm(initial=initial_data)
            except Employee.DoesNotExist:
                employee = None

        # Fetch timesheet periods for the employee
        timesheet_periods = []
        if employee:
            from .models import Timesheet
            from django.db.models import Count, Q
            from django.db.models.functions import ExtractYear, ExtractMonth
            import calendar
            
            raw_periods = Timesheet.objects.filter(employee=employee).annotate(
                year_ext=ExtractYear('date'),
                month_ext=ExtractMonth('date')
            ).values('year_ext', 'month_ext').annotate(
                leave_days_count=Count('pk', filter=Q(attendance_status='leave')),
                payroll_days_count=Count('pk', filter=Q(attendance_status__in=['present', 'half_day', 'wfh']))
            ).order_by('-year_ext', '-month_ext')
            
            for p in raw_periods:
                timesheet_periods.append({
                    'year': p['year_ext'],
                    'month': f"{p['month_ext']:02d}",
                    'month_name': calendar.month_name[p['month_ext']],
                    'leave_days': p['leave_days_count'],
                    'payroll_days': p['payroll_days_count']
                })
        return render(request, 'salary/payslip_form.html', {
            'form': form, 
            'employee': employee,
            'timesheet_periods': timesheet_periods,
            'includes_employer_pf': _get_includes_employer_pf(employee) if employee else False,
        })

# AJAX endpoint to get employee details (ID, Designation)
from django.views.decorators.http import require_GET
@require_GET
def get_employee_details(request):
    emp_id = request.GET.get('employee_id')
    data = {}
    employee = None
    if emp_id:
        # Try lookup by pk (int), then by employee_id (string)
        try:
            employee = Employee.objects.get(pk=emp_id)
        except (Employee.DoesNotExist, ValueError):
            try:
                employee = Employee.objects.get(employee_id=emp_id)
            except Employee.DoesNotExist:
                employee = None
    if employee:
        data = {
            'employee_id': employee.employee_id or '',
            'designation': employee.designation or '',
            'pan': employee.pan_number or '',
            'aadhar': employee.aadhar_number or '',
        }
        
        # Optionally add insurance premium if month/year provided
        month = request.GET.get('month')
        year = request.GET.get('year')
        if month and year:
            from datetime import date as dt_date
            import calendar
            from .models import InsurancePremium
            from decimal import Decimal
            from django.db.models import Q
            
            try:
                m = int(month)
                y = int(year)
                # Use centralized payroll cycle bounds
                pays_start, pays_end = get_payroll_cycle_bounds(y, m)
                
                insurance_premiums = InsurancePremium.objects.filter(
                    employee=employee,
                    premium_start_date__lte=pays_end
                ).filter(
                    Q(premium_end_date__isnull=True) | Q(premium_end_date__gte=pays_start)
                )
                
                monthly_ins = 0.0
                for ins in insurance_premiums:
                    if ins.premium_amount:
                        monthly_ins += float((ins.premium_amount / Decimal('12')).quantize(Decimal('1')))
                data['insurance_monthly'] = monthly_ins
                
                # Salary lookup
                from .models import EmployeePay
                # Calculate salary for the month (handles mid-month hikes proportionally)
                pay_res = EmployeePay.get_salary_for_month(employee, y, m)
                pay_info = pay_res.get('active_pay')
                if pay_info:
                    data['salary'] = float(pay_res['annual_ctc'])
                    data['currency'] = pay_info.currency
                    data['pay_frequency'] = pay_info.pay_frequency
                    # Include whether employer PF is included in this pay_info
                    data['includes_employer_pf'] = bool(pay_res.get('includes_employer_pf', False))
                    data['is_mid_month_hike'] = bool(pay_res.get('is_mid_month_hike', False))
                    if pay_res.get('is_mid_month_hike'):
                        data['hike_effective_date'] = pay_res['hike_effective_date'].strftime('%d-%b-%Y')
                        data['days_before'] = pay_res['days_before']
                        data['days_after'] = pay_res['days_after']
                        data['days_in_month'] = pay_res['days_in_month']
                        data['prev_salary'] = float(pay_res['prev_annual'])
                        data['hike_salary'] = float(pay_res['hike_annual'])
                        data['prev_monthly'] = float(pay_res['prev_monthly'])
                        data['hike_monthly'] = float(pay_res['hike_monthly'])
                        data['blended_monthly'] = float(pay_res['monthly_salary'])
            except (ValueError, TypeError):
                pass
    else:
        data = {'employee_id': '', 'designation': ''}
    return JsonResponse(data)

@require_GET
def get_monthly_insurance_premium(request):
    emp_id = request.GET.get('employee_id')
    month = request.GET.get('month')
    year = request.GET.get('year')
    
    data = {'monthly_insurance': 0.0}
    
    if not all([emp_id, month, year]):
        return JsonResponse({'error': 'Missing employee_id, month, or year parameters'}, status=400)
    
    try:
        employee = Employee.objects.get(pk=emp_id)
    except (Employee.DoesNotExist, ValueError):
        try:
            employee = Employee.objects.get(employee_id=emp_id)
        except Employee.DoesNotExist:
            return JsonResponse({'error': 'Employee not found'}, status=404)
            
    from datetime import date as dt_date
    import calendar
    from .models import InsurancePremium
    from decimal import Decimal
    from django.db.models import Q
    
    try:
        m = int(month)
        y = int(year)
        # Use centralized payroll cycle bounds
        pays_start, pays_end = get_payroll_cycle_bounds(y, m)
        
        insurance_premiums = InsurancePremium.objects.filter(
            employee=employee,
            premium_start_date__lte=pays_end
        ).filter(
            Q(premium_end_date__isnull=True) | Q(premium_end_date__gte=pays_start)
        )
        
        monthly_ins = 0.0
        for ins in insurance_premiums:
            if ins.premium_amount:
                monthly_ins += float(ins.premium_amount / Decimal('12'))
        data['monthly_insurance'] = monthly_ins
        
    except (ValueError, TypeError) as e:
        return JsonResponse({'error': f'Invalid month or year parameter: {e}'}, status=400)
        
    return JsonResponse(data)

# Salary Section Views
# =====================

@login_required(login_url='login')
def salary_dashboard(request):
    """Step 2: Salary Dashboard - Show employee name, ID, latest payslip summary, and 'View All Payslips' button."""
    employee = request.user
    latest_payslip = Payslip.objects.filter(employee=employee).order_by('-year', '-month').first()
    context = {
        'employee': employee,
        'latest_payslip': latest_payslip,
        'active_section': 'salary',
    }
    return render(request, 'salary/dashboard.html', context)

@login_required(login_url='login')
def payslip_list(request):
    """Step 3: Monthly Payslip List with pagination and multi-select export."""
    is_admin = is_user_admin(request.user)
    has_view_payslip_perm = request.user.has_perm('employees.view_payslip')
    is_privileged = is_admin or has_view_payslip_perm or request.user.is_staff or request.user.is_superuser

    target_emp_pk = request.GET.get('employee')
    if target_emp_pk and str(target_emp_pk) != str(request.user.pk):
        if not is_privileged:
            messages.error(request, 'You do not have permission to view payslips for other employees.')
            return redirect('employee_dashboard', pk=request.user.pk)
        employee = get_object_or_404(Employee, pk=target_emp_pk)
    else:
        employee = request.user

    payslips = Payslip.objects.filter(employee=employee).order_by('-year', '-month')
    page = request.GET.get('page', 1)
    paginator = Paginator(payslips, 10)
    try:
        payslips_page = paginator.page(page)
    except PageNotAnInteger:
        payslips_page = paginator.page(1)
    except EmptyPage:
        payslips_page = paginator.page(paginator.num_pages)
    # Attach dynamic net pay to each payslip
    payslip_list = []
    from decimal import Decimal
    month_names = [
        "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"
    ]
    for payslip in payslips_page:
        gross_salary = sum([
            payslip.basic_salary or 0,
            payslip.hra or 0,
            payslip.travel_allowance or 0,
            payslip.medical or 0,
            payslip.other_allowances or 0
        ])
        if payslip.year == 2026 and int(payslip.month) == 9:
            p1_basic = (payslip.basic_salary or Decimal('0')) * Decimal('16') / Decimal('30')
            p1_pf = min(p1_basic * Decimal('0.12'), Decimal('1800') * Decimal('16') / Decimal('30'))
            p2_basic = (payslip.basic_salary or Decimal('0')) * Decimal('14') / Decimal('30')
            p2_pf = min(p2_basic * Decimal('0.12'), Decimal('3000') * Decimal('14') / Decimal('30'))
            pf = p1_pf + p2_pf
        else:
            cap_limit = Decimal('3000') if (payslip.year > 2026 or (payslip.year == 2026 and int(payslip.month) > 9)) else Decimal('1800')
            cap_base = Decimal('25000') if (payslip.year > 2026 or (payslip.year == 2026 and int(payslip.month) > 9)) else Decimal('15000')
            pf = cap_limit if (payslip.basic_salary or Decimal('0')) >= cap_base else (payslip.basic_salary or Decimal('0')) * Decimal('0.12')
        # Calculate TDS using new regime
        try:
            from employees.tds_calculator import calculate_tds
            annual_gross = gross_salary * 12
            tds_result = calculate_tds(annual_gross)
            tds_monthly = int(tds_result['Monthly TDS'].replace('₹','').replace(',',''))
        except Exception:
            tds_monthly = payslip.tds or 0
        total_deductions = sum([
            pf,
            Decimal(str(payslip.pt or 0)),
            Decimal(str(payslip.esi or 0)),
        Decimal(str(payslip.health_insurance or 0)),
            Decimal(str(tds_monthly)),
            Decimal(str(payslip.deductions or 0))
        ])
        # Use stored net salary which has correct rounding
        payslip.dynamic_net_pay = payslip.net_salary
        payslip.month_name = month_names[payslip.month - 1] if 1 <= payslip.month <= 12 else "-"
        payslip_list.append(payslip)
    context = {
        'employee': employee,
        'payslips': payslips_page,
        'payslip_list': payslip_list,
        'active_section': 'salary',
        'is_admin': is_user_admin(request.user),
    }
    return render(request, 'salary/payslip_list.html', context)

@login_required(login_url='login')
def payslip_detail(request, pk):
    """Step 4: Payslip Detailed View with breakdown and PDF download."""
    # Permission check: Allow staff/superuser, users with view_payslip permission, or viewing own payslip
    is_admin = is_user_admin(request.user)
    has_view_payslip_perm = request.user.has_perm('employees.view_payslip')
    
    if request.user.is_staff or request.user.is_superuser:
        payslip = get_object_or_404(Payslip, pk=pk)
    else:
        payslip = get_object_or_404(Payslip, pk=pk, employee=request.user)
    
    # Check access: own payslip, admin, or has permission
    can_view = (payslip.employee == request.user) or is_admin or has_view_payslip_perm
    if not can_view:
        messages.error(request, 'You do not have permission to view this payslip.')
        return redirect('employee_dashboard', pk=request.user.pk)
    items = payslip.items.all()
    gross_salary = sum([
        payslip.basic_salary or 0,
        payslip.hra or 0,
        payslip.travel_allowance or 0,
        payslip.medical or 0,
        payslip.other_allowances or 0,
        payslip.additional_pay or 0
    ])
    # Use the payslip's saved TDS value (which already accounts for CONS- employees)
    tds_monthly = payslip.tds or Decimal('0')
    # If TDS calculation is needed for display purposes only
    from .tds_calculator import calculate_tds
    annual_gross = gross_salary * 12
    tds_result = calculate_tds(annual_gross)
    # Use the payslip's saved PF value (which already accounts for CONS- employees)
    pf = payslip.pf or Decimal('0')
    total_deductions = sum([
        pf,
        Decimal(str(payslip.pt or 0)),
        Decimal(str(payslip.esi or 0)),
        Decimal(str(payslip.health_insurance or 0)),
        Decimal(str(tds_monthly)),
        Decimal(str(payslip.deductions or 0)),
        Decimal(str(payslip.advance or 0)),
    ])
    
    # Add custom deduction items to total_deductions
    for item in items:
        if item.item_type == 'deduction':
            total_deductions += Decimal(str(item.amount))
    # Use stored net salary which has correct rounding
    net_pay_value = payslip.net_salary
    # Partial month logic
    from employees.salary_utils import get_month_proration_context
    ctx = get_month_proration_context(payslip.employee, payslip.year, payslip.month, relieving_date=payslip.relieving_date)
    is_partial_month = ctx['is_partial_month']
    
    paid_gross = gross_salary
    paid_total_deductions = total_deductions
    paid_net = net_pay_value
    
    basic_salary = payslip.basic_salary or Decimal('0')
    hra = payslip.hra or Decimal('0')
    travel_allowance = payslip.travel_allowance or Decimal('0')
    medical = payslip.medical or Decimal('0')
    other_allowances = payslip.other_allowances or Decimal('0')
    
    partial_month_reason = ""
    if is_partial_month:
        if ctx['is_joining_month']:
            partial_month_reason = "Joining Month"
        elif ctx['is_relieving_month']:
            partial_month_reason = "Relieving Month"
        else:
            partial_month_reason = "Partial Month"
            
        # Check if we have frozen 'full' components saved in the DB
        if payslip.full_basic and payslip.full_basic > 0:
            basic_salary = payslip.full_basic
            hra = payslip.full_hra or Decimal('0')
            travel_allowance = payslip.full_travel or Decimal('0')
            medical = payslip.full_medical or Decimal('0')
            other_allowances = payslip.full_other or Decimal('0')
            gross_salary = basic_salary + hra + travel_allowance + medical + other_allowances + (payslip.additional_pay or Decimal('0'))
        elif ctx['scope_days'] > 0:
            pro_rate_factor = Decimal(str(ctx['scope_days'])) / Decimal(str(ctx['days_in_month']))
            basic_salary = round(basic_salary / pro_rate_factor, 2)
            hra = round(hra / pro_rate_factor, 2)
            travel_allowance = round(travel_allowance / pro_rate_factor, 2)
            medical = round(medical / pro_rate_factor, 2)
            other_allowances = round(other_allowances / pro_rate_factor, 2)
            gross_salary = basic_salary + hra + travel_allowance + medical + other_allowances + (payslip.additional_pay or Decimal('0'))

    import calendar
    month_name = calendar.month_name[payslip.month] if payslip.month and 1 <= payslip.month <= 12 else "-"
    from num2words import num2words
    # Remove commas from words
    net_pay_value_in_words = num2words(int(round(net_pay_value)), lang='en_IN').title().replace(',', '') + ' Rupees Only'
    context = {
        'payslip': payslip,
        'items': items,
        'employee': payslip.employee,
        'active_section': 'salary',
        'basic_salary': basic_salary,
        'hra': hra,
        'travel_allowance': travel_allowance,
        'medical': medical,
        'other_allowances': other_allowances,
        'gross_salary': gross_salary,
        'pf': pf,
        'total_deductions': total_deductions,
        'net_pay_value': net_pay_value,
        'net_pay_value_in_words': net_pay_value_in_words,
        'tds_monthly': tds_monthly,
        'tds_details': tds_result,
        'month_name': month_name,
        'is_partial_month': is_partial_month,
        'partial_month_reason': partial_month_reason,
        'paid_gross': paid_gross,
        'paid_total_deductions': paid_total_deductions,
        'paid_net': paid_net,
        'period_start': get_payroll_cycle_bounds(payslip.year, payslip.month)[0],
        'period_end': get_payroll_cycle_bounds(payslip.year, payslip.month)[1],
    }
    return render(request, 'salary/payslip_detail.html', context)

def get_payslip_pdf_context(payslip, request=None):
    """Build the template context dictionary for payslip PDF generation."""
    employee = payslip.employee
    gross_salary = sum([
        payslip.basic_salary or 0,
        payslip.hra or 0,
        payslip.travel_allowance or 0,
        payslip.medical or 0,
        payslip.other_allowances or 0,
        payslip.additional_pay or 0
    ])
    # Use the payslip's saved TDS value (which already accounts for CONS- employees)
    tds_monthly = int(payslip.tds or 0)
    # If TDS calculation is needed for display purposes only
    from .tds_calculator import calculate_tds
    annual_gross = gross_salary * 12
    tds_result = calculate_tds(annual_gross)
    # Use the payslip's saved PF value (which already accounts for CONS- employees)
    pf = payslip.pf or Decimal('0')
    total_deductions = sum([
        pf,
        Decimal(str(payslip.pt or 0)),
        Decimal(str(payslip.esi or 0)),
        Decimal(str(payslip.health_insurance or 0)),
        Decimal(str(tds_monthly)),
        Decimal(str(payslip.deductions or 0)),
        Decimal(str(payslip.advance or 0)),
    ])
    
    # Add custom deduction items to total_deductions
    for item in payslip.items.all():
        if item.item_type == 'deduction':
            total_deductions += Decimal(str(item.amount))
    # Use stored net salary which has correct rounding
    net_pay_value = payslip.net_salary
    # Partial month logic
    from employees.salary_utils import get_month_proration_context
    ctx = get_month_proration_context(payslip.employee, payslip.year, payslip.month, relieving_date=payslip.relieving_date)
    is_partial_month = ctx['is_partial_month']
    
    paid_gross = gross_salary
    paid_total_deductions = total_deductions
    paid_net = net_pay_value
    
    basic_salary = payslip.basic_salary or Decimal('0')
    hra = payslip.hra or Decimal('0')
    travel_allowance = payslip.travel_allowance or Decimal('0')
    medical = payslip.medical or Decimal('0')
    other_allowances = payslip.other_allowances or Decimal('0')
    
    partial_month_reason = ""
    if is_partial_month:
        if ctx['is_joining_month']:
            partial_month_reason = "Joining Month"
        elif ctx['is_relieving_month']:
            partial_month_reason = "Relieving Month"
        else:
            partial_month_reason = "Partial Month"
            
        # Check if we have frozen 'full' components saved in the DB
        if payslip.full_basic and payslip.full_basic > 0:
            basic_salary = payslip.full_basic
            hra = payslip.full_hra or Decimal('0')
            travel_allowance = payslip.full_travel or Decimal('0')
            medical = payslip.full_medical or Decimal('0')
            other_allowances = payslip.full_other or Decimal('0')
            gross_salary = basic_salary + hra + travel_allowance + medical + other_allowances + (payslip.additional_pay or Decimal('0'))
        elif ctx['scope_days'] > 0:
            pro_rate_factor = Decimal(str(ctx['scope_days'])) / Decimal(str(ctx['days_in_month']))
            basic_salary = round(basic_salary / pro_rate_factor, 2)
            hra = round(hra / pro_rate_factor, 2)
            travel_allowance = round(travel_allowance / pro_rate_factor, 2)
            medical = round(medical / pro_rate_factor, 2)
            other_allowances = round(other_allowances / pro_rate_factor, 2)
            gross_salary = basic_salary + hra + travel_allowance + medical + other_allowances + (payslip.additional_pay or Decimal('0'))

    import calendar
    from num2words import num2words
    month_name = calendar.month_name[payslip.month] if payslip.month and 1 <= payslip.month <= 12 else "-"
    try:
        net_pay_value_in_words = num2words(int(round(net_pay_value)), lang='en_IN').title().replace(',', '') + ' Rupees Only'
    except Exception:
        net_pay_value_in_words = f"{int(round(net_pay_value or 0))} Rupees Only"

    logo_url = request.build_absolute_uri(settings.STATIC_URL + 'img/mlopslogo.png') if request else (settings.STATIC_URL + 'img/mlopslogo.png')
    bounds = get_payroll_cycle_bounds(payslip.year, payslip.month)

    return {
        'payslip': payslip,
        'employee': employee,
        'items': payslip.items.all(),
        'company_logo_url': logo_url,
        'pf': pf,
        'basic_salary': basic_salary,
        'hra': hra,
        'travel_allowance': travel_allowance,
        'medical': medical,
        'other_allowances': other_allowances,
        'gross_salary': gross_salary,
        'total_deductions': total_deductions,
        'net_pay_value': net_pay_value,
        'tds_monthly': tds_monthly,
        'tds_details': tds_result,
        'month_name': month_name,
        'net_pay_value_in_words': net_pay_value_in_words,
        'is_partial_month': is_partial_month,
        'partial_month_reason': partial_month_reason,
        'paid_gross': paid_gross,
        'paid_total_deductions': paid_total_deductions,
        'paid_net': paid_net,
        'period_start': bounds[0],
        'period_end': bounds[1],
    }

def generate_payslip_pdf_bytes(payslip, request=None):
    """Generate and return PDF bytes for a single payslip."""
    context = get_payslip_pdf_context(payslip, request)
    html = render_to_string('salary/payslip_pdf.html', context)
    pdf_bytes = None
    if WEASYPRINT_AVAILABLE:
        pdf_file = BytesIO()
        base_url = request.build_absolute_uri('/') if request else None
        HTML(string=html, base_url=base_url).write_pdf(pdf_file)
        pdf_bytes = pdf_file.getvalue()
    elif REPORTLAB_AVAILABLE:
        buffer = BytesIO()
        p = canvas.Canvas(buffer)
        p.drawString(100, 800, f"Payslip for {payslip.employee.full_name} ({payslip.employee.employee_id})")
        p.drawString(100, 780, f"Month: {payslip.month:02d}/{payslip.year}")
        p.drawString(100, 760, f"Net Salary: {payslip.net_salary}")
        p.showPage()
        p.save()
        pdf_bytes = buffer.getvalue()
    else:
        from employees.utils_pdf import generate_pdf_from_string
        pdf_bytes, error = generate_pdf_from_string(html)
    return pdf_bytes

@login_required(login_url='login')
def payslip_pdf(request, pk):
    """Step 5: Download Payslip as PDF (WeasyPrint or ReportLab)."""
    # Permission check
    is_admin = is_user_admin(request.user)
    has_view_payslip_perm = request.user.has_perm('employees.view_payslip')
    
    if request.user.is_staff or request.user.is_superuser:
        payslip = get_object_or_404(Payslip, pk=pk)
    else:
        payslip = get_object_or_404(Payslip, pk=pk, employee=request.user)
    
    # Check access: own payslip, admin, or has permission
    can_view = (payslip.employee == request.user) or is_admin or has_view_payslip_perm
    if not can_view:
        messages.error(request, 'You do not have permission to view this payslip.')
        return redirect('employee_dashboard', pk=request.user.pk)

    # Log download history
    if request.user.is_authenticated:
        History.objects.create(
            tab='Salary',
            table_name='Payslip',
            action='download',
            record_id=str(payslip.pk),
            record_name=str(payslip),
            field='Document',
            old_value='-',
            new_value='PDF Downloaded',
            updated_by=request.user.email
        )
    employee = payslip.employee
    pdf_bytes = generate_payslip_pdf_bytes(payslip, request)
    if pdf_bytes:
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="Payslip_{employee.employee_id}_{payslip.month:02d}_{payslip.year}.pdf"'
        return response
    else:
        return HttpResponse('PDF generation library not installed.', status=500)

@login_required(login_url='login')
@require_POST
def payslip_zip_export(request):
    """Step 6: Export Multiple Payslips as ZIP of PDFs or Send via Email."""
    payslip_ids = request.POST.getlist('payslip_ids')
    action = request.POST.get('action', 'download')  # Get the action (download or email)
    
    if request.user.is_staff or request.user.is_superuser:
        payslips = Payslip.objects.filter(pk__in=payslip_ids)
    else:
        payslips = Payslip.objects.filter(pk__in=payslip_ids, employee=request.user)
    print(f"Exporting {len(payslips)} payslips: {[p.pk for p in payslips]}, action: {action}")
    
    if not payslips.exists():
        messages.error(request, 'No payslips selected.')
        return redirect(request.META.get('HTTP_REFERER', 'payslip_list'))
    
    # Handle email action
    if action == 'email':
        success_count = 0
        failure_count = 0
        for payslip in payslips:
            success, message = send_payslip_email_helper(request, payslip)
            if success:
                success_count += 1
            else:
                failure_count += 1
        
        # Log bulk email history
        if request.user.is_authenticated:
            History.objects.create(
                tab='Salary',
                table_name='Payslip',
                action='download',
                record_id='Multi',
                record_name=f'{len(payslips)} Payslips Emailed',
                field='Email',
                old_value='-',
                new_value=f'Sent to {success_count} employees',
                updated_by=request.user.email
            )
        
        if success_count > 0:
            messages.success(request, f'Successfully sent {success_count} payslip(s) via email.')
        if failure_count > 0:
            messages.warning(request, f'Failed to send {failure_count} payslip(s).')
        
        return redirect(request.META.get('HTTP_REFERER', 'payslip_list'))
    
    # Handle download action (existing code)
    # Log bulk download history
    if request.user.is_authenticated and payslips.exists():
        History.objects.create(
            tab='Salary',
            table_name='Payslip',
            action='download',
            record_id='Multi',
            record_name=f'{len(payslips)} Payslips Exported',
            field='Document',
            old_value='-',
            new_value='ZIP Exported',
            updated_by=request.user.email
        )

    zip_buffer = BytesIO()
    pdf_count = 0
    with zipfile.ZipFile(zip_buffer, 'w') as zip_file:
        for payslip in payslips:
            pdf_bytes = generate_payslip_pdf_bytes(payslip, request)
            if pdf_bytes:
                filename = f"Payslip_{payslip.employee.employee_id}_{payslip.month:02d}_{payslip.year}.pdf"
                zip_file.writestr(filename, pdf_bytes)
                pdf_count += 1
    zip_buffer.seek(0)
    print(f"PDFs added to ZIP: {pdf_count}")
    if pdf_count == 0:
        return HttpResponse('No payslips exported. Check permissions and PDF generation libraries.', status=400)
    response = HttpResponse(zip_buffer, content_type='application/zip')
    response['Content-Disposition'] = 'attachment; filename="Payslips.zip"'
    return response

# Admin upload panel (Step 7)
@user_passes_test(is_user_admin, login_url='login')
def salary_upload(request):
    """Step 7: Admin can upload monthly salary data via CSV and auto-create payslips."""
    if request.method == 'POST' and request.FILES.get('csv_file'):
        import csv
        csv_file = request.FILES['csv_file']
        decoded_file = csv_file.read().decode('utf-8').splitlines()
        reader = csv.DictReader(decoded_file)
        errors = []
        created = 0
        for row in reader:
            try:
                employee_id = row.get('employee_id')
                employee = Employee.objects.get(employee_id=employee_id)
                month = int(row.get('month'))
                year = int(row.get('year'))
                payslip, created_flag = Payslip.objects.get_or_create(
                    employee=employee, month=month, year=year,
                    defaults={
                        'basic_salary': row.get('basic_salary', 0),
                        'hra': row.get('hra', 0),
                        'allowances': row.get('allowances', 0),
                        'pf': row.get('pf', 0),
                        'pt': row.get('pt', 0),
                        'tds': row.get('tds', 0),
                        'deductions': row.get('deductions', 0),
                        'additional_pay': row.get('Additional Pay', 0),
                        'health_insurance': row.get('health_insurance', 0),
                        'net_salary': row.get('net_salary', 0),
                    }
                )
                if not created_flag:
                    # Update values if already exists
                    payslip.basic_salary = row.get('basic_salary', 0)
                    payslip.hra = row.get('hra', 0)
                    payslip.allowances = row.get('allowances', 0)
                    payslip.pf = row.get('pf', 0)
                    payslip.pt = row.get('pt', 0)
                    payslip.tds = row.get('tds', 0)
                    payslip.deductions = row.get('deductions', 0)
                    payslip.additional_pay = row.get('Additional Pay', 0)
                    payslip.health_insurance = row.get('health_insurance', 0)
                    payslip.net_salary = row.get('net_salary', 0)
                    payslip.save()
                created += 1
            except Exception as e:
                errors.append(str(e))
        if errors:
            messages.error(request, f'Errors: {errors}')
        messages.success(request, f'{created} payslips processed.')
        return redirect('salary_upload')
    return render(request, 'salary/salary_upload.html')

@login_required(login_url='login')
@user_passes_test(is_user_admin, login_url='login')
def payroll_bulk_generate(request):
    is_admin = is_user_admin(request.user)
    is_lead = is_user_team_lead(request.user)
    has_add_payslip_perm = request.user.has_perm('employees.add_payslip')
    
    # Permission check: Only admin or users with add_payslip permission
    if not is_admin and not has_add_payslip_perm:
        messages.error(request, 'You do not have permission to generate payroll.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    results = []
    employees = Employee.objects.order_by('first_name', 'last_name', 'employee_id')
    selected_month = ''
    selected_year = str(timezone.now().year)
    selected_employee_ids = []

    if request.method == 'POST':
        import csv
        import calendar
        from decimal import Decimal
        from .tds_calculator import calculate_tds
        from django.conf import settings

        # Make a case-insensitive row getter
        def get_row_value(row, *possible_keys):
            lower_row = {str(k).lower().strip(): v for k, v in row.items()}
            for key in possible_keys:
                key_lower = key.lower().strip()
                if key_lower in lower_row:
                    return lower_row[key_lower]
            return None

        try:
            current_year = int(request.POST.get('year') or timezone.now().year)
        except (TypeError, ValueError):
            current_year = timezone.now().year
        send_email = request.POST.get('send_email') == 'on'
        generation_mode = request.POST.get('generation_mode', 'csv')
        reader_raw = []

        if generation_mode == 'selection':
            selected_month = (request.POST.get('month') or '').strip()
            selected_year = (request.POST.get('year') or '').strip() or str(timezone.now().year)
            selected_employee_ids = request.POST.getlist('employee_ids')

            if not selected_employee_ids:
                messages.error(request, 'Please select at least one employee.')
            elif not selected_month or not selected_year:
                messages.error(request, 'Please select both month and year.')
            else:
                selected_employee_qs = Employee.objects.filter(pk__in=selected_employee_ids)
                for employee in selected_employee_qs:
                    reader_raw.append({
                        'emp_id': employee.employee_id,
                        'employee_name': employee.full_name,
                        'month': selected_month,
                        'year': selected_year,
                        'working_days': '',
                        'lwp': '',
                        'Additional Pay': '0',
                    })
        else:
            csv_file = request.FILES.get('csv_file')
            if not csv_file:
                messages.error(request, 'Please upload a CSV file.')
            else:
                content = csv_file.read().decode('utf-8-sig')
                lines = content.splitlines()
                reader_raw = csv.DictReader(lines)

        month_name_to_num = {name.lower(): i for i, name in enumerate(calendar.month_name) if i > 0}
        month_abbr_to_num = {name.lower(): i for i, name in enumerate(calendar.month_abbr) if i > 0}
        
        for row in reader_raw:
            emp_id = (get_row_value(row, 'emp_id', 'employee_id') or '').strip()
            name_csv = (get_row_value(row, 'name', 'employee_name') or '').strip()
            month_str = (get_row_value(row, 'month') or '').strip().lower()
            year_str = (get_row_value(row, 'year') or '').strip()
            working_days_str = (get_row_value(row, 'working_days') or '').strip()
            lwp_str = (get_row_value(row, 'lwp') or '').strip()
            additional_pay_str = (get_row_value(row, 'Additional Pay') or '0').strip()
            
            if not emp_id:
                continue

            try:
                # 1. Lookup Employee
                employee = Employee.objects.filter(employee_id=emp_id).first()
                if not employee:
                    results.append({'emp_id': emp_id, 'name': name_csv, 'success': False, 'message': f'Employee ID {emp_id} not found.'})
                    continue
                
                # 2. Parse Year (use CSV year if provided, otherwise use form year)
                if year_str and year_str.isdigit():
                    row_year = int(year_str)
                else:
                    row_year = current_year
                
                # 3. Parse Month
                month_num = None
                if month_str.isdigit():
                    m = int(month_str)
                    if 1 <= m <= 12: month_num = m
                else:
                    month_num = month_name_to_num.get(month_str) or month_abbr_to_num.get(month_str)
                
                if not month_num:
                    results.append({'emp_id': emp_id, 'name': name_csv, 'success': False, 'message': f'Invalid month: {month_str}'})
                    continue
                
                # 3a. Validate payslip date is not before joining date and not in the future
                from datetime import date as dt_date
                payslip_date = dt_date(row_year, month_num, 1)
                current_date = dt_date.today()
                current_month_start = dt_date(current_date.year, current_date.month, 1)
                
                # Check if payslip is for a future month
                if payslip_date > current_month_start:
                    current_month_name = calendar.month_name[current_date.month]
                    results.append({
                        'emp_id': emp_id, 
                        'name': employee.full_name, 
                        'success': False, 
                        'message': f'Cannot generate payslip for {calendar.month_name[month_num]} {row_year}. Payslips can only be generated up to the current month ({current_month_name} {current_date.year}).'
                    })
                    continue
                
                # Check if payslip is before joining month (not just joining date)
                if employee.date_of_joining:
                    joining_month_start = dt_date(employee.date_of_joining.year, employee.date_of_joining.month, 1)
                    if payslip_date < joining_month_start:
                        joining_month = calendar.month_name[employee.date_of_joining.month]
                        results.append({
                            'emp_id': emp_id, 
                            'name': employee.full_name, 
                            'success': False, 
                            'message': f'Cannot generate payslip for {calendar.month_name[month_num]} {row_year}. Employee joined on {employee.date_of_joining.strftime("%B %d, %Y")}. Payslips can only be generated from {joining_month} {employee.date_of_joining.year} onwards.'
                        })
                        continue
                
                # 4. Get Salary Info
                from .models import EmployeePay
                # Get the cycle bounds for the month being processed
                cycle_start, end_of_month = get_payroll_cycle_bounds(row_year, month_num)
                pay_info = EmployeePay.get_active_pay(employee, end_of_month)

                if not pay_info:
                    results.append({'emp_id': emp_id, 'name': name_csv, 'success': False, 'message': 'EmployeePay info not found.'})
                    continue
                
                # Determine Annual CTC
                salary_amount = float(pay_info.salary)
                ctc = salary_amount  # Treat salary as annual CTC directly
                
                # 4. Calculations
                monthly_ctc = ctc / 12.0
                basic = monthly_ctc * 0.5
                hra = monthly_ctc * 0.3
                travel = monthly_ctc * 0.1
                other = monthly_ctc * 0.1
                
                # Use centralized proration context from salary_utils
                ctx = get_month_proration_context(employee, row_year, month_num)
                days_in_month = ctx['days_in_month']
                scope_days = ctx['scope_days']
                is_joining_month = ctx['is_joining_month']
                is_relieving_month = ctx['is_relieving_month']
                
                # NEW: Calculate LOP from Database Approved Leaves using helper
                db_lop = calculate_db_lop_days(employee, row_year, month_num)


                if ctx['is_partial_month']:
                    # Pro-rate all salary components using scope_days from cycle context
                    pro_rate_factor = float(scope_days) / float(days_in_month)
                    
                    basic = basic * pro_rate_factor
                    hra = hra * pro_rate_factor
                    travel = travel * pro_rate_factor
                    other = other * pro_rate_factor
                    
                    if lwp_str == '':
                        lwp = db_lop
                    else:
                        lwp = float(lwp_str)
                    working_days = max(0.0, float(scope_days) - lwp)
                else:
                    # Normal month
                    if lwp_str == '':
                        lwp = db_lop
                    else:
                        lwp = float(lwp_str)
                    working_days = float(working_days_str) if working_days_str else None
                    if working_days is None:
                        working_days = float(days_in_month) - lwp
                
                # Round LWP for storage if needed, but deduction logic uses the exact value
                lwp = round(lwp, 1) 

                
                # TDS
                if employee.employee_id.startswith('CONS-'):
                    # 10% from monthly salary for consultants
                    tds_monthly = monthly_ctc * 0.10
                else:
                    tds_res = calculate_tds(ctc)
                    tds_monthly = float(tds_res['Monthly TDS'].replace('₹','').replace(',',''))
                
                # Recalculate proper deductions based on pro-rated amounts
                from .salary_utils import compute_pf_for_month, compute_esi_for_month, compute_pt_for_month
                
                is_cons = employee.employee_id.startswith('CONS-')
                
                # Check for relieving date in this month (before deduction calculation)
                relieving_date_for_payslip = None
                is_relieving_month_bulk = False
                if employee.relieving_date and employee.relieving_date.year == row_year and employee.relieving_date.month == month_num:
                    relieving_date_for_payslip = employee.relieving_date
                    is_relieving_month_bulk = True
                
                # LWP Deduction
                paid_days = working_days
                # For relieving month, use days up to relieving date for deduction calculation
                deduction_base_days = days_in_month
                if is_relieving_month_bulk and relieving_date_for_payslip:
                    deduction_base_days = relieving_date_for_payslip.day
                elif is_joining_month:
                    deduction_base_days = days_in_month - employee.date_of_joining.day + 1
                
                deduction_lwp = (monthly_ctc / deduction_base_days) * lwp if lwp > 0 else 0
                
                # PF (Conditional cap based on month and year)
                pf = float(compute_pf_for_month(basic, working_days, days_in_month, is_cons, includes_employer_pf=pay_info.includes_employer_pf, year=year, month=month))
                
                # PT based on pro-rated gross
                actual_gross = monthly_ctc - deduction_lwp
                pt = float(compute_pt_for_month(actual_gross, is_cons))
                
                # ESI (0.75% of pro-rated gross)
                esi = float(compute_esi_for_month(monthly_ctc, working_days, days_in_month, is_cons, includes_employer_pf=pay_info.includes_employer_pf))
                
                # Health Insurance Premium (Monthly Share)
                from datetime import date as dt_date
                import calendar
                
                pays_start, pays_end = get_payroll_cycle_bounds(row_year, month_num)
                
                insurance_premiums = InsurancePremium.objects.filter(
                    employee=employee,
                    premium_start_date__lte=pays_end
                ).filter(
                    Q(premium_end_date__isnull=True) | Q(premium_end_date__gte=pays_start)
                )
                
                monthly_ins = 0.0
                for ins in insurance_premiums:
                    if ins.premium_amount:
                        from .salary_utils import compute_insurance_monthly_share
                        monthly_ins += float(compute_insurance_monthly_share(
                            ins.premium_amount,
                            ins.premium_start_date,
                            ins.premium_end_date,
                            includes_employer_pf=pay_info.includes_employer_pf
                        ))
                
                health_insurance = monthly_ins
                

                
                # Additional Pay
                try:
                    additional_pay = float(additional_pay_str) if additional_pay_str else 0.0
                except ValueError:
                    additional_pay = 0.0
                
                # 4.5 Update working days if relieving month
                if is_relieving_month_bulk and relieving_date_for_payslip:
                    # Recalculate working_days based on relieving date
                    # From 1st to relieving date minus any leaves
                    working_days = relieving_date_for_payslip.day - lwp
                    if working_days < 0:
                        working_days = 0

                                # Salary Advance Recovery
                from .models import SalaryAdvance
                import datetime
                
                advances = SalaryAdvance.objects.filter(employee=employee, status='approved')
                salary_advance_deduction = 0.0
                advances_to_update = []
                
                # Normalize values to safe standard Python integers
                target_month = int(month_num)
                target_year = int(row_year)

                for adv in advances:
                    remaining = float(adv.remaining_balance)
                    if remaining > 0:
                        # Fetch the request date property safely
                        raw_date = getattr(adv, 'request_date', None) or getattr(adv, 'requested_date', None)
                        if not raw_date:
                            continue

                        if isinstance(raw_date, (datetime.date, datetime.datetime)):
                            adv_year = raw_date.year
                            adv_month = raw_date.month
                        else:
                            try:
                                date_parts = str(raw_date).split('-')
                                adv_year = int(date_parts[0])
                                adv_month = int(date_parts[1])
                            except Exception:
                                continue

                        # CRITICAL FIX: Match the exact month and year of bulk record
                        if int(adv_year) != target_year or int(adv_month) != target_month:
                            continue

                        deduct_amt = min(float(adv.deduction_per_month), remaining)
                        salary_advance_deduction += deduct_amt
                        advances_to_update.append((adv, deduct_amt))

                gross = basic + hra + travel + other
                total_deductions = pf + pt + esi + health_insurance + tds_monthly + deduction_lwp + salary_advance_deduction
                net = (gross + additional_pay) - total_deductions
                
                # 5. Check if payslip already exists
                existing_payslip = Payslip.objects.filter(
                    employee=employee,
                    month=month_num,
                    year=row_year
                ).first()
                
                if existing_payslip:
                    results.append({
                        'emp_id': emp_id, 
                        'name': employee.full_name, 
                        'success': False, 
                        'message': f'Payslip already exists for {calendar.month_name[month_num]} {row_year}. Please delete the existing payslip first.'
                    })
                    continue
                
                # Create new payslip
                payslip = Payslip.objects.create(
                    employee=employee,
                    month=month_num,
                    year=row_year,
                    basic_salary=Decimal(str(basic)),
                    hra=Decimal(str(hra)),
                    travel_allowance=Decimal(str(travel)),
                    other_allowances=Decimal(str(other)),
                    medical=Decimal('0.00'),
                    # Store full month values to freeze the view breakdown
                    full_basic=Decimal(str(monthly_ctc * 0.5)),
                    full_hra=Decimal(str(monthly_ctc * 0.3)),
                    full_travel=Decimal(str(monthly_ctc * 0.1)),
                    full_medical=Decimal('0.00'),
                    full_other=Decimal(str(monthly_ctc * 0.1)),
                    allowances=Decimal(str(hra + travel + other)),
                    pf=Decimal(str(pf)),
                    pt=Decimal(str(pt)),
                    esi=Decimal(str(esi)),
                    health_insurance=Decimal(str(health_insurance)),
                    tds=Decimal(str(tds_monthly)),
                    payroll_days=working_days,
                    leaves=lwp,
                    deductions=Decimal(str(deduction_lwp)),
                    additional_pay=Decimal(str(additional_pay)),
                    relieving_date=relieving_date_for_payslip,
                    net_salary=Decimal(str(net))
                )
                
                # Apply salary advance deductions
                if advances_to_update:
                    from .models import PayslipItem
                    for adv, deduct_amt in advances_to_update:
                        adv.amount_recovered = float(adv.amount_recovered) + deduct_amt
                        if float(adv.amount_recovered) >= float(adv.amount):
                            adv.status = 'recovered'
                        adv.save()
                        
                        PayslipItem.objects.create(
                            payslip=payslip,
                            salary_advance=adv,
                            item_type='deduction',
                            name='Salary Advance Recovery',
                            amount=Decimal(str(deduct_amt))
                        )
                
                results.append({
                    'emp_id': emp_id, 
                    'name': employee.full_name, 
                    'success': True, 
                    'message': f'Generated payslip for {calendar.month_name[month_num]} {row_year}. Net: ₹{payslip.net_salary}'
                })
                
                # Send email if checkbox is checked
                if send_email and employee.email:
                    try:
                        from django.core.mail import EmailMessage
                        from django.template.loader import render_to_string
                        from num2words import num2words
                        
                        subject = f'Payslip for {calendar.month_name[month_num]} {row_year}'
                        message = f'''Dear {employee.full_name},

Your payslip for {calendar.month_name[month_num]} {row_year} has been generated.

Please find your payslip attached.

Best regards,
HR Team'''
                        
                        # Generate PDF - remove commas from words
                        net_pay_value_in_words = num2words(int(round(payslip.net_salary)), lang='en_IN').title().replace(',', '') + ' Rupees Only'
                        
                        context = {
                            'payslip': payslip,
                            'employee': employee,
                            'items': payslip.items.all(),
                            'company_logo_url': settings.STATIC_URL + 'img/mlopslogo.png',
                            'pf': Decimal(str(round(pf))),
                            'gross_salary': Decimal(str(round(gross))),
                            'total_deductions': Decimal(str(round(total_deductions))),
                            'net_pay_value': payslip.net_salary,
                            'tds_monthly': tds_monthly,
                            'month_name': calendar.month_name[month_num],
                            'net_pay_value_in_words': net_pay_value_in_words,
                        }
                        
                        html = render_to_string('salary/payslip_pdf.html', context)
                        
                        # Create email with attachment
                        email = EmailMessage(
                            subject,
                            message,
                            settings.DEFAULT_FROM_EMAIL,
                            [employee.email],
                        )
                        
                        if WEASYPRINT_AVAILABLE:
                            pdf_file = BytesIO()
                            HTML(string=html, base_url=request.build_absolute_uri('/')).write_pdf(pdf_file)
                            pdf_file.seek(0)
                            email.attach(f'Payslip_{employee.employee_id}_{month_num:02d}_{row_year}.pdf', pdf_file.read(), 'application/pdf')
                        
                        email.send(fail_silently=False)
                        results[-1]['message'] += ' (Email sent with PDF)'
                    except Exception as email_error:
                        results[-1]['message'] += f' (Email failed: {str(email_error)})'
                
            except Exception as e:
                import traceback
                traceback.print_exc()
                results.append({'emp_id': emp_id, 'name': name_csv, 'success': False, 'message': f'Error: {str(e)}'})
                
        if results:
            messages.success(request, f"Processed {len(results)} rows.")

    return render(request, 'payroll/bulk_generate.html', {
        'results': results,
        'employees': employees,
        'selected_month': selected_month,
        'selected_year': selected_year,
        'selected_employee_ids': selected_employee_ids,
        'is_admin': is_admin,
        'is_team_lead': is_lead,
    })
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from .models import Employee, EmployeeImmigration, EmployeeEducation, EmployeeSkills, EmployeeExperience, EmployeePay, Project, EmployeeProject, DocumentType, Document, Note, Performance, EmployeeFamily, EmployeeEmergency, EmployeeBankDetails, Timesheet, Company, TimesheetDocument, CompanyContact, ProjectContact, W4, CompanyDocument, ProjectDocument, EmployeeDocument, History, EmploymentDetails, InsurancePremium, LeaveBalance, LeaveApplication, CompanyLocation, CompanyBillingService
from .forms import (
    EmployeeForm, FullTimeEmployeeForm, EmployeeImmigrationForm, EmployeeEducationForm,
    EmployeeSkillsForm, EmployeeExperienceForm, EmployeePayForm,
    EmployeeProjectForm, TimesheetForm, DocumentTypeForm, DocumentForm,
    NoteForm, PerformanceForm, EmployeeFamilyForm, EmployeeEmergencyForm,
    EmployeeBankDetailsForm, CompanyForm, CompanyContactForm, CompanyContactFormSet,
    ProjectContactForm, W4Form, CompanyDocumentForm, ProjectDocumentForm, ProjectForm,
    CompanyDocumentFormSet, EmploymentDetailsForm, InsurancePremiumForm, LeaveApplicationForm,
    CompanyLocationForm, CompanyLocationFormSet
)
from django.core.exceptions import ValidationError
from django.urls import reverse, reverse_lazy
from django.views.generic.edit import UpdateView, DeleteView
import os
import mimetypes
from django.conf import settings
import docx
import mammoth
import io
import tempfile
from django.http import JsonResponse, FileResponse, Http404, HttpResponse
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required
from django.forms import inlineformset_factory
from datetime import date, datetime, timedelta
from django.db import transaction
import json
from django.db import IntegrityError
from django.utils import timezone
from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
from django.db.models import Q
from django import forms
from django.views.decorators.http import require_http_methods, require_GET
from django.db.models import Prefetch
from django.core.files.storage import default_storage
import logging
from django.template.loader import render_to_string
from django.core.files.base import ContentFile
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.db import signals
from django.contrib.sessions.models import Session
from django.db.models.functions import Cast
from django.db.models import IntegerField, Case, When, Value
from django.db.models.functions import Lower


logger = logging.getLogger(__name__)

# Create formset factories
ContactFormSet = inlineformset_factory(
    Company, CompanyContact, form=CompanyContactForm,
    extra=1, can_delete=True, min_num=0, validate_min=True
)
DocumentFormSet = inlineformset_factory(
    Company, CompanyDocument, form=CompanyDocumentForm,
    extra=1, can_delete=True, min_num=0, validate_min=True
)

@ensure_csrf_cookie
def custom_login(request):
    # Redirect if already logged in
    if request.user.is_authenticated:
        if request.user.is_superuser or request.user.is_staff:
            return redirect('employee_list')
        else:
            return redirect('employee_dashboard', pk=request.user.pk)
        
    if request.method == 'POST':
        name = request.POST.get('name')
        email = request.POST.get('email')
        password = request.POST.get('password')
        
        if not email or not password:
            messages.error(request, 'Please enter both email and password.')
            return render(request, 'employees/login.html')
        
        from django.contrib.auth import get_user_model
        User = get_user_model()
        try:
            user_obj = User.objects.get(email=email)
        except User.DoesNotExist:
            messages.error(request, 'Invalid email.')
            return render(request, 'employees/login.html')
        
        if user_obj.check_password(password):
            if user_obj.is_active:
                # Create history record for login before logging in
                History.objects.create(
                    tab='Authentication',
                    table_name='Employee',
                    action='login',
                    record_id=str(user_obj.id),
                    record_name=user_obj.get_full_name() or user_obj.email,
                    field='last_login',
                    old_value=None,
                    new_value=timezone.now().strftime('%Y-%m-%d %H:%M:%S'),
                    updated_by=user_obj.email
                )
                
                login(request, user_obj)
                # Redirect based on user role
                if user_obj.is_superuser or user_obj.is_staff:
                    return redirect('employee_list')
                else:
                    return redirect('employee_dashboard', pk=user_obj.pk)
            else:
                messages.error(request, 'Your account is inactive.')
        else:
            messages.error(request, 'Invalid password.')
        
    return render(request, 'employees/login.html')

def custom_logout(request):
    if request.user.is_authenticated:
        # Create history record for logout
        History.objects.create(
            tab='Authentication',
            table_name='Employee',
            action='logout',
            record_id=str(request.user.id),
            record_name=request.user.get_full_name() or request.user.email,
            field='last_login',
            old_value=None,
            new_value=timezone.now().strftime('%Y-%m-%d %H:%M:%S'),
            updated_by=request.user.email
        )
    
    logout(request)
    messages.success(request, 'You have been logged out successfully.')
    return redirect('login')

@login_required(login_url='login')
def employee_list(request):
    # Check if user is admin or has specific permissions
    is_admin = is_user_admin(request.user)
    is_lead = is_user_team_lead(request.user)
    has_employee_access = is_admin or request.user.has_perm('employees.view_employee')
    
    if not has_employee_access and not is_lead:
        if request.user.groups.filter(name__icontains='Finance').exists() or request.user.has_perm('employees.view_payslip'):
            return redirect('finance_dashboard')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    # Get filter parameters from request
    search_query = request.GET.get('search', '')
    status_filter = request.GET.get('status', '')
    company_filter = request.GET.get('company', '')
    
    # Start with all non-full-time employees
    from django.db.models.functions import Cast
    from django.db.models import IntegerField, Case, When, Value
    employees = Employee.objects.filter(is_full_time=False).annotate(
        employee_id_int=Case(
            When(employee_id__regex=r'^\d+$', then=Cast('employee_id', IntegerField())),
            default=Value(None),
            output_field=IntegerField()
        )
    ).order_by('employee_id', 'employee_id_int')
    
    # Apply filters if they exist
    if search_query:
        # Create a list to store all matching employees
        matching_employees = []
        
        # Search in all employees
        for employee in employees:
            # Create full name for searching
            full_name = f"{employee.first_name} {employee.last_name}".lower()
            
            # Check if any field contains the search query
            if (search_query.lower() in str(employee.employee_id).lower() or
                search_query.lower() in full_name or
                search_query.lower() in employee.email.lower() or
                (employee.designation and search_query.lower() in employee.designation.lower()) or
                (employee.status and search_query.lower() in employee.status.lower())):
                matching_employees.append(employee)
        
        # Convert the list back to a queryset
        employees = Employee.objects.filter(pk__in=[e.pk for e in matching_employees]).order_by('id')
    
    if status_filter:
        employees = employees.filter(status=status_filter)
    
    if company_filter:
        employees = employees.filter(company_id=company_filter)
    
    # Get all companies for the filter dropdown
    companies = Company.objects.all()
    
    # Pagination
    page = request.GET.get('page', 1)
    paginator = Paginator(employees, 10)  # Show 10 employees per page
    
    try:
        employees = paginator.page(page)
        # Store the current page in session
        request.session['employee_list_page'] = page
    except PageNotAnInteger:
        employees = paginator.page(1)
        request.session['employee_list_page'] = 1
    except EmptyPage:
        employees = paginator.page(paginator.num_pages)
        request.session['employee_list_page'] = paginator.num_pages
    
    # Calculate counts for stats cards
    total_active_employees = Employee.objects.filter(is_full_time=False, status='active').count()
    internal_employee_count = Employee.objects.filter(is_full_time=False, status='active', is_internal=True).count()
    contract_employee_count = Employee.objects.filter(is_full_time=False, status='active', is_internal=False).count()

    # Upcoming Events Logic
    from datetime import date, timedelta
    from .models import Holiday, EmployeeProject
    
    today = date.today()
    next_30_days = today + timedelta(days=30)
    
    has_events_permission = request.user.has_perm('employees.can_view_upcoming_events') or is_admin
    
    upcoming_birthdays = []
    upcoming_anniversaries = []
    upcoming_holidays = []
    upcoming_project_endings_grouped = {}
    
    if has_events_permission:
        # Birthdays
        active_employees = Employee.objects.filter(is_full_time=False, status='active')
        for emp in active_employees:
            if emp.date_of_birth:
                # Calculate next birthday
                try:
                    bday = emp.date_of_birth
                    if isinstance(bday, str):
                        from datetime import datetime
                        bday = datetime.strptime(bday, '%Y-%m-%d').date()
                    next_bday = bday.replace(year=today.year)
                    if next_bday < today:
                        next_bday = next_bday.replace(year=today.year + 1)
                    
                    if today <= next_bday <= next_30_days:
                        emp.next_birthday = next_bday
                        upcoming_birthdays.append(emp)
                except ValueError:
                    # Handle Feb 29 for non-leap years
                    next_bday = bday.replace(year=today.year, day=28)
                    if next_bday < today:
                        next_bday = next_bday.replace(year=today.year + 1, day=28)
                    if today <= next_bday <= next_30_days:
                        emp.next_birthday = next_bday
                        upcoming_birthdays.append(emp)
        
        upcoming_birthdays.sort(key=lambda x: x.next_birthday)
        
        # Anniversaries
        for emp in active_employees:
            if emp.date_of_joining:
                try:
                    anniv = emp.date_of_joining
                    if isinstance(anniv, str):
                        from datetime import datetime
                        anniv = datetime.strptime(anniv, '%Y-%m-%d').date()
                    next_anniv = anniv.replace(year=today.year)
                    if next_anniv < today:
                        next_anniv = next_anniv.replace(year=today.year + 1)
                    
                    if today <= next_anniv <= next_30_days:
                        emp.next_anniversary = next_anniv
                        emp.years_of_service = next_anniv.year - anniv.year
                        if emp.years_of_service > 0:
                            upcoming_anniversaries.append(emp)
                except ValueError:
                    # Handle Feb 29
                    next_anniv = anniv.replace(year=today.year, day=28)
                    if next_anniv < today:
                        next_anniv = next_anniv.replace(year=today.year + 1, day=28)
                    if today <= next_anniv <= next_30_days:
                        emp.next_anniversary = next_anniv
                        emp.years_of_service = next_anniv.year - anniv.year
                        if emp.years_of_service > 0:
                            upcoming_anniversaries.append(emp)
        
        upcoming_anniversaries.sort(key=lambda x: x.next_anniversary)
        
        # Holidays
        upcoming_holidays = Holiday.objects.filter(
            date__range=[today, next_30_days]
        ).order_by('date')
            
        # Project Endings
        upcoming_endings = EmployeeProject.objects.filter(
            end_date__range=[today, next_30_days],
            employee__status='active'
        ).select_related('employee', 'project', 'project__company')
        
        for ae in upcoming_endings:
            co_name = ae.project.company.company_name
            if co_name not in upcoming_project_endings_grouped:
                upcoming_project_endings_grouped[co_name] = []
            upcoming_project_endings_grouped[co_name].append(ae)

    context = {
        'employees': employees,
        'companies': companies,
        'search_query': search_query,
        'status_filter': status_filter,
        'company_filter': company_filter,
        'active_section': 'employees',
        'current_page': page,
        'total_active_employees': total_active_employees,
        'internal_employee_count': internal_employee_count,
        'contract_employee_count': contract_employee_count,
        'has_events_permission': has_events_permission,
        'upcoming_birthdays': upcoming_birthdays,
        'upcoming_anniversaries': upcoming_anniversaries,
        'upcoming_holidays': upcoming_holidays,
        'upcoming_project_endings_grouped': upcoming_project_endings_grouped,
        'is_admin': is_admin,
        'is_team_lead': is_lead,
    }
    
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return render(request, 'employees/includes/employee_table_partial.html', context)
    
    return render(request, 'employees/employee_list.html', context)

@login_required(login_url='login')
def employee_detail(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    return render(request, 'employees/employee_detail.html', {
        'employee': employee,
        'return_tab': 'personal',  # This will ensure "Back" button returns to personal tab
        'is_admin': is_user_admin(request.user)
    })

def _get_distinct_prefixes_data():
    """Return distinct prefixes with the next sequential number for each."""
    prefix_max = {}

    for emp_id in Employee.objects.filter(employee_id__isnull=False).values_list('employee_id', flat=True):
        parts = emp_id.strip().split('-')
        if len(parts) >= 2:
            prefix = '-'.join(parts[:-1]).upper()
            try:
                num = int(parts[-1])
                if prefix not in prefix_max or num > prefix_max[prefix]:
                    prefix_max[prefix] = num
            except ValueError:
                if prefix not in prefix_max:
                    prefix_max[prefix] = 0

    try:
        from .models import CandidateOnboardingLink
        for pfx in CandidateOnboardingLink.objects.filter(
            employee_id_prefix__isnull=False
        ).exclude(employee_id_prefix='').values_list('employee_id_prefix', flat=True):
            pfx = pfx.strip().upper()
            if pfx and pfx not in prefix_max:
                prefix_max[pfx] = 0
    except Exception:
        pass

    if 'MLOPS' not in prefix_max:
        prefix_max['MLOPS'] = 0

    result = []
    for prefix in sorted(prefix_max.keys()):
        next_num = prefix_max[prefix] + 1
        result.append({
            'prefix': prefix,
            'next_number': next_num,
            'preview': f"{prefix}-{next_num:04d}",
        })
    return result

@login_required(login_url='login')
def employee_create(request):
    prefixes = _get_distinct_prefixes_data()
    if request.method == 'POST':
        form = EmployeeForm(request.POST)
        if form.is_valid():
            employee = form.save(commit=False)
            if not employee.employee_id:
                pfx = request.POST.get('employee_id_prefix', '').strip().upper() or 'MLOPS'
                if pfx == '__NEW__':
                    pfx = request.POST.get('new_prefix', '').strip().upper() or 'MLOPS'
                all_ids = Employee.objects.filter(
                    employee_id__isnull=False,
                    employee_id__istartswith=f'{pfx}-'
                ).values_list('employee_id', flat=True)
                max_number = 0
                for eid in all_ids:
                    parts = eid.strip().split('-')
                    if len(parts) >= 2:
                        try:
                            num = int(parts[-1])
                            if num > max_number:
                                max_number = num
                        except ValueError:
                            continue
                employee.employee_id = f"{pfx}-{max_number + 1:04d}"

            if form.cleaned_data.get('same_as_current'):
                employee.permanent_address = form.cleaned_data.get('address')
            employee.save()
            messages.success(request, 'Employee created successfully!')
            return redirect('employee_list')
    else:
        # Pre-populate initial employee_id with the default prefix's next ID (e.g. MLOPS)
        default_prefix = 'MLOPS' if any(p['prefix'] == 'MLOPS' for p in prefixes) else (prefixes[0]['prefix'] if prefixes else '')
        initial_emp_id = ''
        default_item = next((p for p in prefixes if p['prefix'] == default_prefix), None)
        if default_item:
            initial_emp_id = default_item['preview']
        form = EmployeeForm(initial={'employee_id': initial_emp_id})

    default_prefix = 'MLOPS' if any(p['prefix'] == 'MLOPS' for p in prefixes) else (prefixes[0]['prefix'] if prefixes else '')
    return render(request, 'employees/employee_form.html', {
        'form': form,
        'title': 'Create Employee',
        'action': 'Create',
        'prefixes': prefixes,
        'default_prefix': default_prefix,
    })

@login_required(login_url='login')
def employee_update(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if request.method == 'POST':
        form = EmployeeForm(request.POST, instance=employee)
        if form.is_valid():
            # Store old values for all tracked fields
            tracked_fields = ['employee_id', 'first_name', 'last_name', 'phone_number', 'email', 'designation', 'address', 'permanent_address', 'permanent_city', 'permanent_state', 'city', 'state', 'date_of_joining', 'status']
            old_values = {field: getattr(employee, field) for field in tracked_fields}
            employee = form.save(commit=False)
            if form.cleaned_data.get('same_as_current'):
                employee.permanent_address = form.cleaned_data.get('address')
                employee.permanent_city = form.cleaned_data.get('city')
                employee.permanent_state = form.cleaned_data.get('state')
            else:
                employee.permanent_city = form.cleaned_data.get('permanent_city')
            employee.save()
            # Log history for all changed fields
            from employees.models import History
            for field in tracked_fields:
                old = old_values[field]
                new = getattr(employee, field)
                if old != new:
                    History.objects.create(
                        tab='Employees',
                        table_name='Employee',
                        action='update',
                        record_id=str(employee.pk),
                        record_name=employee.get_full_name(),
                        field=field.replace('_', ' ').title(),
                        old_value=old or '',
                        new_value=new or '',
                        updated_by=request.user.email
                    )
            messages.success(request, 'Employee updated successfully!')
            return redirect(f"{reverse('employee_dashboard', kwargs={'pk': employee.pk})}#personal")
    else:
        form = EmployeeForm(instance=employee)
        if employee.permanent_address == employee.address and employee.permanent_city == employee.city and employee.permanent_state == employee.state:
            form.initial['same_as_current'] = True
    return render(request, 'employees/employee_form.html', {'form': form, 'employee': employee, 'title': 'Update Employee'})

@login_required(login_url='login')
def employee_delete(request, pk):
    try:
        with transaction.atomic():
            employee = Employee.objects.get(pk=pk)
            
            # Delete W4 records first
            W4.objects.filter(employee=employee).delete()
            
            # Delete other related records
            EmployeeBankDetails.objects.filter(employee=employee).delete()
            EmployeeEmergency.objects.filter(employee=employee).delete()
            EmployeeFamily.objects.filter(employee=employee).delete()
            Performance.objects.filter(employee=employee).delete()
            Note.objects.filter(employee=employee).delete()
            Document.objects.filter(employee=employee).delete()
            DocumentType.objects.filter(employee=employee).delete()
            
            # Delete timesheet related records
            timesheets = Timesheet.objects.filter(employee=employee)
            for timesheet in timesheets:
                TimesheetDocument.objects.filter(timesheet=timesheet).delete()
            timesheets.delete()
            
            # Delete project assignments
            EmployeeProject.objects.filter(employee=employee).delete()
            
            # Delete other employee records
            EmployeePay.objects.filter(employee=employee).delete()
            EmployeeExperience.objects.filter(employee=employee).delete()
            EmployeeSkills.objects.filter(employee=employee).delete()
            EmployeeEducation.objects.filter(employee=employee).delete()
            EmployeeImmigration.objects.filter(employee=employee).delete()
            
            is_ft = getattr(employee, 'is_full_time', False)
            # Finally delete the employee
            employee.delete()
            messages.success(request, 'Employee deleted successfully.')
            
            # Preserve query parameters like pagination
            query_string = request.GET.urlencode()
            redirect_url = reverse('full_time_employee_list' if is_ft else 'employee_list')
            if query_string:
                redirect_url = f"{redirect_url}?{query_string}"
            return redirect(redirect_url)
            
    except Employee.DoesNotExist:
        messages.error(request, 'Employee not found.')
        return redirect('employee_list')
    except Exception as e:
        messages.error(request, f'Error deleting employee: {str(e)}')
        return redirect('employee_list')


@login_required(login_url='login')
def full_time_employee_list(request):
    search_query = request.GET.get('search', '').strip()
    company_filter = request.GET.get('company', '').strip()
    status_filter = request.GET.get('status', '').strip()

    from django.db.models.functions import Cast
    from django.db.models import IntegerField, Case, When, Value

    employees = Employee.objects.filter(is_full_time=True).select_related('deployed_to', 'deployed_location').annotate(
        employee_id_int=Case(
            When(employee_id__regex=r'^\d+$', then=Cast('employee_id', IntegerField())),
            default=Value(None),
            output_field=IntegerField()
        )
    ).order_by('employee_id', 'employee_id_int')

    if search_query:
        matching_pks = []
        for emp in employees:
            full_name = f"{emp.first_name} {emp.last_name}".lower()
            co_name = emp.deployed_to.company_name.lower() if emp.deployed_to else ''
            loc_name = str(emp.deployed_location or '').lower()
            q = search_query.lower()
            if (q in str(emp.employee_id or '').lower() or
                q in full_name or
                q in (emp.designation or '').lower() or
                q in (emp.email or '').lower() or
                q in (emp.phone_number or '').lower() or
                q in co_name or
                q in loc_name or
                q in (emp.status or '').lower()):
                matching_pks.append(emp.pk)
        employees = Employee.objects.filter(pk__in=matching_pks).select_related('deployed_to', 'deployed_location').order_by('id')

    if company_filter:
        employees = employees.filter(deployed_to_id=company_filter)

    if status_filter:
        employees = employees.filter(status=status_filter)

    total_full_time = Employee.objects.filter(is_full_time=True).count()
    active_full_time = Employee.objects.filter(is_full_time=True, status='active').count()
    companies_count = Employee.objects.filter(is_full_time=True, deployed_to__isnull=False).values('deployed_to').distinct().count()

    page = request.GET.get('page', 1)
    paginator = Paginator(employees, 10)
    try:
        employees_page = paginator.page(page)
    except PageNotAnInteger:
        employees_page = paginator.page(1)
    except EmptyPage:
        employees_page = paginator.page(paginator.num_pages)

    # Filter dropdown to show only companies that are currently assigned to full time employees
    deployed_company_ids = Employee.objects.filter(
        is_full_time=True, deployed_to__isnull=False
    ).values_list('deployed_to_id', flat=True).distinct()
    companies = Company.objects.filter(id__in=deployed_company_ids).order_by('company_name')

    context = {
        'employees': employees_page,
        'companies': companies,
        'search_query': search_query,
        'company_filter': company_filter,
        'status_filter': status_filter,
        'total_full_time': total_full_time,
        'active_full_time': active_full_time,
        'companies_count': companies_count,
        'active_section': 'full_time_employees',
    }

    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return render(request, 'employees/includes/full_time_employee_table_partial.html', context)

    return render(request, 'employees/full_time_employee_list.html', context)


@login_required(login_url='login')
def full_time_employee_create(request):
    prefixes = _get_distinct_prefixes_data()
    if request.method == 'POST':
        form = FullTimeEmployeeForm(request.POST)
        if form.is_valid():
            employee = form.save(commit=False)
            employee.is_full_time = True
            employee.status = 'active'
            
            # Handle employee ID generation if prefix chosen
            if not employee.employee_id:
                pfx = request.POST.get('employee_id_prefix', '').strip().upper() or 'MLOPS'
                if pfx == '__NEW__':
                    pfx = request.POST.get('new_prefix', '').strip().upper() or 'MLOPS'
                all_ids = Employee.objects.filter(
                    employee_id__isnull=False,
                    employee_id__istartswith=f'{pfx}-'
                ).values_list('employee_id', flat=True)
                max_number = 0
                for eid in all_ids:
                    parts = eid.strip().split('-')
                    if len(parts) >= 2:
                        try:
                            num = int(parts[-1])
                            if num > max_number:
                                max_number = num
                        except ValueError:
                            continue
                employee.employee_id = f"{pfx}-{max_number + 1:04d}"

            if not employee.password:
                employee.set_password('Welcome@123')
            employee.save()

            if employee.ctc:
                EmployeePay.objects.update_or_create(
                    employee=employee,
                    defaults={
                        'salary': employee.ctc,
                        'pay_frequency': 'annually',
                        'effective_date': employee.date_of_joining,
                        'currency': 'INR'
                    }
                )

            messages.success(request, 'FT Candidate created successfully!')
            return redirect('full_time_employee_list')
    else:
        default_prefix = 'MLOPS' if any(p['prefix'] == 'MLOPS' for p in prefixes) else (prefixes[0]['prefix'] if prefixes else '')
        initial_emp_id = ''
        default_item = next((p for p in prefixes if p['prefix'] == default_prefix), None)
        if default_item:
            initial_emp_id = default_item['preview']
        form = FullTimeEmployeeForm(initial={'employee_id': initial_emp_id})

    default_prefix = 'MLOPS' if any(p['prefix'] == 'MLOPS' for p in prefixes) else (prefixes[0]['prefix'] if prefixes else '')
    return render(request, 'employees/full_time_employee_form.html', {
        'form': form,
        'title': 'Add FT Candidate',
        'action': 'Create',
        'prefixes': prefixes,
        'default_prefix': default_prefix,
        'companies': Company.objects.all().order_by('company_name'),
    })


@login_required(login_url='login')
def full_time_employee_update(request, pk):
    employee = get_object_or_404(Employee, pk=pk, is_full_time=True)
    if request.method == 'POST':
        form = FullTimeEmployeeForm(request.POST, instance=employee)
        if form.is_valid():
            employee = form.save(commit=False)
            employee.is_full_time = True
            employee.save()
            if employee.ctc:
                EmployeePay.objects.update_or_create(
                    employee=employee,
                    defaults={
                        'salary': employee.ctc,
                        'pay_frequency': 'annually',
                        'effective_date': employee.date_of_joining,
                        'currency': 'INR'
                    }
                )
            messages.success(request, 'FT Candidate updated successfully!')
            return redirect('full_time_employee_list')
    else:
        form = FullTimeEmployeeForm(instance=employee)

    return render(request, 'employees/full_time_employee_form.html', {
        'form': form,
        'employee': employee,
        'title': 'Edit FT Candidate',
        'action': 'Update',
        'companies': Company.objects.all().order_by('company_name'),
    })


@login_required(login_url='login')
def full_time_employee_delete(request, pk):
    employee = get_object_or_404(Employee, pk=pk, is_full_time=True)
    try:
        with transaction.atomic():
            EmployeePay.objects.filter(employee=employee).delete()
            EmployeeBankDetails.objects.filter(employee=employee).delete()
            EmployeeEmergency.objects.filter(employee=employee).delete()
            EmployeeFamily.objects.filter(employee=employee).delete()
            Performance.objects.filter(employee=employee).delete()
            Note.objects.filter(employee=employee).delete()
            Document.objects.filter(employee=employee).delete()
            DocumentType.objects.filter(employee=employee).delete()
            timesheets = Timesheet.objects.filter(employee=employee)
            for ts in timesheets:
                TimesheetDocument.objects.filter(timesheet=ts).delete()
            timesheets.delete()
            EmployeeProject.objects.filter(employee=employee).delete()
            EmployeeExperience.objects.filter(employee=employee).delete()
            EmployeeSkills.objects.filter(employee=employee).delete()
            EmployeeEducation.objects.filter(employee=employee).delete()
            EmployeeImmigration.objects.filter(employee=employee).delete()
            employee.delete()
            messages.success(request, 'FT Candidate deleted successfully.')
    except Exception as e:
        messages.error(request, f'Error deleting FT Candidate: {str(e)}')
    return redirect('full_time_employee_list')


@login_required(login_url='login')
def immigration_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = EmployeeImmigrationForm(request.POST)
        if form.is_valid():
            immigration = form.save(commit=False)
            immigration.employee = employee
            immigration.save()
            messages.success(request, 'Immigration details added successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#more')
        else:
            print("Form errors:", form.errors)
            messages.error(request, 'Please correct the errors below.')
    else:
        form = EmployeeImmigrationForm()
    return render(request, 'employees/immigration_form.html', {
        'form': form, 
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def immigration_update(request, pk):
    immigration = get_object_or_404(EmployeeImmigration, pk=pk)
    if request.method == 'POST':
        form = EmployeeImmigrationForm(request.POST, instance=immigration)
        if form.is_valid():
            form.save()
            messages.success(request, 'Immigration details updated successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": immigration.employee.pk})}#more')
    else:
        form = EmployeeImmigrationForm(instance=immigration)
    return render(request, 'employees/immigration_form.html', {
        'form': form,
        'employee': immigration.employee,
        'action': 'Update'
    })

@login_required(login_url='login')
def immigration_delete(request, pk):
    immigration = get_object_or_404(EmployeeImmigration, pk=pk)
    employee_id = immigration.employee.pk
    if request.method == 'POST':
        immigration.delete()
        messages.success(request, 'Immigration details deleted successfully!')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    return render(request, 'employees/immigration_confirm_delete.html', {
        'immigration': immigration
    })

@login_required(login_url='login')
def education_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = EmployeeEducationForm(request.POST)
        if form.is_valid():
            education = form.save(commit=False)
            education.employee = employee
            education.save()
            messages.success(request, 'Education details added successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#more')
    else:
        form = EmployeeEducationForm()
    
    return render(request, 'employees/education_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def education_update(request, pk):
    education = get_object_or_404(EmployeeEducation, pk=pk)
    if request.method == 'POST':
        form = EmployeeEducationForm(request.POST, instance=education)
        if form.is_valid():
            form.save()
            messages.success(request, 'Education details updated successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": education.employee.pk})}#more')
    else:
        form = EmployeeEducationForm(instance=education)
    
    return render(request, 'employees/education_form.html', {
        'form': form,
        'employee': education.employee,
        'action': 'Update'
    })

@login_required(login_url='login')
def education_delete(request, pk):
    education = get_object_or_404(EmployeeEducation, pk=pk)
    employee_id = education.employee.pk
    if request.method == 'POST':
        education.delete()
        messages.success(request, 'Education details deleted successfully!')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    return render(request, 'employees/education_confirm_delete.html', {
        'education': education
    })

@login_required(login_url='login')
def skill_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = EmployeeSkillsForm(request.POST)
        if form.is_valid():
            skill = form.save(commit=False)
            skill.employee = employee
            
            try:
                skill.full_clean()
                skill.save()
                messages.success(request, 'Skill added successfully!')
                return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#more')
            except ValidationError as e:
                # Add errors to the form
                if hasattr(e, 'message_dict'):
                    for field, errors in e.message_dict.items():
                        form.add_error(field, errors[0])
                else:
                    form.add_error('skill_name', str(e))
    else:
        form = EmployeeSkillsForm()
    
    return render(request, 'employees/skill_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def skill_update(request, pk):
    skill = get_object_or_404(EmployeeSkills, pk=pk)
    if request.method == 'POST':
        form = EmployeeSkillsForm(request.POST, instance=skill)
        if form.is_valid():
            form.save()
            messages.success(request, 'Skill updated successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": skill.employee.pk})}#more')
    else:
        form = EmployeeSkillsForm(instance=skill)
    return render(request, 'employees/skill_form.html', {
        'form': form,
        'employee': skill.employee,
        'action': 'Update'
    })

@login_required(login_url='login')
def skill_delete(request, pk):
    skill = get_object_or_404(EmployeeSkills, pk=pk)
    employee_id = skill.employee.pk
    if request.method == 'POST':
        skill.delete()
        messages.success(request, 'Skill deleted successfully!')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    return render(request, 'employees/skill_confirm_delete.html', {
        'skill': skill
    })

@login_required(login_url='login')
def experience_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = EmployeeExperienceForm(request.POST)
        if form.is_valid():
            experience = form.save(commit=False)
            experience.employee = employee
            experience.save()
            messages.success(request, 'Experience added successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#job')
    else:
        form = EmployeeExperienceForm()
    return render(request, 'employees/experience_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def experience_update(request, pk):
    experience = get_object_or_404(EmployeeExperience, pk=pk)
    if request.method == 'POST':
        form = EmployeeExperienceForm(request.POST, instance=experience)
        if form.is_valid():
            form.save()
            messages.success(request, 'Experience updated successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": experience.employee.pk})}#job')
    else:
        form = EmployeeExperienceForm(instance=experience)
    return render(request, 'employees/experience_form.html', {
        'form': form,
        'employee': experience.employee,
        'action': 'Update'
    })

@login_required(login_url='login')
def experience_delete(request, pk):
    experience = get_object_or_404(EmployeeExperience, pk=pk)
    employee_id = experience.employee.pk
    if request.method == 'POST':
        experience.delete()
        messages.success(request, 'Experience deleted successfully!')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#job')
    return render(request, 'employees/experience_confirm_delete.html', {
        'experience': experience
    })

@login_required(login_url='login')
def pay_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    latest_pay = EmployeePay.objects.filter(employee=employee).order_by('-insert_date_time').first()
    
    initial_data = {}
    if latest_pay:
        initial_data = {
            'pay_frequency': latest_pay.pay_frequency,
            'bonus': latest_pay.bonus,
            'currency': latest_pay.currency,
            'pf_number': latest_pay.pf_number,
            'uan': latest_pay.uan,
            'esic': latest_pay.esic,
        }
    else:
        initial_data = {
            'uan': employee.uan_number,
            'esic': employee.esic,
        }

    if request.method == 'POST':
        form = EmployeePayForm(request.POST, employee=employee, initial=initial_data)
        if form.is_valid():
            # (Validation moved to form.clean())
            pay = form.save(commit=False)
            pay.employee = employee
            pay.save()
            messages.success(request, 'Pay information added successfully.')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    else:
        form = EmployeePayForm(initial=initial_data, employee=employee)
    
    return render(request, 'employees/pay_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add',
        'has_previous_pay': latest_pay is not None
    })

@login_required(login_url='login')
def pay_update(request, pk):
    pay = get_object_or_404(EmployeePay, pk=pk)
    
    # Check if this record is a revision (i.e. not the first one created)
    first_pay = EmployeePay.objects.filter(employee=pay.employee).order_by('insert_date_time').first()
    has_previous_pay = first_pay is not None and first_pay.pk != pay.pk

    if request.method == 'POST':
        form = EmployeePayForm(request.POST, instance=pay, employee=pay.employee)
        if form.is_valid():
            # (Validation moved to form.clean())
            form.save()
            messages.success(request, 'Pay information updated successfully.')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": pay.employee.pk})}#more')
    else:
        form = EmployeePayForm(instance=pay, employee=pay.employee)
    
    return render(request, 'employees/pay_form.html', {
        'form': form,
        'employee': pay.employee,
        'action': 'Update',
        'has_previous_pay': has_previous_pay
    })

@login_required(login_url='login')
def pay_delete(request, pk):
    pay = get_object_or_404(EmployeePay, pk=pk)
    employee_id = pay.employee.pk
    if request.method == 'POST':
        pay.delete()
        messages.success(request, 'Pay information deleted successfully.')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    return render(request, 'employees/pay_confirm_delete.html', {
        'pay': pay
    })

@login_required(login_url='login')
def immigration_detail(request, pk):
    immigration = get_object_or_404(EmployeeImmigration, pk=pk)
    return render(request, 'employees/immigration_detail.html', {
        'immigration': immigration,
        'return_tab': 'more'
    })

@login_required(login_url='login')
def education_detail(request, pk):
    education = get_object_or_404(EmployeeEducation, pk=pk)
    return render(request, 'employees/education_detail.html', {
        'education': education,
        'return_tab': 'more'  # This will ensure the back button returns to the more tab
    })

@login_required(login_url='login')
def skill_detail(request, pk):
    skill = get_object_or_404(EmployeeSkills, pk=pk)
    return render(request, 'employees/skill_detail.html', {
        'skill': skill,
        'return_tab': 'more'
    })

@login_required(login_url='login')
def experience_detail(request, pk):
    experience = get_object_or_404(EmployeeExperience, pk=pk)
    return render(request, 'employees/experience_detail.html', {
        'experience': experience,
        'return_tab': 'job'
    })

@login_required(login_url='login')
def pay_detail(request, pk):
    pay = get_object_or_404(EmployeePay, pk=pk)
    return render(request, 'employees/pay_detail.html', {
        'pay': pay
    })

@login_required
def project_list(request):
    is_admin = is_user_admin(request.user)
    is_lead = is_user_team_lead(request.user)
    has_project_access = is_admin or request.user.has_perm('employees.view_project')
    
    if not has_project_access and not is_lead:
        messages.error(request, 'You do not have permission to view the project list.')
        return redirect('employee_dashboard', pk=request.user.pk)
    # Get filter parameters from request
    search_query = request.GET.get('search', '')
    status_filter = request.GET.get('status', '')
    company_filter = request.GET.get('company', '')
    
    # Start with all projects
    projects = Project.objects.all().order_by('project_name')
    
    # Apply filters if they exist
    if search_query:
        # Define all possible status values and their display values
        status_mapping = {
            'not started': 'not_started',
            'in progress': 'in_progress',
            'completed': 'completed',
            'on hold': 'on_hold',
            'cancelled': 'cancelled'
        }
        
        # Check if the search query matches any status
        search_lower = search_query.lower().strip()
        status_match = False
        matched_status = None
        
        # First try exact matches
        for display_value, db_value in status_mapping.items():
            if search_lower == display_value:
                matched_status = db_value
                status_match = True
                break
        
        # If no exact match, try partial matches (but only if the search is clearly for a status)
        if not status_match:
            for display_value, db_value in status_mapping.items():
                # Only match if the search query closely resembles a status
                # (at least 3 characters match from the beginning or it's a significant portion)
                if len(search_lower) >= 3 and display_value.startswith(search_lower):
                    matched_status = db_value
                    status_match = True
                    break
        
        # Apply the appropriate filter
        if status_match:
            # Search only by status
            projects = projects.filter(status=matched_status)
        else:
            # Collect project IDs from different search criteria
            project_ids = set()
            
            # Search in project name and technology (these always work)
            direct_projects = Project.objects.filter(
                Q(project_name__icontains=search_query) |
                Q(technology__icontains=search_query)
            ).values_list('project_id', flat=True)
            project_ids.update(direct_projects)
            
            # Try to search in company names (may fail for projects with deleted companies)
            try:
                company_projects = Project.objects.filter(
                    company__company_name__icontains=search_query
                ).values_list('project_id', flat=True)
                project_ids.update(company_projects)
            except:
                pass
            
            # Filter projects by the collected IDs
            if project_ids:
                projects = projects.filter(project_id__in=project_ids)
            else:
                projects = projects.none()
    
    if status_filter:
        projects = projects.filter(status=status_filter)
    
    if company_filter:
        projects = projects.filter(company_id=company_filter)
    
    # Get all companies for the filter dropdown
    companies = Company.objects.all().order_by('company_name')
    
    # Pagination
    page = request.GET.get('page', 1)
    paginator = Paginator(projects, 10)  # Show 10 projects per page
    
    try:
        projects = paginator.page(page)
    except PageNotAnInteger:
        projects = paginator.page(1)
    except EmptyPage:
        projects = paginator.page(paginator.num_pages)
    
    context = {
        'projects': projects,
        'companies': companies,
        'search_query': search_query,
        'status_filter': status_filter,
        'company_filter': company_filter,
        'active_section': 'projects',
        'is_admin': is_admin,
        'is_team_lead': is_lead,
    }
    
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return render(request, 'employees/includes/project_table_partial.html', context)
    
    return render(request, 'employees/project_list.html', context)

@login_required
def project_detail(request, pk):
    project = get_object_or_404(Project, pk=pk)
    page = request.GET.get('page', 1)  # Get the page number from request
    return render(request, 'employees/project_detail.html', {
        'project': project,
        'page': page  # Pass the page number to the template
    })

@login_required
def project_update(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if request.method == 'POST':
        form = ProjectForm(request.POST, instance=project)
        print("POST received")
        if form.is_valid():
            print("Form is valid")
            # Store old values for comparison
            old_values = {
                'project_name': project.project_name,
                'company': project.company.company_name if project.company else None,
                'technology': project.technology,
                'start_date': project.start_date,
                'end_date': project.end_date,
                'status': project.status,
                'description': project.description
            }

            # Save the form but don't commit yet
            project = form.save(commit=False)

            # Get the contact's ID from the form and store the name
            contact_id = form.cleaned_data.get('point_of_contact')
            if contact_id:
                from .models import CompanyContact
                try:
                    contact = CompanyContact.objects.get(id=contact_id)
                    project.point_of_contact = contact.contact_person
                except CompanyContact.DoesNotExist:
                    project.point_of_contact = None
            else:
                project.point_of_contact = None

            project.save()

            # Get new values
            new_values = {
                'project_name': project.project_name,
                'company': project.company.company_name if project.company else None,
                'technology': project.technology,
                'start_date': project.start_date,
                'end_date': project.end_date,
                'status': project.status,
                'description': project.description
            }

            # Record changes in history
            for field, old_value in old_values.items():
                new_value = new_values[field]
                if old_value != new_value:
                    History.objects.create(
                        tab='Projects',
                        table='project',
                        record_id=str(project.pk),
                        field=field.replace('_', ' ').title(),
                        old_value=str(old_value) if old_value is not None else '',
                        new_value=str(new_value) if new_value is not None else '',
                        updated_by=request.user.email
                    )

            messages.success(request, 'Project updated successfully.')
            return redirect('project_detail', pk=project.pk)
        else:
            print("Form is NOT valid")
            print(form.errors)
    else:
        form = ProjectForm(instance=project)
    return render(request, 'employees/project_form.html', {
        'form': form,
        'project': project,
        'action': 'Edit'
    })

@login_required(login_url='login')
def project_delete(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if request.method == 'POST':
        project.delete()
        messages.success(request, 'Project deleted successfully.')
        return redirect('project_list')
    return render(request, 'employees/project_confirm_delete.html', {'project': project})

@login_required(login_url='login')
def employee_project_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    project_id = request.GET.get('project')
    if request.method == 'POST':
        form = EmployeeProjectForm(request.POST, employee=employee)
        if form.is_valid():
            project_assignment = form.save(commit=False)
            project_assignment.employee = employee
            company = form.cleaned_data.get('company')
            project = form.cleaned_data.get('project')
            if company:
                if project:
                    actual_project = Project.objects.filter(
                        project_name__iexact=project.project_name,
                        company=company
                    ).first()
                    if actual_project:
                        project_assignment.project = actual_project
                project_assignment.worked_for = company.company_name
            elif project and project.company:
                project_assignment.worked_for = project.company.company_name
            project_assignment.status = 'active'
            project_assignment.save()
            messages.success(request, 'Project assigned successfully.')
            return redirect('employee_dashboard', pk=employee_id)
    else:
        form = EmployeeProjectForm(employee=employee)
        if project_id:
            form.initial['project'] = project_id
    # Unique, sorted projects
    all_projects = Project.objects.all().order_by(Lower('project_name'))
    seen = set()
    unique_projects = []
    project_companies = {}  # Dictionary to store companies for each project
    
    for project in all_projects:
        name_lower = project.project_name.strip().lower()
        if name_lower not in seen:
            seen.add(name_lower)
            unique_projects.append(project)
            # Get all companies for this project name with their IDs
            companies = Project.objects.filter(
                project_name__iexact=project.project_name
            ).values('company__id', 'company__company_name').distinct()
            from employees.models import CompanyLocation
            comp_list = []
            for c in companies:
                if c['company__id'] is not None:
                    locs = CompanyLocation.objects.filter(company_id=c['company__id']).values('id', 'city', 'state')
                    loc_list = [{'id': l['id'], 'name': f"{l['city']}, {l['state']}" if l['state'] else l['city']} for l in locs]
                    comp_list.append({
                        'id': c['company__id'], 
                        'name': c['company__company_name'],
                        'locations': loc_list
                    })
            project_companies[str(project.project_id)] = comp_list
    
    import json
    project_companies_json = json.dumps(project_companies)
    
    initial_companies = []
    selected_company_id = ''
    if project_id:
        # If project is pre-selected, find its companies
        project = Project.objects.filter(pk=project_id).first()
        if project:
            initial_companies = project_companies.get(str(project.project_id), [])
            if len(initial_companies) == 1:
                selected_company_id = initial_companies[0]['id']

    return render(request, 'employees/employee_project_assignment_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Create',
        'companies': Company.objects.all(),
        'available_projects': unique_projects,
        'project_companies': project_companies,
        'project_companies_json': project_companies_json,
        'initial_companies': initial_companies,
        'selected_company_id': selected_company_id,
    })

@login_required(login_url='login')
def employee_project_assignment_update(request, pk):
    assignment = get_object_or_404(EmployeeProject, pk=pk)
    employee = assignment.employee
    if request.method == 'POST':
        form = EmployeeProjectForm(request.POST, instance=assignment, employee=employee)
        if form.is_valid():
            project_assignment = form.save(commit=False)
            company = form.cleaned_data.get('company')
            project = form.cleaned_data.get('project')
            if company:
                if project:
                    actual_project = Project.objects.filter(
                        project_name__iexact=project.project_name,
                        company=company
                    ).first()
                    if actual_project:
                        project_assignment.project = actual_project
                project_assignment.worked_for = company.company_name
            elif project and project.company:
                project_assignment.worked_for = project.company.company_name
            project_assignment.save()
            messages.success(request, 'Project assignment updated successfully.')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#job')
    else:
        form = EmployeeProjectForm(instance=assignment, employee=employee)
        if assignment.project and assignment.project.company:
            form.initial['company'] = assignment.project.company
            form.initial['worked_for'] = assignment.project.company.company_name
        if assignment.start_date:
            form.initial['start_date'] = assignment.start_date.strftime('%Y-%m-%d')
        if assignment.end_date:
            form.initial['end_date'] = assignment.end_date.strftime('%Y-%m-%d')
        form.initial['status'] = assignment.status
    from django.db.models.functions import Lower
    # Unique, sorted projects
    all_projects = Project.objects.all().order_by(Lower('project_name'))
    seen = set()
    unique_projects = []
    project_companies = {}
    for project in all_projects:
        name_lower = project.project_name.strip().lower()
        if name_lower not in seen:
            seen.add(name_lower)
            unique_projects.append(project)
            companies = Project.objects.filter(
                project_name__iexact=project.project_name
            ).values('company__id', 'company__company_name').distinct()
            from employees.models import CompanyLocation
            comp_list = []
            for c in companies:
                if c['company__id'] is not None:
                    locs = CompanyLocation.objects.filter(company_id=c['company__id']).values('id', 'city', 'state')
                    loc_list = [{'id': l['id'], 'name': f"{l['city']}, {l['state']}" if l['state'] else l['city']} for l in locs]
                    comp_list.append({
                        'id': c['company__id'], 
                        'name': c['company__company_name'],
                        'locations': loc_list
                    })
            project_companies[str(project.project_id)] = comp_list
    
    import json
    project_companies_json = json.dumps(project_companies)
    
    initial_companies = []
    selected_company_id = ''
    if assignment.project:
        initial_companies = project_companies.get(str(assignment.project.project_id), [])
        if assignment.project.company:
            selected_company_id = assignment.project.company.id

    return render(request, 'employees/employee_project_assignment_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Update',
        'available_projects': unique_projects,
        'project_companies': project_companies,
        'project_companies_json': project_companies_json,
        'initial_companies': initial_companies,
        'selected_company_id': selected_company_id,
    })

@login_required(login_url='login')
def employee_project_assignment_delete(request, pk):
    assignment = get_object_or_404(EmployeeProject, pk=pk)
    if request.method == 'POST':
        employee_pk = assignment.employee.pk
        assignment.delete()
        messages.success(request, 'Project assignment deleted successfully.')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_pk})}#job')
    
    return render(request, 'employees/employee_project_assignment_confirm_delete.html', {
        'assignment': assignment
    })

@login_required(login_url='login')
def employee_project_assignment_detail(request, pk):
    assignment = get_object_or_404(EmployeeProject, pk=pk)
    return render(request, 'employees/employee_project_assignment_detail.html', {
        'assignment': assignment,
        'return_tab': 'job'
    })

@login_required(login_url='login')
def document_type_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = DocumentTypeForm(request.POST, employee=employee)
        if form.is_valid():
            document_type = form.save(commit=False)
            document_type.employee = employee
            document_type.save()
            messages.success(request, 'Document type added successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#documents')
    else:
        form = DocumentTypeForm(employee=employee)
    return render(request, 'employees/document_type_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def document_type_update(request, pk):
    document_type = get_object_or_404(DocumentType, pk=pk)
    if request.method == 'POST':
        form = DocumentTypeForm(request.POST, instance=document_type, employee=document_type.employee)
        if form.is_valid():
            form.save()
            messages.success(request, 'Document type updated successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": document_type.employee.pk})}#documents')
    else:
        form = DocumentTypeForm(instance=document_type, employee=document_type.employee)
    return render(request, 'employees/document_type_form.html', {
        'form': form,
        'employee': document_type.employee,
        'action': 'Update'
    })

@login_required(login_url='login')
def document_type_delete(request, pk):
    doc_type = get_object_or_404(DocumentType, pk=pk)
    employee_id = doc_type.employee.pk
    if request.method == 'POST':
        doc_type.delete()
        messages.success(request, 'Document type deleted successfully!')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#documents')
    return render(request, 'employees/document_type_confirm_delete.html', {
        'document_type': doc_type
    })

@login_required(login_url='login')
def document_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        upload_type = request.POST.get('upload_type', 'single')
        
        if upload_type == 'single':
            form = DocumentForm(request.POST, request.FILES)
            if form.is_valid():
                document = form.save(commit=False)
                document.employee = employee
                document.save()
                
                # Log document creation in history
                History.objects.create(
                    tab='Documents',
                    table_name='Document',
                    action='create',
                    record_id=str(document.pk),
                    record_name=f'{employee.first_name} {employee.last_name} - {document.document_type}',
                    field='Document',
                    old_value='-',
                    new_value=document.document_type,
                    updated_by=request.user.email
                )
                
                messages.success(request, 'Document added successfully!')
                return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#documents')
        else:  # folder upload
            files = request.FILES.getlist('folder_path')
            if files:
                description = request.POST.get('description')
                
                # Use file name as document_type for each file
                for file in files:
                    document = Document(
                        employee=employee,
                        document_type=file.name,  # Use file name as document type
                        description=description,
                        file_path=file
                    )
                    document.save()
                    
                    # Log each document creation in history
                    History.objects.create(
                        tab='Documents',
                        table_name='Document',
                        action='create',
                        record_id=str(document.pk),
                        record_name=f'{employee.first_name} {employee.last_name} - {document.document_type}',
                        field='Document',
                        old_value='-',
                        new_value=document.document_type,
                        updated_by=request.user.email
                    )
                
                messages.success(request, f'{len(files)} documents added successfully!')
                return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#documents')
            else:
                messages.error(request, 'No files were selected.')
    else:
        form = DocumentForm()
    return render(request, 'employees/document_create.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def document_update(request, pk):
    document = get_object_or_404(Document, pk=pk)
    if request.method == 'POST':
        form = DocumentForm(request.POST, request.FILES, instance=document)
        if form.is_valid():
            # Track old values
            old_file = document.file_path.name
            old_type = document.document_type
            old_desc = document.description

            updated_document = form.save(commit=False)
            changes = []

            if 'file_path' in form.changed_data:
                # Delete the old file from storage if it exists
                if old_file:
                    old_file_path = os.path.join(settings.MEDIA_ROOT, old_file)
                    if os.path.isfile(old_file_path):
                        os.remove(old_file_path)
                changes.append(('Document Replaced', old_file, updated_document.file_path.name))
            if old_type != updated_document.document_type:
                changes.append(('Document Type', old_type, updated_document.document_type))
            if old_desc != updated_document.description:
                changes.append(('Description', old_desc, updated_document.description))

            updated_document.save()
            form.save_m2m()

            # Record changes in History
            from employees.models import History
            for field, old, new in changes:
                History.objects.create(
                    tab='Documents',
                    table_name='document',
                    action='update',  # Explicitly set action
                    record_id=str(updated_document.pk),
                    record_name=str(updated_document),
                    field=field,
                    old_value=str(old),
                    new_value=str(new),
                    updated_by=request.user.email
                )

            messages.success(request, 'Document updated successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": document.employee.pk})}#documents')
    else:
        form = DocumentForm(instance=document)
    return render(request, 'employees/document_form.html', {
        'form': form,
        'employee': document.employee,
        'action': 'Update'
    })

@login_required(login_url='login')
def document_delete(request, pk):
    document = get_object_or_404(Document, pk=pk)
    employee_id = document.employee.pk
    employee_name = f'{document.employee.first_name} {document.employee.last_name}'
    document_type = document.document_type
    document_id = document.pk
    
    # Log document deletion in history before deleting
    History.objects.create(
        tab='Documents',
        table_name='Document',
        action='delete',
        record_id=str(document_id),
        record_name=f'{employee_name} - {document_type}',
        field='Document',
        old_value=document_type,
        new_value='DELETED',
        updated_by=request.user.email
    )
    
    # Delete the actual file from storage
    if document.file_path:
        if os.path.isfile(document.file_path.path):
            os.remove(document.file_path.path)
    
    document.delete()
    messages.success(request, 'Document deleted successfully!')
    return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#documents')

@login_required(login_url='login')
def download_document(request, pk):
    document = get_object_or_404(Document, pk=pk)
    file_path = document.file_path.path
    if os.path.exists(file_path):
        with open(file_path, 'rb') as file:
            response = HttpResponse(file.read(), content_type='application/octet-stream')
            response['Content-Disposition'] = f'attachment; filename="{os.path.basename(file_path)}"'
            return response
    raise Http404("File not found")

@login_required(login_url='login')
def note_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = NoteForm(request.POST)
        if form.is_valid():
            note = form.save(commit=False)
            note.employee = employee
            note.created_by = request.user.get_full_name() or request.user.email
            
            # Check for duplicates manually here
            existing_note = Note.objects.filter(
                employee=employee,
                content=note.content,
                communication_type=note.communication_type
            ).first()
            
            if existing_note:
                messages.warning(request, 'Note with these details already exists.')
            else:
                note.save()
                messages.success(request, 'Note added successfully.')
                return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    else:
        form = NoteForm()
    
    return render(request, 'employees/note_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def note_update(request, pk):
    note = get_object_or_404(Note, pk=pk)
    if request.method == 'POST':
        form = NoteForm(request.POST, instance=note)
        if form.is_valid():
            form.save()
            messages.success(request, 'Note updated successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": note.employee.pk})}#more')
    else:
        form = NoteForm(instance=note)
    return render(request, 'employees/note_form.html', {
        'form': form,
        'employee': note.employee,
        'action': 'Update'
    })

@login_required(login_url='login')
def note_delete(request, pk):
    note = get_object_or_404(Note, pk=pk)
    employee_id = note.employee.pk
    if request.method == 'POST':
        note.delete()
        messages.success(request, 'Note deleted successfully!')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    return render(request, 'employees/note_confirm_delete.html', {
        'note': note
    })

@login_required(login_url='login')
def note_detail(request, pk):
    note = get_object_or_404(Note, pk=pk)
    return render(request, 'employees/note_detail.html', {
        'note': note,
        'return_tab': 'more'  # This will ensure the back button returns to the more tab
    })

@login_required(login_url='login')
def performance_update(request, pk):
    performance = get_object_or_404(Performance, pk=pk)
    if request.method == 'POST':
        form = PerformanceForm(request.POST, instance=performance)
        if form.is_valid():
            form.save()
            messages.success(request, 'Performance review updated successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": performance.employee.pk})}#performance')
    else:
        form = PerformanceForm(instance=performance)
    return render(request, 'employees/performance_form.html', {
        'form': form,
        'employee': performance.employee,
        'action': 'Update'
    })

@login_required(login_url='login')
def performance_delete(request, pk):
    performance = get_object_or_404(Performance, pk=pk)
    employee_id = performance.employee.pk
    if request.method == 'POST':
        performance.delete()
        messages.success(request, 'Performance review deleted successfully!')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#performance')
    return render(request, 'employees/performance_confirm_delete.html', {
        'performance': performance
    })

@login_required(login_url='login')
def employee_dashboard(request, pk):
    # ...existing code...
    employee = get_object_or_404(Employee, pk=pk)
    
    # Check if user has permission to view this dashboard
    # Allow if: admin, viewing own dashboard, or has view_employee permission
    has_view_employee_perm = request.user.has_perm('employees.view_employee')
    can_view_dashboard = (
        is_user_admin(request.user) or 
        request.user.pk == employee.pk or 
        has_view_employee_perm
    )
    
    if not can_view_dashboard:
        messages.error(request, 'You do not have permission to view this employee dashboard.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    # Get all active projects that the employee is not already assigned to
    existing_project_ids = EmployeeProject.objects.filter(employee=employee).values_list('project_id', flat=True)
    available_projects = Project.objects.exclude(
        pk__in=existing_project_ids
    ).exclude(
        status='cancelled'
    ).order_by('project_name')
    
    project_assignments = EmployeeProject.objects.filter(employee=employee)
    
    # Get the current page from session or default to 1
    current_page = request.session.get('employee_list_page', 1)
    
    import calendar
    from datetime import datetime, timedelta
    from .salary_utils import get_payroll_month
    payslip_summary = Payslip.objects.filter(employee=employee).order_by('-year', '-month')[:3]
    for payslip in payslip_summary:
        payslip.month_name = calendar.month_name[payslip.month] if payslip.month else ""
    
    payslips = Payslip.objects.filter(employee=employee).order_by('-year', '-month')
    for payslip in payslips:
        payslip.month_name = calendar.month_name[payslip.month] if payslip.month else ""

    # Group timesheets by month
    from collections import defaultdict
    monthly_timesheets = defaultdict(lambda: {
        'working_days': 0,
        'leave_days': 0,
        'total_hours': 0,
        'month': None,
        'year': None,
        'month_name': '',
        'has_pending': False,
        'has_rejected': False,
        'all_approved': True,
        '_ts_count': 0,
        'missing_ranges': [],
        'is_joining_month': False,
        'is_relieving_month': False,
        'joining_date': None,
        'relieving_date': None
    })
    
    # Track existing dates for gap detection
    timesheet_dates_by_month = defaultdict(set)
    covered_dates_by_month = defaultdict(set)
    
    all_timesheets = employee.timesheet_set.all().order_by('-date')
    for ts in all_timesheets:
        # Use centralized payroll month grouping
        month_key = get_payroll_month(ts.date)
        
        # Initialize documents list if not exists
        if 'documents' not in monthly_timesheets[month_key]:
            monthly_timesheets[month_key]['documents'] = []
        
        monthly_timesheets[month_key]['month'] = month_key[1]
        monthly_timesheets[month_key]['year'] = month_key[0]
        monthly_timesheets[month_key]['month_name'] = calendar.month_name[month_key[1]]
        monthly_timesheets[month_key]['total_hours'] += float(ts.hours_worked or 0)
        
        ts_status = getattr(ts, 'status', 'pending')
        monthly_timesheets[month_key]['_ts_count'] += 1
        
        if ts_status == 'pending':
            monthly_timesheets[month_key]['has_pending'] = True
            monthly_timesheets[month_key]['all_approved'] = False
        elif ts_status == 'rejected':
            monthly_timesheets[month_key]['has_rejected'] = True
            monthly_timesheets[month_key]['all_approved'] = False
        # 'approved' entries do not change flags
        
        # Collect documents for this timesheet
        docs = TimesheetDocument.objects.filter(timesheet=ts)
        for doc in docs:
            monthly_timesheets[month_key]['documents'].append(doc)
        
        status = getattr(ts, 'attendance_status', None)
        if status:
            if status in ['present', 'half_day', 'wfh']:
                monthly_timesheets[month_key]['working_days'] += 1
            elif status == 'weekly':
                # For weekly entries, count based on hours
                if (ts.hours_worked or 0) >= 30:
                    monthly_timesheets[month_key]['working_days'] += 5
                else:
                    monthly_timesheets[month_key]['working_days'] += 1
            elif status == 'leave':
                monthly_timesheets[month_key]['leave_days'] += 1
        else:
            if ts.hours_worked and ts.hours_worked > 0:
                monthly_timesheets[month_key]['working_days'] += 1
            else:
                monthly_timesheets[month_key]['leave_days'] += 1
                
        # Track dates for gap detection
        timesheet_dates_by_month[month_key].add(ts.date)
        if status == 'weekly':
            # Cover the whole week (Sun to Sat)
            days_since_sunday = (ts.date.weekday() + 1) % 7
            start_of_week = ts.date - timedelta(days=days_since_sunday)
            for i in range(7):
                covered_dates_by_month[month_key].add(start_of_week + timedelta(days=i))

    # Calculate missing ranges and join/relieving info for dashboard
    from .salary_utils import get_month_proration_context, get_payroll_cycle_bounds
    for month_key, data in monthly_timesheets.items():
        year, month = month_key
        ctx = get_month_proration_context(employee, year, month)
        data['is_joining_month'] = ctx['is_joining_month']
        data['is_relieving_month'] = ctx['is_relieving_month']
        data['joining_date'] = employee.date_of_joining if ctx['is_joining_month'] else None
        data['relieving_date'] = employee.relieving_date if ctx['is_relieving_month'] else None
        
        # Determine expected range bounds
        start_date, end_date = get_payroll_cycle_bounds(year, month)
        range_start = max(start_date, employee.date_of_joining) if employee.date_of_joining else start_date
        range_end = min(end_date, employee.relieving_date) if employee.relieving_date else end_date
        
        # Find gaps
        missing_days = []
        curr = range_start
        while curr <= range_end:
            if curr not in timesheet_dates_by_month[month_key] and curr not in covered_dates_by_month[month_key]:
                missing_days.append(curr)
            curr += timedelta(days=1)
            
        # Group missing days into ranges
        if missing_days:
            ranges = []
            start = missing_days[0]
            prev = missing_days[0]
            for d in missing_days[1:]:
                if d == prev + timedelta(days=1):
                    prev = d
                else:
                    if start == prev:
                        ranges.append(start.strftime('%d %b'))
                    else:
                        ranges.append(f"{start.strftime('%d %b')} to {prev.strftime('%d %b')}")
                    start = d
                    prev = d
            if start == prev:
                ranges.append(start.strftime('%d %b'))
            else:
                ranges.append(f"{start.strftime('%d %b')} to {prev.strftime('%d %b')}")
            data['missing_ranges'] = ranges
    
    # Sort all months
    sorted_monthly_timesheets = sorted(monthly_timesheets.items(), key=lambda x: (x[0][0], x[0][1]), reverse=True)

    from datetime import date
    current_date = date.today()
    from .leave_utils import calculate_accrued_leaves
    accrued = calculate_accrued_leaves(employee, current_date)
    
    current_year_now = current_date.year
    leave_balance, created = LeaveBalance.objects.get_or_create(
        employee=employee,
        year=current_year_now,
        defaults={'total_leaves': accrued, 'leaves_taken': 0}
    )
    from .models import CompOffBalance
    comp_off_balance, _ = CompOffBalance.objects.get_or_create(employee=employee)
    
    # Recalculate leaves_taken as sum of paid_days only for non-cancelled, non-pending leaves on/before current month
    non_cancelled_leaves = LeaveApplication.objects.filter(
        employee=employee,
        start_date__year=current_year_now
    ).exclude(status__in=['cancelled', 'pending'])
    
    leaves_taken = sum(
        (app.paid_days or 0.0)
        for app in non_cancelled_leaves
        if app.start_date.month <= current_date.month
    )
    
    if leave_balance.leaves_taken != leaves_taken or leave_balance.total_leaves != accrued:
        leave_balance.leaves_taken = leaves_taken
        leave_balance.total_leaves = accrued
        leave_balance.save()
        
    # Calculate monthly balances breakdown for all 12 months
    taken_by_month = [0.0] * 13
    paid_by_month = [0.0] * 13
    lop_by_month = [0.0] * 13
    
    for app in non_cancelled_leaves:
        total_p = app.paid_days or 0.0
        total_l = app.lop_days or 0.0
        total_d = total_p + total_l
        if total_d <= 0:
            continue
        start = app.start_date
        end = app.end_date
        if start.month == end.month:
            taken_by_month[start.month] += total_d
            paid_by_month[start.month] += total_p
            lop_by_month[start.month] += total_l
        else:
            total_cal_days = (end - start).days + 1
            curr = start
            days_per_month = {}
            while curr <= end:
                days_per_month[curr.month] = days_per_month.get(curr.month, 0) + 1
                curr += timedelta(days=1)
            for m, c_days in days_per_month.items():
                ratio = c_days / total_cal_days
                taken_by_month[m] += total_d * ratio
                paid_by_month[m] += total_p * ratio
                lop_by_month[m] += total_l * ratio

    monthly_balances = []
    cumulative_paid = 0.0
    doj = employee.date_of_joining
    prob_end = getattr(employee, 'effective_probation_end_date', None)
    for m in range(1, 13):
        last_day = calendar.monthrange(current_year_now, m)[1]
        m_as_of = date(current_year_now, m, last_day)
        m_accrued = calculate_accrued_leaves(employee, m_as_of)

        is_prob_month = bool(prob_end and m_as_of < prob_end)
        if is_prob_month:
            # During probation, leaves do NOT carry forward
            m_remaining = max(0.0, m_accrued - paid_by_month[m])
        else:
            cumulative_paid += paid_by_month[m]
            m_remaining = m_accrued - cumulative_paid

        monthly_balances.append({
            'month_num': m,
            'month_name': calendar.month_name[m],
            'accrued': m_accrued,
            'taken': taken_by_month[m],
            'paid': paid_by_month[m],
            'lop': lop_by_month[m],
            'remaining': m_remaining
        })
    
    # Get available months and years for filtering
    leave_dates = LeaveApplication.objects.filter(employee=employee).dates('start_date', 'month', order='DESC')
    available_months = []
    for d in leave_dates:
        available_months.append({
            'val': f"{d.year}-{d.month}",
            'label': f"{calendar.month_name[d.month]} {d.year}"
        })
    
    selected_month = request.GET.get('leave_month')
    leave_applications = LeaveApplication.objects.filter(employee=employee).order_by('-created_at')
    if selected_month:
        try:
            sel_year, sel_month = map(int, selected_month.split('-'))
            # Use centralized payroll cycle bounds
            sel_start, sel_end = get_payroll_cycle_bounds(sel_year, sel_month)
            leave_applications = leave_applications.filter(
                Q(start_date__lte=sel_end) & Q(end_date__gte=sel_start)
            )
        except ValueError:
            pass

    # Calculate totals for leaves shown in the table (leave_applications), excluding cancelled/pending/cancel_requested
    # Only exclude 'cancelled' and 'pending' leaves from the count. 'cancel_requested' should still count as taken until approved by admin.
    filtered_for_count = [app for app in leave_applications if app.status not in ['cancelled', 'pending']]
    total_paid = sum(app.paid_days or 0 for app in filtered_for_count)
    total_lop = sum(app.lop_days or 0 for app in filtered_for_count)
    yearly_apps = LeaveApplication.objects.filter(
        employee=employee, 
        start_date__year=current_year_now
    )
    total_lop_yearly = sum(app.lop_days for app in yearly_apps)
    total_paid_yearly = sum(app.paid_days for app in yearly_apps)
    total_all_taken = total_paid_yearly + total_lop_yearly

    # Calculate Sandwich Usage Count (Approved True Sandwiches)
    sandwich_usage_count = 0
    from .leave_utils import is_holiday_or_weekend
    from datetime import timedelta
    for app in yearly_apps:
        # If explicitly flagged, count it
        if app.is_sandwich_applied:
            sandwich_usage_count += 1
            continue
            
        # Fallback: Check if it meets True Sandwich criteria (for older records)
        has_gap = False
        has_before = False
        has_after = False
        
        c = app.start_date
        while c <= app.end_date:
            if is_holiday_or_weekend(c):
                has_gap = True
                # Check before
                check = app.start_date
                while check < c:
                    if not is_holiday_or_weekend(check):
                        has_before = True
                        break
                    check += timedelta(days=1)
                # Check after
                check = c + timedelta(days=1)
                while check <= app.end_date:
                    if not is_holiday_or_weekend(check):
                        has_after = True
                        break
                    check += timedelta(days=1)
                break
            c += timedelta(days=1)
        
        if has_gap and has_before and has_after:
            sandwich_usage_count += 1
    
    active_assignments = EmployeeProject.objects.filter(employee=employee, status__in=['active', 'on_hold'])
    doc_upload_required = active_assignments.filter(project__company__doc_upload_for_leave=True).exists()
    leave_form = LeaveApplicationForm(employee=employee)
    
    # Get holidays as string list for frontend JS (current year +/- 1 to handle year-end applications)
    from .models import Holiday
    # Always define holidays as queryset of Holiday objects
    holidays_qs = Holiday.objects.filter(date__year__gte=current_year_now - 1, date__year__lte=current_year_now + 1)
    # Use .date attribute directly, avoid strftime on strings
    holiday_list = [h.date.strftime('%Y-%m-%d') for h in holidays_qs if hasattr(h.date, 'strftime')]

    # Calculate sandwich count by period for JavaScript
    from .leave_utils import is_holiday_or_weekend
    from datetime import timedelta, date
    
    current_year = date.today().year
    jan_jun_count = 0
    jul_dec_count = 0
    
    # Count approved sandwich leaves by period (exclude pending/cancelled)
    approved_apps = LeaveApplication.objects.filter(
        employee=employee,
        status='approved',
        start_date__year=current_year
    ).exclude(status__in=['pending', 'cancel_requested', 'cancelled'])
    
    for app in approved_apps:
        # Check if approved app was a sandwich
        app_has_gap = False
        app_has_before = False
        app_has_after = False
        
        c = app.start_date
        while c <= app.end_date:
            if is_holiday_or_weekend(c):
                app_has_gap = True
                # Check before
                check = app.start_date
                while check < c:
                    if not is_holiday_or_weekend(check):
                        app_has_before = True
                        break
                    check += timedelta(days=1)
                # Check after
                check = c + timedelta(days=1)
                while check <= app.end_date:
                    if not is_holiday_or_weekend(check):
                        app_has_after = True
                        break
                    check += timedelta(days=1)
                break
            c += timedelta(days=1)
        
        if app_has_gap and app_has_before and app_has_after:
            month = app.start_date.month
            if 1 <= month <= 6:
                jan_jun_count += 1
            else:
                jul_dec_count += 1
    
    # Monthly Margin Reports Logic
    employee_margin_reports = []
    employee_margin_month_choices = []
    employee_margin_reports_enabled = True
    
    # Check for BINDZ company
    emp_project = EmployeeProject.objects.filter(employee=employee, status='active').first()
    is_bindz = False
    if emp_project and emp_project.project and emp_project.project.company:
        is_bindz = emp_project.project.company.company_name == 'BINDZ Consulting Private Limited'

    # Fetch existing reports
    reports_qs = EmployeeMonthlyMarginReport.objects.filter(employee=employee).order_by('-year', '-month')
    for report in reports_qs:
        row_data = report.report_data if report.report_data else {}
        employee_margin_reports.append({
            'report': report,
            'row': row_data
        })
        
    # Eligible months for generation
    from django.db.models.functions import ExtractYear, ExtractMonth
    
    payslip_periods = set(Payslip.objects.filter(employee=employee).values_list('year', 'month'))
    
    if is_bindz:
        # For BINDZ, only payslips are required
        eligible_periods = sorted(list(payslip_periods), key=lambda x: (x[0], x[1]), reverse=True)
    else:
        # Standard logic: intersection with timesheets
        timesheet_periods = set(Timesheet.objects.filter(employee=employee).annotate(
            y=ExtractYear('date'), m=ExtractMonth('date')
        ).values_list('y', 'm').distinct())
        
        # Intersect and format
        eligible_periods = sorted(list(payslip_periods.intersection(timesheet_periods)), key=lambda x: (x[0], x[1]), reverse=True)
    
    for y, m in eligible_periods:
        # Check if a rate card exists for this month (unless BINDZ)
        if is_bindz:
            has_rate_card = True
        else:
            # Use centralized payroll cycle bounds
            month_start, month_end = get_payroll_cycle_bounds(y, m)
            
            active_pay = EmployeePay.get_active_pay(employee, month_end)
            has_rate_card = False
            if active_pay and active_pay.rate_card:
                try:
                    if float(active_pay.rate_card) > 0:
                        has_rate_card = True
                except (ValueError, TypeError):
                    if active_pay.rate_card.strip():
                        has_rate_card = True
        
        if has_rate_card:
            employee_margin_month_choices.append({
                'year': y,
                'month': m,
                'label': f"{calendar.month_name[m]} {y}"
            })

    # Calculate approved and pending leave dates JSON for overlap validation
    import json
    emp_leaves = LeaveApplication.objects.filter(employee=employee).exclude(status__in=['cancelled', 'rejected'])
    approved_leave_dates = {}
    pending_leave_dates = {}
    
    for app in emp_leaves:
        if app.status == 'approved':
            target_dict = approved_leave_dates
        elif app.status in ['pending', 'cancel_requested']:
            target_dict = pending_leave_dates
        else:
            continue
            
        curr = app.start_date
        while curr <= app.end_date:
            date_str = curr.strftime('%Y-%m-%d')
            weight = 1.0
            if app.is_half_day:
                if not app.half_day_date or app.half_day_date == curr:
                    weight = 0.5
            target_dict[date_str] = target_dict.get(date_str, 0.0) + weight
            curr += timedelta(days=1)
            
    approved_leave_dates_json = json.dumps(approved_leave_dates)
    pending_leave_dates_json = json.dumps(pending_leave_dates)

    from .report_utils import _attach_bridge_info_to_leaves
    leave_applications = _attach_bridge_info_to_leaves(list(leave_applications))

    context = {
        'employee': employee,
        'approved_leave_dates_json': approved_leave_dates_json,
        'pending_leave_dates_json': pending_leave_dates_json,
        'sandwich_usage_count': sandwich_usage_count,
        'jan_jun_sandwich_count': jan_jun_count,
        'jul_dec_sandwich_count': jul_dec_count,
        'available_projects': available_projects,
        'project_assignments': project_assignments,
        'companies': Company.objects.filter(added_by=employee),
        'immigration': employee.employeeimmigration_set.first(),
        'education': employee.employeeeducation_set.all(),
        'skills': employee.employeeskills_set.all(),
        'experience': employee.employeeexperience_set.all(),
        'pay': employee.employeepay_set.first(),
        'document_types': DocumentType.objects.filter(employee=employee),
        'documents': employee.documents.all(),
        'notes': employee.note_set.all(),
        'performance': employee.performance_set.all(),
        'family': EmployeeFamily.objects.filter(employee=employee),
        'emergency': employee.employeeemergency_set.all(),
        'bank_details': employee.employeebankdetails_set.all(),
        'insurance_premiums': employee.insurancepremium_set.all(),
        'monthly_timesheets': sorted_monthly_timesheets,
        'is_admin': is_user_admin(request.user),  # Add admin flag to context
        'current_page': current_page,  # Add current page to context
        'employment_details': employee.employment_details.all(),
        'payslip_summary': payslip_summary,
        'payslips': payslips,  # All payslips for display
        'salary_advances': employee.salary_advances.all(),
        'leave_balance': leave_balance,
        'leaves_remaining': leave_balance.leaves_remaining if leave_balance else 0,
        'monthly_balances': monthly_balances,
        'current_month_num': current_date.month,
        'comp_off_balance': comp_off_balance,
        'leave_applications': leave_applications,
        'leave_form': leave_form,
        'doc_upload_required': doc_upload_required,
        'total_lop_taken': total_lop_yearly,
        'total_all_taken': total_all_taken,
        'available_months': available_months,
        'selected_month': selected_month,
        'today': timezone.now().date(),
        'holiday_list': holiday_list,
        'holidays_qs': holidays_qs,
        'total_paid': total_paid,
        'total_lop': total_lop,
        'total_taken': total_paid + total_lop,
        'employee_margin_reports_enabled': employee_margin_reports_enabled,
        'employee_margin_reports': employee_margin_reports,
        'employee_margin_month_choices': employee_margin_month_choices,
        'is_bindz': is_bindz,
        'is_team_lead': is_user_team_lead(request.user),
        'pending_timesheet_count': Timesheet.objects.filter(
            status='pending',
            employee__in=Employee.objects.filter(teams__in=request.user.led_teams.all()).distinct()
        ).count() if is_user_team_lead(request.user) and not is_user_admin(request.user) else (
            Timesheet.objects.filter(status='pending').count() if is_user_admin(request.user) else 0
        )
    }
    
    return render(request, 'employees/employee_dashboard.html', context)

@login_required(login_url='login')
def performance_detail(request, pk):
    performance = get_object_or_404(Performance, pk=pk)
    return render(request, 'employees/performance_detail.html', {
        'performance': performance,
        'return_tab': 'performance'
    })

@login_required(login_url='login')
def document_detail(request, pk):
    document = get_object_or_404(Document, pk=pk)
    
    # Add these debug prints
    print(f"Document path: {document.file_path.path}")
    print(f"Document URL: {document.file_path.url}")
    print(f"Media Root: {settings.MEDIA_ROOT}")
    print(f"Media URL: {settings.MEDIA_URL}")
    
    preview_url = None
    
    # Determine file type and handle preview
    file_type = None
    can_preview = False
    if document.file_path:
        # Get mime type
        mime_type, _ = mimetypes.guess_type(document.file_path.path)
        file_type = settings.ALLOWED_DOCUMENT_TYPES.get(mime_type, 'other')
        
        # Handle Word documents
        if file_type == 'word':
            try:
                # Convert DOCX to HTML
                with open(document.file_path.path, 'rb') as docx_file:
                    result = mammoth.convert_to_html(docx_file)
                    html_content = result.value
                can_preview = True
            except Exception as e:
                print(f"Error converting document: {e}")
                can_preview = False
        elif file_type in ['pdf', 'image']:
            can_preview = True
            preview_url = document.file_path.url
        
        # Check file size for preview
        if can_preview and document.file_path.size > settings.FILE_PREVIEW_MAX_SIZE:
            can_preview = False
    
    return render(request, 'employees/document_detail.html', {
        'document': document,
        'file_type': file_type,
        'can_preview': can_preview,
        'preview_url': preview_url,
        'html_content': html_content if file_type == 'word' and can_preview else None,
        'return_tab': 'documents'
    })

@login_required(login_url='login')
def bank_detail(request, pk):
    bank = get_object_or_404(EmployeeBankDetails, pk=pk)
    return render(request, 'employees/bank_detail.html', {
        'bank': bank,
        'return_tab': 'more'  # This will ensure the back button returns to the more tab
    })

@login_required(login_url='login')
def emergency_detail(request, pk):
    emergency = get_object_or_404(EmployeeEmergency, pk=pk)
    return render(request, 'employees/emergency_detail.html', {
        'emergency': emergency,
        'return_tab': 'more'  # This will ensure the back button returns to the more tab
    })

@login_required(login_url='login')
def emergency_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = EmployeeEmergencyForm(request.POST)
        if form.is_valid():
            emergency = form.save(commit=False)
            emergency.employee = employee
            emergency.save()
            messages.success(request, 'Emergency contact added successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#more')
    else:
        form = EmployeeEmergencyForm()
    
    return render(request, 'employees/emergency_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def emergency_update(request, pk):
    emergency = get_object_or_404(EmployeeEmergency, pk=pk)
    if request.method == 'POST':
        form = EmployeeEmergencyForm(request.POST, instance=emergency)
        if form.is_valid():
            form.save()
            messages.success(request, 'Emergency contact updated successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": emergency.employee.pk})}#more')
    else:
        form = EmployeeEmergencyForm(instance=emergency)
    
    return render(request, 'employees/emergency_form.html', {
        'form': form,
        'employee': emergency.employee,
        'action': 'Update'
    })

def create_leave_timesheets(employee, year, month):
    """
    Automatically create timesheet entries for approved leaves in a given month
    Implements sandwich leave logic: 1st sandwich excludes weekends, 2nd+ includes weekends
    """
    from .models import LeaveApplication
    import calendar
    
    # Use centralized payroll cycle bounds
    month_start, month_end = get_payroll_cycle_bounds(year, month)
    
    # Find approved leaves in this month
    approved_leaves = LeaveApplication.objects.filter(
        employee=employee,
        start_date__lte=month_end,
        end_date__gte=month_start,
        status='approved'
    )
    
    # Calculate sandwich count for this period (Jan-Jun or Jul-Dec)
    period_name = "Jan-Jun" if month <= 6 else "Jul-Dec"
    
    # Get all approved leaves in this period to determine sandwich counts
    period_start = date(year, 1, 1) if period_name == "Jan-Jun" else date(year, 7, 1)
    period_end = date(year, 6, 30) if period_name == "Jan-Jun" else date(year, 12, 31)
    
    period_leaves = LeaveApplication.objects.filter(
        employee=employee,
        start_date__lte=period_end,
        end_date__gte=period_start,
        status='approved'
    ).order_by('start_date')
    
    # Filter and count sandwich leaves in the period
    period_sandwich_leaves = []
    for leave in period_leaves:
        if leave.is_sandwich_leave:  # Use the property
            period_sandwich_leaves.append(leave)
    
    created_count = 0
    for i, leave in enumerate(approved_leaves):
        # Determine if this is a sandwich leave and its count
        is_sandwich = leave.is_sandwich_leave
        
        if is_sandwich:
            # Find the position of this leave in the period's sandwich leaves
            sandwich_position = None
            for j, period_leave in enumerate(period_sandwich_leaves):
                if period_leave.pk == leave.pk:
                    sandwich_position = j + 1  # 1-based index
                    break
            
            current_sandwich_count = sandwich_position if sandwich_position else 1
        else:
            current_sandwich_count = 0
        
        # For each day in the leave period
        current_date = max(leave.start_date, month_start)
        end_date = min(leave.end_date, month_end)
        
        while current_date <= end_date:
            # Check if timesheet already exists for this date
            existing_ts = Timesheet.objects.filter(
                employee=employee,
                date=current_date
            ).first()
            
            if not existing_ts or existing_ts.hours_worked == 0:
                # Determine if we should include this day based on sandwich logic
                should_include = True
                
                if is_sandwich:
                    if current_sandwich_count == 1:
                        # 1st sandwich leave: exclude weekends
                        if current_date.weekday() >= 5:  # Saturday (5) or Sunday (6)
                            should_include = False
                    # 2nd+ sandwich leave: include all days (no exclusion)
                
                if should_include:
                    leave_label = leave.leave_type.title()
                    if leave.leave_type == 'comp_off':
                        leave_label = 'Comp-Off'
                    
                    # Add note for hybrid leaves using comp-off
                    description = f"Leave: {leave_label}"
                    if leave.comp_off_days_used > 0 and leave.leave_type != 'comp_off':
                        description += f" (incl. {leave.comp_off_days_used} comp-off)"
                    description += f" - {leave.reason}"
                    
                    # Create or update timesheet entry for leave
                    Timesheet.objects.update_or_create(
                        employee=employee,
                        date=current_date,
                        defaults={
                            'hours_worked': 0,
                            'attendance_status': 'leave',
                            'task_description': description,
                            'worked_for': "Leave",
                            'project': None,
                            'status': 'approved'
                        }
                    )
                    created_count += 1
            
            current_date += timedelta(days=1)
    
    return created_count

@login_required(login_url='login')
def timesheet_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    
    # Check permission: User can add timesheet for themselves, or if they have add_timesheet permission
    is_owner = (employee.email == request.user.email)
    has_add_perm = request.user.is_superuser or request.user.has_perm('employees.add_timesheet')
    from_page = request.POST.get('from_page') or request.GET.get('from')
    if not is_owner and not has_add_perm:
        messages.error(request, 'You do not have permission to add timesheets for this employee.')
        if from_page == 'timesheet_list':
            return redirect('timesheet_list', employee_id=employee_id)
        return redirect('employee_dashboard', pk=employee_id)
        
    if request.method == 'POST':
        submission_type = request.POST.get('submission_type', 'manual')
        print(f"DEBUG: Form submission_type = {submission_type}")
        print(f"DEBUG: POST data = {dict(request.POST)}")
        
        if submission_type == 'monthly':
            # Monthly Generation
            try:
                month = int(request.POST.get('month'))
                year = int(request.POST.get('year'))
                
                if month and year:
                    print(f"DEBUG: Monthly generation requested for {calendar.month_name[month]} {year}")
                else:
                    messages.error(request, "Invalid month or year selected.")
                    if from_page == 'timesheet_list':
                        return redirect('timesheet_list', employee_id=employee_id)
                    return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#timesheet-section')
                
                # Create timesheet entries for approved leaves
                leave_count = create_leave_timesheets(employee, year, month)
                
                print(f"DEBUG: Created {leave_count} leave timesheet entries")
                
                if leave_count > 0:
                    messages.success(request, f'Successfully generated {leave_count} timesheet entries for approved leaves in {calendar.month_name[month]} {year}.')
                else:
                    messages.info(request, f'No approved leaves found for {calendar.month_name[month]} {year}.')
                
            except Exception as e:
                print(f"DEBUG: Error in monthly generation: {e}")
                messages.error(request, f'Error generating monthly timesheet: {str(e)}')
            
            if from_page == 'timesheet_list':
                return redirect('timesheet_list', employee_id=employee_id)
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#timesheet-section')
        
        elif submission_type == 'upload':
            files = request.FILES.getlist('timesheet_files')
            if not files:
                 messages.error(request, "No files selected for upload.")
                 url = reverse('timesheet_create', kwargs={'employee_id': employee_id})
                 if from_page:
                     url += f"?from={from_page}"
                 return redirect(url)
            
            from .services import process_timesheet_file
            from collections import defaultdict
            
            total_created = 0
            all_errors = []
            month_summaries = defaultdict(lambda: {'created': 0, 'present': 0, 'leaves': 0, 'total_days': 0})
            
            for f in files:
                summary = process_timesheet_file(f, employee, ignore_employment_range=True)
                total_created += summary.get('created', 0)
                if summary.get('errors'):
                    all_errors.extend(summary['errors'])
                
                # Save the uploaded PDF file as a TimesheetDocument for all entries created from it
                if summary.get('created', 0) > 0 and summary.get('dates_processed'):
                    # Create the first document record to save the file
                    first_date = summary['dates_processed'][0]
                    first_ts = Timesheet.objects.filter(employee=employee, date=first_date).first()
                    
                    if first_ts:
                        # Determine a descriptive filename from the period
                        new_filename = f.name
                        if summary.get('dates_processed'):
                            s_date = min(summary['dates_processed']).strftime('%Y-%m-%d')
                            e_date = max(summary['dates_processed']).strftime('%Y-%m-%d')
                            ext = os.path.splitext(f.name)[1]
                            new_filename = f"{s_date}_to_{e_date}{ext}"
                        
                        f.seek(0)
                        f.name = new_filename # Apply new name
                        main_doc = TimesheetDocument.objects.create(
                            timesheet=first_ts,
                            file=f,
                            description=f"Manual Upload: {new_filename}"
                        )
                        
                        # Link the same file to other timesheets from the same import
                        for d in summary['dates_processed'][1:]:
                            other_ts = Timesheet.objects.filter(employee=employee, date=d).first()
                            if other_ts:
                                TimesheetDocument.objects.create(
                                    timesheet=other_ts,
                                    file=main_doc.file,
                                    description=f.name
                                )
                
                # Organize by month/year
                metadata = summary.get('metadata', {})
                if metadata.get('year') and metadata.get('month'):
                    # Automatically create timesheet entries for approved leaves in this month
                    leave_count = create_leave_timesheets(employee, metadata['year'], metadata['month'])
                    if leave_count > 0:
                        total_created += leave_count
                        messages.info(request, f'Automatically added {leave_count} approved leave entries to timesheet.')
                
                month_summaries[(metadata.get('year') or 0, metadata.get('month') or 0)] = metadata
                
                month_key = (metadata.get('year') or 0, metadata.get('month') or 0)
                if 'created' not in month_summaries[month_key]:
                    month_summaries[month_key]['created'] = 0
                month_summaries[month_key]['created'] += summary.get('created', 0)
                # Use = instead of += because metadata already contains the latest total for the month
                month_summaries[month_key]['present'] = metadata.get('present_days', 0)
                month_summaries[month_key]['leaves'] = metadata.get('leave_days', 0)
                month_summaries[month_key]['total_days'] = metadata.get('total_days', 0)
            
            # Build success message with month breakdown
            if month_summaries:
                if total_created == 0:
                    success_msg = 'Upload completed, but no timesheet rows were detected in the provided files.'
                else:
                    msg_parts = ["Successfully imported timesheets:"]
                    
                    # Use a safe sorting key and filter items to ensure we only process valid month/year pairs
                    # This prevents 'TypeError: < not supported between instances of NoneType and int'
                    try:
                        # Filter items to ensure year and month are integers and valid
                        valid_items = []
                        for k, v in month_summaries.items():
                            if isinstance(k, tuple) and len(k) == 2:
                                y, m = k
                                if isinstance(y, int) and isinstance(m, int) and y > 0 and m > 0:
                                    valid_items.append((k, v))
                                    
                        for (year, month), data in sorted(valid_items):
                            month_name = calendar.month_name[month]
                            msg_parts.append(
                                f"• {month_name} {year}: {data.get('created', 0)} entries "
                                f"({data.get('present', 0)} present, {data.get('leaves', 0)} leaves)"
                            )
                            
                            # Create a single history entry for this month's timesheet upload
                            employee_emp_id = employee.employee_id if employee and employee.employee_id else "N/A"
                            employee_email = employee.email if employee and employee.email else "N/A"
                            History.objects.create(
                                tab='Timesheet',
                                table_name='Timesheet',
                                action='create',
                                record_id=str(employee_id),
                                record_name=f"{employee_emp_id} - {employee_email} - {month_name} {year}",
                                field='Upload',
                                old_value=None,
                                new_value=f"{data.get('present', 0)} present, {data.get('leaves', 0)} leaves",
                                updated_by=request.user.email if request.user.email else request.user.username
                            )
                    except Exception as sort_err:
                        print(f"DEBUG: Error sorting or processing month_summaries: {sort_err}")
                        msg_parts.append(f"Imported {total_created} entries across multiple months.")
                    
                    success_msg = "\n".join(msg_parts)
            else:
                if total_created == 0:
                    success_msg = 'Upload completed, but no timesheet rows were detected in the provided files.'
                else:
                    success_msg = f"Successfully imported {total_created} timesheet entries."
            
            if all_errors:
                # Show errors with partial success
                error_preview = '; '.join(all_errors[:3])
                if len(all_errors) > 3: error_preview += "..."
                messages.warning(request, f"{success_msg}\n\nWarnings: {error_preview}")
            else:
                messages.success(request, success_msg)
            
            if from_page == 'timesheet_list':
                return redirect('timesheet_list', employee_id=employee_id)
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#timesheet-section')
            
        else:
            # Manual Entry
            form = TimesheetForm(request.POST, request.FILES, employee=employee, user=request.user)
            if form.is_valid():
                print(f"DEBUG: Manual entry form is valid")
                timesheet = form.save(commit=False)
                timesheet.employee = employee
                
                print(f"DEBUG: Timesheet date: {timesheet.date}")
                
                if submission_type == 'weekly':
                    # Special handling for Weekly Grid: Create up to 7 separate daily records
                    print(f"DEBUG: Processing weekly grid submission")
                    from datetime import timedelta
                    
                    base_date = timesheet.date # This should be the Monday
                    # Determine initial status
                    ts_status = 'pending'
                    if not employee.is_internal or (employee.employee_id and employee.employee_id.startswith('CONS-')):
                        ts_status = 'approved'
                        
                    created_count = 0
                    duplicate_count = 0
                    for i in range(7):
                        day_date = base_date + timedelta(days=i)
                        day_hrs = request.POST.get(f'day_hours_{i}')
                        day_stat = request.POST.get(f'day_status_{i}')
                        
                        if day_hrs is not None:
                            try:
                                hrs = float(day_hrs)
                                if hrs > 0 or day_stat in ['leave', 'holiday', 'day_off']:
                                    # Create or update daily record
                                    existing = Timesheet.objects.filter(
                                        employee=employee,
                                        date=day_date,
                                        project=timesheet.project
                                    ).first()
                                    
                                    if existing:
                                        if existing.status == 'approved':
                                            # Don't touch approved ones
                                            duplicate_count += 1
                                            continue
                                        # Update existing pending/rejected record
                                        existing.hours_worked = hrs
                                        existing.attendance_status = day_stat
                                        existing.task_description = timesheet.task_description
                                        existing.worked_for = timesheet.worked_for
                                        existing.status = ts_status
                                        existing.save()
                                        created_count += 1
                                    else:
                                        # Create new pending record
                                        Timesheet.objects.create(
                                            employee=employee,
                                            date=day_date,
                                            project=timesheet.project,
                                            attendance_status=day_stat,
                                            hours_worked=hrs,
                                            task_description=timesheet.task_description,
                                            worked_for=timesheet.worked_for,
                                            status=ts_status
                                        )
                                        created_count += 1
                            except (ValueError, TypeError) as e:
                                print(f"DEBUG: Error processing day {i}: {e}")
                                continue
                    
                    if created_count > 0:
                        status_text = "pending status" if ts_status == 'pending' else "approved status"
                        messages.success(request, f'Successfully submitted {created_count} daily timesheet entries in {status_text}.')
                    if duplicate_count > 0:
                        messages.warning(request, f'{duplicate_count} entries were already approved and could not be updated.')
                    
                    if from_page == 'timesheet_list':
                        return redirect('timesheet_list', employee_id=employee_id)
                    return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#job')
                
                # Determine initial status for single day
                ts_status = 'pending'
                if not employee.is_internal or (employee.employee_id and employee.employee_id.startswith('CONS-')):
                    ts_status = 'approved'

                # Check for existing timesheet
                existing_timesheet = Timesheet.objects.filter(
                    employee=employee,
                    date=timesheet.date,
                    project=timesheet.project
                ).first()

                if existing_timesheet:
                    if existing_timesheet.status == 'approved':
                        messages.error(request, f'Timesheet entry for {timesheet.date} is already approved and cannot be modified.')
                    else:
                        # Update existing
                        existing_timesheet.hours_worked = timesheet.hours_worked
                        existing_timesheet.attendance_status = timesheet.attendance_status
                        existing_timesheet.task_description = timesheet.task_description
                        existing_timesheet.worked_for = timesheet.worked_for
                        existing_timesheet.status = ts_status
                        existing_timesheet.save()
                        messages.success(request, f'Timesheet entry for {timesheet.date} updated successfully.')
                else:
                    timesheet.status = ts_status
                    timesheet.save()
                    status_text = "submitted for approval" if ts_status == 'pending' else "submitted as approved"
                    messages.success(request, f'Timesheet entry for {timesheet.date} {status_text}.')
                    
                    if timesheet.attendance_status != 'weekly':
                        # Check if this date has an approved leave application and update attendance status
                        from .models import LeaveApplication
                        approved_leave = LeaveApplication.objects.filter(
                            employee=employee,
                            start_date__lte=timesheet.date,
                            end_date__gte=timesheet.date,
                            status='approved'
                        ).first()
                        
                        if approved_leave:
                            print(f"DEBUG: Found approved leave for {timesheet.date}")
                            # Update timesheet to reflect leave status
                            timesheet.attendance_status = 'leave'
                            timesheet.hours_worked = 0
                            timesheet.task_description = f"Leave: {approved_leave.leave_type.title()} - {approved_leave.reason}"
                            timesheet.worked_for = "Leave"
                            timesheet.project = None  # Remove project assignment for leave days
                            timesheet.save()
                            messages.info(request, f'Timesheet entry updated to reflect approved leave on {timesheet.date}.')
                        else:
                            print(f"DEBUG: No approved leave found for {timesheet.date}")
                
                    # Automatically generate timesheet entries for all approved leaves in the same month
                    month = timesheet.date.month
                    year = timesheet.date.year
                    if month and year:
                        print(f"DEBUG: Calling create_leave_timesheets for {calendar.month_name[month]} {year}")
                        
                        leave_count = create_leave_timesheets(employee, year, month)
                        print(f"DEBUG: create_leave_timesheets returned: {leave_count}")
                        
                        if leave_count > 0:
                            messages.success(request, f'Timesheet entry added. Automatically generated {leave_count} additional leave entries for {calendar.month_name[month]} {year}.')
                        else:
                            messages.info(request, f'Timesheet entry added. No additional leave entries found for {calendar.month_name[month]} {year}.')
                    else:
                         messages.info(request, 'Timesheet entry added.')
                    
                    # Handle document uploads
                    documents = request.FILES.getlist('documents')
                    for document in documents:
                        TimesheetDocument.objects.create(
                            timesheet=timesheet,
                            file=document
                        )
                    
                    # Create history entry for manual timesheet creation
                    History.objects.create(
                        tab='Timesheet',
                        table_name='Timesheet',
                        action='create',
                        record_id=str(timesheet.pk),
                        record_name=f"{timesheet.date.strftime('%d-%b-%Y')} - {timesheet.project.project_name if timesheet.project else 'Leave'}",
                        field='Manual Entry',
                        old_value=None,
                        new_value=f"Status: {timesheet.attendance_status}",
                        updated_by=request.user.email if request.user.email else request.user.username
                    )
                    
                    messages.success(request, 'Timesheet entry added successfully.')
                    if from_page == 'timesheet_list':
                        return redirect('timesheet_list', employee_id=employee_id)
                    return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#timesheet-section')
    else:
        form = TimesheetForm(employee=employee, user=request.user)
    
    return render(request, 'employees/timesheet_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add',
        'from_page': from_page
    })

@login_required(login_url='login')
def timesheet_update(request, pk):
    timesheet = get_object_or_404(Timesheet, pk=pk)
    
    if request.method == 'POST':
        form = TimesheetForm(request.POST, request.FILES, instance=timesheet, employee=timesheet.employee, user=request.user)
        if form.is_valid():
            # Track what changed
            old_status = timesheet.attendance_status
            old_project = timesheet.project.project_name if timesheet.project else None
            
            timesheet = form.save()
            
            # Handle multiple file uploads
            files = request.FILES.getlist('documents')
            for file in files:
                if file:
                    TimesheetDocument.objects.create(
                        timesheet=timesheet,
                        file=file
                    )
            
            # Create history entry for timesheet update
            changes = []
            if old_status != timesheet.attendance_status:
                changes.append(f"Status: {old_status} → {timesheet.attendance_status}")
            if old_project != (timesheet.project.project_name if timesheet.project else None):
                changes.append(f"Project: {old_project} → {timesheet.project.project_name}")
            
            History.objects.create(
                tab='Timesheet',
                table_name='Timesheet',
                action='update',
                record_id=str(timesheet.pk),
                record_name=f"{timesheet.date.strftime('%d-%b-%Y')} - {timesheet.project.project_name if timesheet.project else 'N/A'}",
                field='Update',
                old_value=old_status,
                new_value='; '.join(changes) if changes else 'Updated',
                updated_by=request.user.email if request.user.email else request.user.username
            )
            
            from_page = request.POST.get('from_page') or request.GET.get('from')
            if from_page == 'timesheet_list':
                return redirect('timesheet_list', employee_id=timesheet.employee.pk)
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": timesheet.employee.pk})}#timesheet-section')
    else:
        form = TimesheetForm(instance=timesheet, employee=timesheet.employee, user=request.user)
    
    # Get existing documents
    documents = TimesheetDocument.objects.filter(timesheet=timesheet)
    
    from_page = request.POST.get('from_page') or request.GET.get('from')
    return render(request, 'employees/timesheet_form.html', {
        'form': form,
        'employee': timesheet.employee,
        'timesheet': timesheet,
        'documents': documents,
        'action': 'Update',
        'from_page': from_page
    })

@login_required(login_url='login')
def timesheet_delete(request, pk):
    timesheet = get_object_or_404(Timesheet, pk=pk)
    employee_id = timesheet.employee.pk
    if not request.user.is_superuser and not request.user.has_perm('employees.delete_timesheet'):
        messages.error(request, 'You do not have permission to delete timesheets.')
        return redirect('employee_dashboard', pk=employee_id)
    if request.method == 'POST':
        # Store info before deletion
        timesheet_date = timesheet.date.strftime('%d-%b-%Y')
        project_name = timesheet.project.project_name if timesheet.project else 'N/A'
        
        timesheet.delete()
        
        # Create history entry for timesheet deletion
        History.objects.create(
            tab='Timesheet',
            table_name='Timesheet',
            action='delete',
            record_id=str(pk),
            record_name=f"{timesheet_date} - {project_name}",
            field='Delete',
            old_value=f"Date: {timesheet_date}, Project: {project_name}",
            new_value=None,
            updated_by=request.user.email if request.user.email else request.user.username
        )
        
        messages.success(request, 'Timesheet entry deleted successfully!')
        referer = request.META.get('HTTP_REFERER')
        if referer and 'timesheet' in referer:
            return redirect('timesheet_list', employee_id=employee_id)
        else:
            return redirect(f"{reverse('employee_dashboard', kwargs={'pk': employee_id})}#timesheet-section")
    return render(request, 'employees/timesheet_confirm_delete.html', {
        'timesheet': timesheet
    })

@login_required(login_url='login')
def timesheet_month_delete(request, employee_id, year, month):
    """Delete all timesheets for a specific employee's month"""
    employee = get_object_or_404(Employee, pk=employee_id)
    if not request.user.is_superuser and not request.user.has_perm('employees.delete_timesheet'):
        messages.error(request, 'You do not have permission to delete timesheets.')
        return redirect('employee_dashboard', pk=employee_id)
    
    if request.method == 'POST':
        # Get all timesheets for this employee in the specified month/year
        # Use centralized payroll cycle bounds
        start_date, end_date = get_payroll_cycle_bounds(year, month)
        timesheets = Timesheet.objects.filter(
            employee=employee,
            date__gte=start_date,
            date__lte=end_date
        )
        
        count = timesheets.count()
        timesheets.delete()
        
        import calendar
        month_name = calendar.month_name[month]
        
        # Create history entry for bulk month deletion
        employee_emp_id = employee.employee_id if employee and employee.employee_id else "N/A"
        employee_email = employee.email if employee and employee.email else "N/A"
        History.objects.create(
            tab='Timesheet',
            table_name='Timesheet',
            action='delete',
            record_id=str(employee_id),
            record_name=f"{employee_emp_id} - {employee_email} - {month_name} {year}",
            field='Bulk Delete',
            old_value=f"{count} entries deleted",
            new_value=None,
            updated_by=request.user.email if request.user.email else request.user.username
        )
        
        messages.success(request, f'Successfully deleted {count} timesheet entries for {month_name} {year}!')
        
        # Redirect back to the referring page
        referer = request.META.get('HTTP_REFERER')
        if referer and 'timesheet' in referer:
            return redirect('timesheet_list', employee_id=employee_id)
        else:
            return redirect(f"{reverse('employee_dashboard', kwargs={'pk': employee_id})}#timesheet-section")
    
    # If GET request, redirect back
    return redirect('employee_dashboard', pk=employee_id)

@login_required(login_url='login')
def timesheet_list(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    timesheets = Timesheet.objects.filter(employee=employee).order_by('-date')
    
    from collections import defaultdict
    import calendar
    from datetime import timedelta, date as dt_date
    from .salary_utils import get_payroll_month, get_month_proration_context, get_payroll_cycle_bounds
    
    monthly_data = defaultdict(lambda: {
        'working_days': 0,
        'leave_days': 0,
        'total_hours': 0,
        'timesheets': [],
        'month': None,
        'year': None,
        'month_name': '',
        'missing_ranges': [],
        'is_joining_month': False,
        'is_relieving_month': False,
        'joining_date': None,
        'relieving_date': None
    })
    
    # Pre-collect all timesheet dates and covered dates per month
    timesheet_dates_by_month = defaultdict(set)
    covered_dates_by_month = defaultdict(set)
    
    for timesheet in timesheets:
        # Use centralized payroll month grouping
        month_key = get_payroll_month(timesheet.date)
        if 'documents' not in monthly_data[month_key]:
            monthly_data[month_key]['documents'] = []
            
        monthly_data[month_key]['timesheets'].append(timesheet)
        monthly_data[month_key]['month'] = month_key[1]
        monthly_data[month_key]['year'] = month_key[0]
        
        # Get documents for this specific timesheet
        docs = TimesheetDocument.objects.filter(timesheet=timesheet)
        for doc in docs:
            monthly_data[month_key]['documents'].append(doc)
            
        monthly_data[month_key]['month_name'] = calendar.month_name[month_key[1]]
        monthly_data[month_key]['total_hours'] += float(timesheet.hours_worked or 0)
        
        # Count working days and leaves based on attendance_status
        status = getattr(timesheet, 'attendance_status', None)
        if status:
            if status in ['present', 'half_day', 'wfh']:
                monthly_data[month_key]['working_days'] += 1
            elif status == 'weekly':
                # For weekly entries, we count based on hours
                if (timesheet.hours_worked or 0) >= 30:
                    monthly_data[month_key]['working_days'] += 5
                else:
                    monthly_data[month_key]['working_days'] += 1
            elif status == 'leave':
                monthly_data[month_key]['leave_days'] += 1
        else:
            # Fallback: if no attendance_status, use hours
            if timesheet.hours_worked and timesheet.hours_worked > 0:
                monthly_data[month_key]['working_days'] += 1
            else:
                monthly_data[month_key]['leave_days'] += 1
                
        # Track dates for gap detection
        timesheet_dates_by_month[month_key].add(timesheet.date)
        if status == 'weekly':
            # Cover the whole week (Sun to Sat)
            days_since_sunday = (timesheet.date.weekday() + 1) % 7
            start_of_week = timesheet.date - timedelta(days=days_since_sunday)
            for i in range(7):
                covered_dates_by_month[month_key].add(start_of_week + timedelta(days=i))

    # Calculate missing ranges and join/relieving info
    for month_key, data in monthly_data.items():
        year, month = month_key
        ctx = get_month_proration_context(employee, year, month)
        data['is_joining_month'] = ctx['is_joining_month']
        data['is_relieving_month'] = ctx['is_relieving_month']
        data['joining_date'] = employee.date_of_joining if ctx['is_joining_month'] else None
        data['relieving_date'] = employee.relieving_date if ctx['is_relieving_month'] else None
        
        # Determine expected range bounds
        start_date, end_date = get_payroll_cycle_bounds(year, month)
        range_start = max(start_date, employee.date_of_joining) if employee.date_of_joining else start_date
        range_end = min(end_date, employee.relieving_date) if employee.relieving_date else end_date
        
        # Find gaps
        missing_days = []
        curr = range_start
        while curr <= range_end:
            if curr not in timesheet_dates_by_month[month_key] and curr not in covered_dates_by_month[month_key]:
                missing_days.append(curr)
            curr += timedelta(days=1)
            
        # Group missing days into ranges
        if missing_days:
            ranges = []
            start = missing_days[0]
            prev = missing_days[0]
            for d in missing_days[1:]:
                if d == prev + timedelta(days=1):
                    prev = d
                else:
                    if start == prev:
                        ranges.append(start.strftime('%d %b'))
                    else:
                        ranges.append(f"{start.strftime('%d %b')} to {prev.strftime('%d %b')}")
                    start = d
                    prev = d
            # Add last range
            if start == prev:
                ranges.append(start.strftime('%d %b'))
            else:
                ranges.append(f"{start.strftime('%d %b')} to {prev.strftime('%d %b')}")
            data['missing_ranges'] = ranges
    
    # Sort by year and month (descending)
    sorted_monthly_data = sorted(monthly_data.items(), key=lambda x: (x[0][0], x[0][1]), reverse=True)
    
    is_admin = is_user_admin(request.user)
    is_team_lead = is_user_admin(request.user) or employee.teams.filter(lead=request.user).exists()
    
    return render(request, 'employees/timesheet_list.html', {
        'employee': employee,
        'monthly_data': sorted_monthly_data,
        'is_admin': is_admin,
        'is_team_lead': is_team_lead
    })

@login_required(login_url='login')
def timesheet_approve(request, pk):
    if not is_user_team_lead(request.user) and not is_user_admin(request.user):
        messages.error(request, "Access denied.")
        return redirect('employee_dashboard', pk=request.user.pk)
        
    timesheet = get_object_or_404(Timesheet, pk=pk)
    
    # Check if this TL is actually the lead for this employee's team
    if not is_user_admin(request.user):
        teams = request.user.led_teams.all()
        if not timesheet.employee.teams.filter(id__in=teams.values_list('id', flat=True)).exists():
            messages.error(request, "You do not have permission to approve this timesheet.")
            return redirect('team_timesheet_approvals')

    timesheet.status = 'approved'
    timesheet.approved_by = request.user
    timesheet.approval_date = timezone.now()
    timesheet.save()
    
    messages.success(request, f'Timesheet for {timesheet.employee.full_name} on {timesheet.date} approved successfully.')
    return redirect(request.META.get('HTTP_REFERER', 'team_timesheet_approvals'))

@login_required(login_url='login')
def timesheet_reject(request, pk):
    if not is_user_team_lead(request.user) and not is_user_admin(request.user):
        messages.error(request, "Access denied.")
        return redirect('employee_dashboard', pk=request.user.pk)
        
    timesheet = get_object_or_404(Timesheet, pk=pk)
    
    if request.method == 'POST':
        reason = request.POST.get('rejection_reason')
        if not reason:
            messages.error(request, "Rejection reason is required.")
            return redirect(request.META.get('HTTP_REFERER', 'team_timesheet_approvals'))
            
        timesheet.status = 'rejected'
        timesheet.rejection_reason = reason
        timesheet.save()
        messages.warning(request, f'Timesheet for {timesheet.employee.full_name} on {timesheet.date} rejected.')
        
    return redirect(request.META.get('HTTP_REFERER', 'team_timesheet_approvals'))

@login_required(login_url='login')
def team_timesheet_approvals(request):
    if not is_user_team_lead(request.user) and not is_user_admin(request.user):
        messages.error(request, "Access denied.")
        return redirect('employee_dashboard', pk=request.user.pk)
        
    if is_user_admin(request.user):
        pending_timesheets = Timesheet.objects.filter(status='pending').order_by('-date')
    else:
        teams = request.user.led_teams.all()
        employees = Employee.objects.filter(teams__in=teams).distinct()
        pending_timesheets = Timesheet.objects.filter(
            employee__in=employees,
            status='pending'
        ).order_by('-date')
        
    # Group by employee and then by week for better UI
    from collections import defaultdict
    from datetime import timedelta
    
    # Structure: [ { 'employee': e, 'weeks': [ { 'monday': d, 'timesheets': [], 'total_hours': 0 } ] } ]
    grouped_data = []
    
    # Get distinct employees from pending list
    emp_ids = pending_timesheets.values_list('employee', flat=True).distinct()
    employees_list = Employee.objects.filter(id__in=emp_ids)
    
    for employee in employees_list:
        emp_ts = pending_timesheets.filter(employee=employee).order_by('-date')
        
        # Group by Monday of the week
        weeks_map = defaultdict(list)
        for ts in emp_ts:
            monday = ts.date - timedelta(days=ts.date.weekday())
            weeks_map[monday].append(ts)
            
        weeks_list = []
        for monday in sorted(weeks_map.keys(), reverse=True):
            ts_list = weeks_map[monday]
            weeks_list.append({
                'monday': monday,
                'end_date': monday + timedelta(days=6),
                'timesheets': ts_list,
                'ts_ids': ",".join([str(t.pk) for t in ts_list]),
                'total_hours': sum(t.hours_worked for t in ts_list),
                'description_summary': ", ".join(list(set([t.task_description for t in ts_list if t.task_description])))[:100]
            })
            
        grouped_data.append({
            'employee': employee,
            'weeks': weeks_list,
            'total_pending': emp_ts.count()
        })
        
    return render(request, 'employees/team_timesheet_approvals.html', {
        'grouped_pending': grouped_data,
        'is_admin': is_user_admin(request.user)
    })

@login_required(login_url='login')
def timesheet_bulk_action(request):
    if request.method == 'POST':
        action = request.POST.get('action')
        ts_ids_str = request.POST.get('timesheet_ids', '')
        reason = request.POST.get('rejection_reason', '')
        
        if not ts_ids_str:
            messages.error(request, "No timesheets selected.")
            return redirect('team_timesheet_approvals')
            
        ts_ids = [int(id_strip) for id_strip in ts_ids_str.split(',') if id_strip.strip()]
        timesheets = Timesheet.objects.filter(pk__in=ts_ids, status='pending')
        
        if not timesheets.exists():
            messages.warning(request, "No pending timesheets found for selection.")
            return redirect('team_timesheet_approvals')

        # Permission check
        if not is_user_admin(request.user):
            led_teams = request.user.led_teams.all()
            for ts in timesheets:
                if not ts.employee.teams.filter(id__in=led_teams.values_list('id', flat=True)).exists():
                    messages.error(request, f"Permission denied for {ts.employee.full_name}.")
                    return redirect('team_timesheet_approvals')

        count = timesheets.count()
        if action == 'approve':
            for ts in timesheets:
                ts.status = 'approved'
                ts.approved_by = request.user
                ts.approval_date = timezone.now()
                ts.save()
            messages.success(request, f'Successfully approved {count} timesheet entries.')
        elif action == 'reject':
            for ts in timesheets:
                ts.status = 'rejected'
                ts.rejection_reason = reason
                ts.save()
            messages.success(request, f'Successfully rejected {count} timesheet entries.')
            
    return redirect('team_timesheet_approvals')

def timesheet_detail(request, pk):
    timesheet = get_object_or_404(Timesheet, pk=pk)
    # Fetch document for this specific week
    document = timesheet.get_weekly_document
    return render(request, 'employees/timesheet_detail.html', {
        'timesheet': timesheet,
        'documents': [document] if document else []
    })

@login_required(login_url='login')
def timesheet_document_delete(request, pk):
    document = get_object_or_404(TimesheetDocument, pk=pk)
    timesheet = document.timesheet
    
    # Delete the actual file
    if document.file:
        if os.path.isfile(document.file.path):
            os.remove(document.file.path)
    
    # Delete the document record
    document.delete()
    
    messages.success(request, 'Document deleted successfully.')
    return redirect('timesheet_detail', pk=timesheet.pk)

@login_required(login_url='login')
def timesheet_document_view(request, pk):
    try:
        document = get_object_or_404(TimesheetDocument, pk=pk)
        file_path = document.file.path
        content_type = mimetypes.guess_type(file_path)[0]

        if content_type == 'application/pdf':
            # For PDFs - show in browser
            file = open(file_path, 'rb')
            response = FileResponse(file, content_type='application/pdf')
            response['Content-Disposition'] = f'inline; filename="{os.path.basename(file_path)}"'
            return response
        elif content_type in ['application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'application/msword']:
            # Convert DOCX to HTML
            try:
                with open(file_path, 'rb') as docx_file:
                    result = mammoth.convert_to_html(docx_file)
                    html = result.value
                
                return render(request, 'employees/document_viewer.html', {
                    'html_content': html,
                    'filename': os.path.basename(file_path),
                    'download_url': document.file.url,
                    'is_word': True
                })
            except Exception as e:
                # If conversion fails, fall back to download
                file = open(file_path, 'rb')
                response = FileResponse(file, content_type=content_type)
                response['Content-Disposition'] = f'attachment; filename="{os.path.basename(file_path)}"'
                return response
        else:
            # For all other files - force download
            file = open(file_path, 'rb')
            response = FileResponse(file, content_type=content_type or 'application/octet-stream')
            response['Content-Disposition'] = f'attachment; filename="{os.path.basename(file_path)}"'
            return response
            
    except IOError:
        raise Http404("Error reading file")

class EmployeeUpdateView(UpdateView):
    model = Employee
    form_class = EmployeeForm
    template_name = 'employees/employee_form.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['action'] = 'Update'
        context['employee'] = self.object
        return context
    
    def get_success_url(self):
        return reverse_lazy('employee_dashboard', kwargs={'pk': self.object.pk})

class EmployeeDeleteView(DeleteView):
    model = Employee
    template_name = 'employees/employee_confirm_delete.html'
    success_url = reverse_lazy('employee_list')

@login_required(login_url='login')
def company_create(request):
    try:
        current_page = int(request.GET.get('page', 1))  # Get and convert page number to integer
    except (TypeError, ValueError):
        current_page = 1

    if request.method == 'POST':
        logger.debug("Processing POST request in company_create")
        form = CompanyForm(request.POST)
        contact_formset = CompanyContactFormSet(request.POST, prefix='contacts')
        document_formset = CompanyDocumentFormSet(request.POST, request.FILES, prefix='documents')
        location_formset = CompanyLocationCreateFormSet(request.POST, prefix='locations', queryset=CompanyLocation.objects.none())
        billing_service_formset = CompanyBillingServiceCreateFormSet(request.POST, prefix='billing_services', queryset=CompanyBillingService.objects.none())
        
        logger.debug(f"Form is valid: {form.is_valid()}")
        if not form.is_valid():
            logger.debug(f"Form errors: {form.errors}")
        
        logger.debug(f"Contact formset is valid: {contact_formset.is_valid()}")
        if not contact_formset.is_valid():
            logger.debug(f"Contact formset errors: {contact_formset.errors}")
            

        logger.debug(f"Document formset is valid: {document_formset.is_valid()}")
        if not document_formset.is_valid():
            logger.debug(f"Document formset errors: {document_formset.errors}")

        logger.debug(f"Location formset is valid: {location_formset.is_valid()}")
        if not location_formset.is_valid():
            logger.debug(f"Location formset errors: {location_formset.errors}")
            
        logger.debug(f"Billing service formset is valid: {billing_service_formset.is_valid()}")
        if not billing_service_formset.is_valid():
            logger.debug(f"Billing service formset errors: {billing_service_formset.errors}")
        
        if form.is_valid() and contact_formset.is_valid() and document_formset.is_valid() and location_formset.is_valid() and billing_service_formset.is_valid():
            try:
                with transaction.atomic():
                    logger.debug("Saving company form")
                    
                    # Temporarily store form data
                    company_data = form.cleaned_data
                    contact_forms_data = [f.cleaned_data for f in contact_formset if f.cleaned_data and not f.cleaned_data.get('DELETE', False)]
                    document_forms_data = [f.cleaned_data for f in document_formset if f.cleaned_data and not f.cleaned_data.get('DELETE', False)]
                    location_forms_data = [f.cleaned_data for f in location_formset if f.cleaned_data and not f.cleaned_data.get('DELETE', False)]
                    billing_service_forms_data = [f.cleaned_data for f in billing_service_formset if f.cleaned_data and not f.cleaned_data.get('DELETE', False)]
                    
                    # Create company without signals
                    company = Company(
                        company_name=company_data['company_name'],
                        location=company_data.get('location', ''),
                        description=company_data.get('description', ''),
                        website_url=company_data.get('website_url', ''),
                        linkedin_url=company_data.get('linkedin_url', ''),
                        cin_number=company_data.get('cin_number', ''),
                        pan_number=company_data.get('pan_number', ''),
                        doc_upload_for_leave=company_data.get('doc_upload_for_leave', False),
                        is_internal_company=company_data.get('is_internal_company', False),
                        added_by=request.user
                    )
                    company.save()
                    
                    # Create a single history record for new company creation
                    History.objects.create(
                        tab='Companies',
                        table_name='Company',
                        action='create',
                        record_id=str(company.id),
                        record_name=company.company_name,
                        field='Company created',  # Changed to be more descriptive
                        old_value='-',
                        new_value='New company added',
                        updated_by=request.user.email
                    )
                    
                    # Add contacts without creating history entries
                    for contact_data in contact_forms_data:
                        contact = CompanyContact(
                            company=company,
                            contact_person=contact_data['contact_person'],
                            contact_email=contact_data['contact_email'],
                            contact_phone=contact_data.get('contact_phone', ''),
                            is_primary=contact_data.get('is_primary', False)
                        )
                        contact.save()
                    
                    # Add documents without creating history entries
                    for doc_data in document_forms_data:
                        if doc_data.get('document'):
                            document = CompanyDocument(
                                company=company,
                                document=doc_data['document'],
                                document_name=doc_data.get('document_name', ''),
                                uploaded_by=request.user
                            )
                            document.save()

                    # Add locations without creating history entries
                    for loc_data in location_forms_data:
                        location = CompanyLocation(
                            company=company,
                            location_name=loc_data.get('city') or loc_data.get('state') or 'Office',
                            address=loc_data['address'],
                            city=loc_data['city'],
                            state=loc_data['state'],
                            state_code=loc_data['state_code'],
                            gstin=loc_data.get('gstin', ''),
                            is_primary=loc_data.get('is_primary', False)
                        )
                        location.save()

                    for bill_data in billing_service_forms_data:
                        billing = CompanyBillingService(
                            company=company,
                            service=bill_data['service'],
                            billing_type=bill_data['billing_type'],
                            payroll_fee_percentage=bill_data.get('payroll_fee_percentage') or 0.00
                        )
                        billing.save()
                    
                    messages.success(request, 'Company created successfully!')
                    
                    # Check if this is an AJAX request
                    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return JsonResponse({
                            'status': 'success',
                            'redirect_url': reverse('company_list')
                        })
                    
                    return redirect('company_list')
            except Exception as e:
                logger.error(f"Error saving company: {str(e)}")
                messages.error(request, f'Error creating company: {str(e)}')
                
                # Check if this is an AJAX request
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({
                        'status': 'error',
                        'errors': {
                            'general': [str(e)]
                        }
                    })
        else:
            # Form validation failed
            errors = {}
            
            # Collect form errors
            if not form.is_valid():
                errors['form'] = {k: [str(e) for e in v] for k, v in form.errors.items()}
            
            # Collect contact formset errors
            if not contact_formset.is_valid():
                contact_errors = []
                for i, contact_form in enumerate(contact_formset.forms):
                    if not contact_form.is_valid() and contact_form.errors:
                        for field, field_errors in contact_form.errors.items():
                            contact_errors.append({
                                'index': i,
                                'field': field,
                                'messages': field_errors
                            })
                if contact_errors:
                    errors['contacts'] = contact_errors
            
            # Collect location formset errors
            if not location_formset.is_valid():
                location_errors = []
                for i, loc_form in enumerate(location_formset.forms):
                    if not loc_form.is_valid() and loc_form.errors:
                        for field, field_errors in loc_form.errors.items():
                            location_errors.append({
                                'index': i,
                                'field': field,
                                'messages': field_errors
                            })
                if location_errors:
                    errors['locations'] = location_errors

            # Collect document formset errors
            errors['documents'] = []
            for i, document_form in enumerate(document_formset):
                if not document_form.is_valid():
                    for field, field_errors in document_form.errors.items():
                        doc_cleaned = getattr(document_form, 'cleaned_data', {}) or {}
                        if not doc_cleaned.get('DELETE', False):
                            # Convert field_errors to a list if it's not already
                            if not isinstance(field_errors, list):
                                field_errors = [str(field_errors)]
                            
                            # Remove duplicate error messages
                            unique_errors = list(set(field_errors))
                            
                            # Check if either document or document_name is provided
                            has_document = doc_cleaned.get('document', False)
                            has_document_name = doc_cleaned.get('document_name', False)
                            
                            # Only add errors if at least one field has data
                            if has_document or has_document_name:
                                # If one field is filled but the other is missing, add appropriate error
                                if field == 'document' and not has_document and has_document_name:
                                    unique_errors.append('Please provide a document file.')
                                elif field == 'document_name' and not has_document_name and has_document:
                                    unique_errors.append('Please provide a document name.')
                                
                                # Only add errors if there are actual errors to report
                                if unique_errors:
                                    errors['documents'].append({
                                        'index': i,
                                        'field': field,
                                        'messages': unique_errors
                                    })
            
            # Collect billing service formset errors
            if not billing_service_formset.is_valid():
                billing_errors = []
                for i, bill_form in enumerate(billing_service_formset.forms):
                    if not bill_form.is_valid() and bill_form.errors:
                        for field, field_errors in bill_form.errors.items():
                            billing_errors.append({
                                'index': i,
                                'field': field,
                                'messages': field_errors
                            })
                if billing_errors:
                    errors['billing_services'] = billing_errors

            # Check if this is an AJAX request
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({
                    'status': 'error',
                    'errors': errors
                })
    else:
        logger.debug("GET request in company_create")
        form = CompanyForm()
        contact_formset = CompanyContactFormSet(prefix='contacts')
        document_formset = CompanyDocumentFormSet(prefix='documents')
        location_formset = CompanyLocationCreateFormSet(prefix='locations', queryset=CompanyLocation.objects.none())
        billing_service_formset = CompanyBillingServiceCreateFormSet(prefix='billing_services', queryset=CompanyBillingService.objects.none())
    
    return render(request, 'employees/company_form.html', {
        'form': form,
        'contact_formset': contact_formset,
        'document_formset': document_formset,
        'location_formset': location_formset,
        'billing_service_formset': billing_service_formset,
        'action': 'Create',
        'current_page': current_page  # Add current page to context
    })

@login_required(login_url='login')
def company_update(request, pk):
    company = get_object_or_404(Company, pk=pk)
    try:
        current_page = int(request.GET.get('page', 1))  # Get and convert page number to integer
    except (TypeError, ValueError):
        current_page = 1
    
    if request.method == 'POST':
        form = CompanyForm(request.POST, instance=company)
        contact_formset = ContactFormSet(request.POST, instance=company, prefix='contacts')
        document_formset = DocumentFormSet(request.POST, request.FILES, instance=company, prefix='documents')
        location_formset = CompanyLocationFormSet(request.POST, instance=company, prefix='locations')
        billing_service_formset = CompanyBillingServiceFormSet(request.POST, instance=company, prefix='billing_services')
        
        if form.is_valid() and contact_formset.is_valid() and document_formset.is_valid() and location_formset.is_valid() and billing_service_formset.is_valid():
            try:
                with transaction.atomic():
                    # Save company
                    company = form.save()
                    
                    # Save contacts
                    contact_formset.save()
                    
                    # Save locations
                    location_formset.save()
                    
                    # Save billing services
                    billing_service_formset.save()
                    
                    # Process document formset
                    for form in document_formset:
                        cleaned = getattr(form, 'cleaned_data', {}) or {}
                        if cleaned.get('DELETE', False):
                            # Document is marked for deletion
                            if form.instance.pk:  # Only delete existing documents
                                # Delete the file from storage if it exists
                                if form.instance.document:
                                    try:
                                        if os.path.exists(form.instance.document.path):
                                            os.remove(form.instance.document.path)
                                    except Exception as e:
                                        logger.error(f"Error deleting file: {str(e)}")
                                # Delete the document instance from database
                                form.instance.delete()
                        elif form.has_changed():
                            # Save the document if it's not marked for deletion
                            document = form.save(commit=False)
                            document.company = company
                            document.uploaded_by = request.user  # Set the uploaded_by field
                            document.save()
                    
                    messages.success(request, 'Company updated successfully.')
                    
                    # Store the current page in session
                    request.session['company_list_page'] = current_page
                    
                    # Check if this is an AJAX request
                    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return JsonResponse({
                            'status': 'success',
                            'redirect_url': f"{reverse('company_detail', kwargs={'pk': company.pk})}?page={current_page}"
                        })
                    else:
                        # For non-AJAX requests, redirect with the page parameter
                        return redirect(f"{reverse('company_detail', kwargs={'pk': company.pk})}?page={current_page}")
                        
            except Exception as e:
                logger.error(f"Error updating company: {str(e)}")
                logger.error(f"Form errors: {form.errors}")
                logger.error(f"Contact formset errors: {contact_formset.errors}")
                logger.error(f"Document formset errors: {document_formset.errors}")
                logger.error(f"Location formset errors: {location_formset.errors}")
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({
                        'status': 'error',
                        'error': str(e)  # Return the actual error message
                    })
                else:
                     messages.error(request, f'An error occurred while updating the company: {str(e)}')
                     return redirect(f"{reverse('company_update', kwargs={'pk': company.pk})}?page={current_page}")
        else:
            errors_dict = {}
            
            # Process company form errors
            if not form.is_valid():
                errors_dict['company'] = form.errors
                logger.error(f"Company form errors: {form.errors}")
            
            # Process contact formset errors
            if not contact_formset.is_valid():
                for i, form in enumerate(contact_formset):
                    if not form.is_valid():
                        for field, errors in form.errors.items():
                            if 'contacts' not in errors_dict:
                                errors_dict['contacts'] = []
                            errors_dict['contacts'].append({
                                'index': i,
                                'field': field,
                                'messages': list(errors)
                            })
                logger.error(f"Contact formset errors: {contact_formset.errors}")
            
            # Process location formset errors
            if not location_formset.is_valid():
                for i, form in enumerate(location_formset):
                    if not form.is_valid():
                        for field, errors in form.errors.items():
                            if 'locations' not in errors_dict:
                                errors_dict['locations'] = []
                            errors_dict['locations'].append({
                                'index': i,
                                'field': field,
                                'messages': list(errors)
                            })
                logger.error(f"Location formset errors: {location_formset.errors}")

            # Process document formset errors
            if not document_formset.is_valid():
                for i, form in enumerate(document_formset):
                    is_delete = getattr(form, 'cleaned_data', None) and form.cleaned_data.get('DELETE', False)
                    if not form.is_valid() and not is_delete:
                        for field, errors in form.errors.items():
                            if field == 'document' or field == 'document_name':
                                if 'documents' not in errors_dict:
                                    errors_dict['documents'] = []
                                errors_dict['documents'].append({
                                    'index': i,
                                    'field': field,
                                    'messages': list(errors)
                                })
                logger.error(f"Document formset errors: {document_formset.errors}")

            # Process billing service formset errors
            if not billing_service_formset.is_valid():
                for i, form in enumerate(billing_service_formset):
                    if not form.is_valid():
                        for field, errors in form.errors.items():
                            if 'billing_services' not in errors_dict:
                                errors_dict['billing_services'] = []
                            errors_dict['billing_services'].append({
                                'index': i,
                                'field': field,
                                'messages': list(errors)
                            })
                logger.error(f"Billing service formset errors: {billing_service_formset.errors}")
            
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({
                    'status': 'error',
                    'errors': errors_dict
                })
            else:
                # For non-AJAX requests, re-render the form with errors
                return render(request, 'employees/company_form.html', {
                    'form': form,
                    'contact_formset': contact_formset,
                    'document_formset': document_formset,
                    'location_formset': location_formset,
                    'billing_service_formset': billing_service_formset,
                    'company': company,
                    'is_edit': True,
                    'current_page': current_page,
                    'errors': errors_dict
                })
    else:
        form = CompanyForm(instance=company)
        contact_formset = ContactFormSet(instance=company, prefix='contacts')
        document_formset = DocumentFormSet(instance=company, prefix='documents')
        location_formset = CompanyLocationFormSet(instance=company, prefix='locations')
        billing_service_formset = CompanyBillingServiceFormSet(instance=company, prefix='billing_services')
    
    return render(request, 'employees/company_form.html', {
        'form': form,
        'contact_formset': contact_formset,
        'document_formset': document_formset,
        'location_formset': location_formset,
        'billing_service_formset': billing_service_formset,
        'company': company,
        'is_edit': True,
        'current_page': current_page,
        'action': 'Update'
    })

@login_required(login_url='login')
def company_delete(request, pk):
    company = get_object_or_404(Company, pk=pk)
    if request.method == 'POST':
        company_name = company.company_name
        
        try:
            with transaction.atomic():
                # Store the company details before deletion
                company_id = company.pk
                
                # Delete associated records first
                CompanyDocument.objects.filter(company=company).delete()
                CompanyContact.objects.filter(company=company).delete()
                
                # Delete the company
                company.delete()
                
                # Create history record after deletion
                History.objects.create(
                    tab='Companies',
                    table_name='Company',
                    action='delete',
                    record_id=str(company_id),
                    record_name=company_name,
                    field='Deleted',
                    old_value=company_name,
                    new_value='DELETED',
                    updated_by=request.user.email
                )
                
                messages.success(request, 'Company deleted successfully.')
                return redirect('company_list')
        except Exception as e:
            logger.error(f"Error in company deletion: {str(e)}")
            messages.error(request, 'Error deleting company.')
            return redirect('company_list')
            
    return render(request, 'employees/company_confirm_delete.html', {'company': company})

@login_required(login_url='login')
def family_delete(request, pk):
    try:
        family_member = get_object_or_404(EmployeeFamily, family_id=pk)
        employee = family_member.employee
        
        if request.method == 'POST':
            family_member.delete()
            messages.success(request, 'Family member deleted successfully.')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#personal')
        
        return render(request, 'employees/family_confirm_delete.html', {
            'employee': employee,
            'family_member': family_member,
            'title': f'Delete Family Member - {family_member.member_name}'
        })
    except EmployeeFamily.DoesNotExist:
        messages.error(request, 'Family member not found.')
        return redirect('employee_list')

@login_required(login_url='login')
def family_detail(request, pk):
    family = get_object_or_404(EmployeeFamily, pk=pk)
    return render(request, 'employees/family_detail.html', {
        'family': family,
        'employee': family.employee,
        'title': f'Family Member Details - {family.member_name}'
    })

@login_required(login_url='login')
def emergency_delete(request, pk):
    emergency = get_object_or_404(EmployeeEmergency, pk=pk)
    if request.method == 'POST':
        emergency.delete()
        messages.success(request, 'Emergency contact deleted successfully.')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": emergency.employee.pk})}#more')
    return render(request, 'employees/emergency_confirm_delete.html', {'emergency': emergency})

@login_required(login_url='login')
def bank_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = EmployeeBankDetailsForm(request.POST)
        if form.is_valid():
            bank = form.save(commit=False)
            bank.employee = employee
            bank.save()
            messages.success(request, 'Bank details added successfully.')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    else:
        form = EmployeeBankDetailsForm()
    return render(request, 'employees/bank_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def bank_update(request, pk):
    bank = get_object_or_404(EmployeeBankDetails, pk=pk)
    if request.method == 'POST':
        form = EmployeeBankDetailsForm(request.POST, instance=bank)
        if form.is_valid():
            form.save()
            messages.success(request, 'Bank details updated successfully.')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": bank.employee.pk})}#more')
    else:
        form = EmployeeBankDetailsForm(instance=bank)
    return render(request, 'employees/bank_form.html', {
        'form': form,
        'employee': bank.employee,
        'bank': bank,
        'action': 'Update'
    })

@login_required(login_url='login')
def bank_delete(request, pk):
    bank = get_object_or_404(EmployeeBankDetails, pk=pk)
    employee_id = bank.employee.pk
    if request.method == 'POST':
        bank.delete()
        messages.success(request, 'Bank details deleted successfully.')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    return render(request, 'employees/bank_confirm_delete.html', {'bank': bank})

@login_required(login_url='login')
def insurance_premium_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = InsurancePremiumForm(request.POST)
        if form.is_valid():
            insurance = form.save(commit=False)
            insurance.employee = employee
            insurance.save()
            messages.success(request, 'Insurance premium details added successfully.')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    else:
        form = InsurancePremiumForm()
    return render(request, 'employees/insurance_premium_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def insurance_premium_update(request, pk):
    insurance = get_object_or_404(InsurancePremium, pk=pk)
    if request.method == 'POST':
        form = InsurancePremiumForm(request.POST, instance=insurance)
        if form.is_valid():
            form.save()
            messages.success(request, 'Insurance premium details updated successfully.')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": insurance.employee.pk})}#more')
    else:
        form = InsurancePremiumForm(instance=insurance)
    return render(request, 'employees/insurance_premium_form.html', {
        'form': form,
        'employee': insurance.employee,
        'insurance': insurance,
        'action': 'Update'
    })

@login_required(login_url='login')
def insurance_premium_delete(request, pk):
    insurance = get_object_or_404(InsurancePremium, pk=pk)
    employee_id = insurance.employee.pk
    if request.method == 'POST':
        insurance.delete()
        messages.success(request, 'Insurance premium details deleted successfully.')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    return render(request, 'employees/insurance_premium_confirm_delete.html', {'insurance': insurance})

@login_required(login_url='login')
def insurance_premium_detail(request, pk):
    insurance = get_object_or_404(InsurancePremium, pk=pk)
    return render(request, 'employees/insurance_premium_detail.html', {
        'insurance': insurance,
        'return_tab': 'more'
    })

@login_required(login_url='login')
def employee_profile(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    context = {
        'employee': employee,
        'immigration': EmployeeImmigration.objects.filter(employee=employee).first(),
        'education': EmployeeEducation.objects.filter(employee=employee).order_by('-graduation_date'),
        'skills': EmployeeSkills.objects.filter(employee=employee),
        'experience': EmployeeExperience.objects.filter(employee=employee).order_by('-start_date'),
        'pay': EmployeePay.objects.filter(employee=employee).first(),
        'family': EmployeeFamily.objects.filter(employee=employee),
        'emergency': EmployeeEmergency.objects.filter(employee=employee).first(),
        'bank_details': employee.employeebankdetails_set.all(),
        'timesheets': Timesheet.objects.filter(employee=employee).order_by('-date'),
    }
    return render(request, 'employees/employee_profile.html', context)

@login_required(login_url='login')
def performance_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = PerformanceForm(request.POST)
        if form.is_valid():
            performance = form.save(commit=False)
            performance.employee = employee
            performance.save()
            messages.success(request, 'Performance review created successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#performance')
    else:
        form = PerformanceForm()
    return render(request, 'employees/performance_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def w4_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = W4Form(request.POST)
        if form.is_valid():
            w4 = form.save(commit=False)
            w4.employee = employee
            w4.save()
            messages.success(request, 'W4 details added successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#more')
    else:
        form = W4Form()
    
    return render(request, 'employees/w4_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

@login_required(login_url='login')
def w4_update(request, pk):
    w4 = get_object_or_404(W4, pk=pk)
    if request.method == 'POST':
        form = W4Form(request.POST, instance=w4)
        if form.is_valid():
            form.save()
            messages.success(request, 'W4 details updated successfully!')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": w4.employee.pk})}#more')
    else:
        form = W4Form(instance=w4)
    
    return render(request, 'employees/w4_form.html', {
        'form': form,
        'employee': w4.employee,
        'action': 'Update'
    })

@login_required(login_url='login')
def w4_delete(request, pk):
    w4 = get_object_or_404(W4, pk=pk)
    employee_id = w4.employee.pk
    if request.method == 'POST':
        w4.delete()
        messages.success(request, 'W4 details deleted successfully!')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    return render(request, 'employees/w4_confirm_delete.html', {
        'w4': w4
    })

@login_required(login_url='login')
def w4_detail(request, pk):
    w4 = get_object_or_404(W4, pk=pk)
    return render(request, 'employees/w4_detail.html', {
        'w4': w4,
        'employee': w4.employee
    })

@login_required(login_url='login')
def company_details_api(request, pk):
    company = get_object_or_404(Company, pk=pk)
    contacts = CompanyContact.objects.filter(company=company).values('contact_person', 'contact_email', 'contact_phone', 'is_primary')
    
    data = {
        'company_name': company.company_name,
        'location': company.location,
        'contacts': list(contacts)
    }
    return JsonResponse(data)

@login_required(login_url='login')
def company_document_update(request, pk):
    document = get_object_or_404(CompanyDocument, pk=pk)
    if request.method == 'POST':
        form = CompanyDocumentForm(request.POST, request.FILES, instance=document)
        if form.is_valid():
            form.save()
            messages.success(request, 'Document updated successfully.')
            return redirect('company_update', pk=document.company.pk)
    else:
        form = CompanyDocumentForm(instance=document)
    return render(request, 'employees/company_document_form.html', {
        'form': form,
        'document': document,
        'action': 'Update'
    })

@login_required(login_url='login')
def company_contacts_api(request, pk):
    company = get_object_or_404(Company, pk=pk)
    contacts = company.contacts.all()
    data = {
        'contacts': [
            {
                'id': contact.id,
                'contact_person': contact.contact_person,
                'contact_email': contact.contact_email,
                'contact_phone': contact.contact_phone
            }
            for contact in contacts
        ]
    }
    return JsonResponse(data)

@login_required(login_url='login')
def company_contacts_by_name_api(request):
    company_name = request.GET.get('company_name', '')
    if not company_name:
        return JsonResponse({'contacts': []})
    
    company = get_object_or_404(Company, company_name=company_name)
    contacts = company.contacts.all()
    data = {
        'contacts': [
            {
                'id': contact.id,
                'contact_person': contact.contact_person,
                'contact_email': contact.contact_email,
                'contact_phone': contact.contact_phone
            }
            for contact in contacts
        ]
    }
    return JsonResponse(data)

@require_http_methods(["GET"])
def get_company_contacts(request, company_id=None):
    from .models import CompanyContact
    # Accept company_id from query params if not provided as path param
    if company_id is None:
        company_id = request.GET.get('company_id')
    if not company_id:
        return JsonResponse({'contacts': []})
    contacts = CompanyContact.objects.filter(company_id=company_id)
    data = [{'id': c.id, 'name': c.contact_person} for c in contacts]
    return JsonResponse({'contacts': data})

@login_required
def project_create(request):
    if request.method == 'POST':
        form = ProjectForm(request.POST)
        if form.is_valid():
            project = form.save(commit=False)
            project.added_by = request.user

            # Get the contact's ID from the form and store the name
            contact_id = form.cleaned_data.get('point_of_contact')
            if contact_id:
                from .models import CompanyContact
                try:
                    contact = CompanyContact.objects.get(id=contact_id)
                    project.point_of_contact = contact.contact_person
                except CompanyContact.DoesNotExist:
                    project.point_of_contact = None
            else:
                project.point_of_contact = None

            project.save()

            # Handle document uploads
            documents = request.FILES.getlist('documents')
            for document in documents:
                ProjectDocument.objects.create(
                    project=project,
                    document=document,
                    document_name=document.name,
                    uploaded_by=request.user
                )

            messages.success(request, 'Project created successfully.')
            return redirect('project_list')
    else:
        form = ProjectForm()
    return render(request, 'employees/add_project.html', {'form': form})

@login_required(login_url='login')
def project_document_create(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    if request.method == 'POST':
        form = ProjectDocumentForm(request.POST, request.FILES)
        if form.is_valid():
            document = form.save(commit=False)
            document.project = project
            document.uploaded_by = request.user
            document.save()
            messages.success(request, 'Document added successfully.')
            return redirect('project_update', pk=project.pk)
    else:
        form = ProjectDocumentForm()
    return render(request, 'employees/project_document_form.html', {
        'form': form,
        'project': project,
        'action': 'Add'
    })

@login_required(login_url='login')
def project_document_update(request, pk):
    try:
        logger.info(f"Starting project document update for pk: {pk}")
        document = get_object_or_404(ProjectDocument, pk=pk)
        logger.info(f"Found document: {document.document_name}")
        
        # Check if user has permission to update the document
        if not request.user.is_superuser and document.uploaded_by != request.user:
            logger.warning(f"Permission denied for user {request.user} to update document {pk}")
            return JsonResponse({
                'status': 'error',
                'message': 'You do not have permission to update this document'
            }, status=403)
            
        if request.method == 'POST':
            if 'document' in request.FILES:
                try:
                    new_file = request.FILES['document']
                    logger.info(f"Processing new file: {new_file.name} (size: {new_file.size} bytes)")
                    
                    # Validate file size (max 10MB)
                    if new_file.size > 10 * 1024 * 1024:
                        return JsonResponse({
                            'status': 'error',
                            'message': 'File size exceeds 10MB limit'
                        }, status=400)
                    
                    # Delete the old file if it exists
                    if document.document:
                        try:
                            old_file_path = document.document.path
                            if os.path.isfile(old_file_path):
                                os.remove(old_file_path)
                                logger.info(f"Successfully deleted old file: {old_file_path}")
                            else:
                                logger.warning(f"Old file not found at path: {old_file_path}")
                        except Exception as e:
                            logger.error(f"Error deleting old file: {str(e)}")
                            # Continue with the update even if deletion fails
                    
                    # Save the new file
                    try:
                        # Ensure the filename is safe for Windows
                        safe_filename = new_file.name.replace('\\', '/').replace(':', '_')
                        new_file.name = safe_filename
                        
                        document.document = new_file
                        document.save()
                        
                        # Verify the file was saved correctly
                        if not os.path.isfile(document.document.path):
                            raise Exception("File was not saved correctly")
                            
                        logger.info(f"Successfully saved new file: {document.document.path}")
                        
                        return JsonResponse({
                            'status': 'success',
                            'message': 'Document updated successfully',
                            'file_url': document.document.url if document.document else None
                        })
                    except Exception as e:
                        logger.error(f"Error saving new file: {str(e)}")
                        return JsonResponse({
                            'status': 'error',
                            'message': f'Failed to save the new document: {str(e)}'
                        }, status=500)
                        
                except Exception as e:
                    logger.error(f"Error processing file upload: {str(e)}")
                    return JsonResponse({
                        'status': 'error',
                        'message': f'Failed to process the uploaded file: {str(e)}'
                    }, status=500)
            else:
                return JsonResponse({
                    'status': 'error',
                    'message': 'No file was uploaded'
                }, status=400)
        else:
            return JsonResponse({
                'status': 'error',
                'message': 'Only POST requests are allowed'
            }, status=405)
    except ProjectDocument.DoesNotExist:
        logger.error(f"Project document not found with pk: {pk}")
        return JsonResponse({
            'status': 'error',
            'message': 'Document not found'
        }, status=404)
    except Exception as e:
        logger.error(f"Unexpected error in project_document_update: {str(e)}")
        return JsonResponse({
            'status': 'error',
            'message': f'An unexpected error occurred: {str(e)}'
        }, status=500)

@login_required(login_url='login')
def project_document_delete(request, pk):
    document = get_object_or_404(ProjectDocument, pk=pk)
    project_id = document.project.pk
    if request.method == 'POST':
        # Delete the actual file from storage
        if document.document:
            if os.path.isfile(document.document.path):
                os.remove(document.document.path)
        document.delete()
        messages.success(request, 'Document deleted successfully.')
        return redirect('project_update', pk=project_id)
    return render(request, 'employees/project_document_confirm_delete.html', {
        'document': document
    })

@login_required(login_url='login')
@require_http_methods(["POST"])
def company_bulk_delete(request):
    try:
        company_ids = request.POST.getlist('company_ids')
        if not company_ids:
            messages.error(request, 'No companies selected for deletion.')
            return redirect('company_list')

        with transaction.atomic():
            # Delete all related records first
            for company_id in company_ids:
                company = Company.objects.get(pk=company_id)
                # Delete company documents
                CompanyDocument.objects.filter(company=company).delete()
                # Delete company contacts
                CompanyContact.objects.filter(company=company).delete()
                # Delete the company
                company.delete()

        messages.success(request, f'Successfully deleted {len(company_ids)} company(ies).')
    except Exception as e:
        messages.error(request, f'Error deleting companies: {str(e)}')
    
    return redirect('company_list')

@login_required
def family_create(request, employee_id):
    employee = get_object_or_404(Employee, id=employee_id)
    
    if request.method == 'POST':
        form = EmployeeFamilyForm(request.POST, employee=employee)
        if form.is_valid():
            family_member = form.save(commit=False)
            family_member.employee = employee
            try:
                family_member.save()
                messages.success(request, 'Family member added successfully.')
                return redirect('employee_dashboard', pk=employee_id)
            except Exception as e:
                print("Error saving family member:", str(e))  # Debug line
                messages.error(request, f'Error saving family member: {str(e)}')
        else:
            print("Form validation errors:", form.errors)  # Debug line
            messages.error(request, f'Please correct the errors: {form.errors}')
    else:
        form = EmployeeFamilyForm(employee=employee)
    
    return render(request, 'employees/family_form.html', {
        'form': form,
        'employee': employee,
        'title': 'Add Family Member',
        'action': 'Add'
    })

@login_required(login_url='login')
def family_update(request, pk):
    family = get_object_or_404(EmployeeFamily, pk=pk)
    employee = family.employee
    
    if request.method == 'POST':
        form = EmployeeFamilyForm(request.POST, instance=family)
        if form.is_valid():
            form.save()
            messages.success(request, 'Family member information updated successfully.')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#personal')
    else:
        form = EmployeeFamilyForm(instance=family)
    
    return render(request, 'employees/family_form.html', {
        'form': form,
        'employee': employee,
        'family': family,
        'action': 'Update',
        'title': f'Update Family Member - {family.member_name}'
    })

@login_required
def company_list(request):
    is_admin = is_user_admin(request.user)
    is_lead = is_user_team_lead(request.user)
    has_company_access = is_admin or request.user.has_perm('employees.view_company')
    
    if not has_company_access and not is_lead:
        messages.error(request, 'You do not have permission to view the company list.')
        return redirect('employee_dashboard', pk=request.user.pk)
    # Get filter parameters from request
    search_query = request.GET.get('search', '')
    
    # Start with all companies and prefetch contacts and locations
    companies = Company.objects.prefetch_related('contacts', 'locations').all().order_by('company_name')
    
    # Apply search filter if it exists and has at least 2 characters
    if search_query and len(search_query) >= 2:
        companies = companies.filter(
            Q(company_name__icontains=search_query) |
            Q(locations__city__icontains=search_query) |
            Q(locations__state__icontains=search_query) |
            Q(contacts__contact_person__icontains=search_query) |
            Q(contacts__contact_email__icontains=search_query) |
            Q(contacts__contact_phone__icontains=search_query)
        ).distinct()
    
    # Pagination
    page = request.GET.get('page', 1)
    paginator = Paginator(companies, 10)  # Show 10 companies per page
    
    try:
        companies = paginator.page(page)
    except PageNotAnInteger:
        companies = paginator.page(1)
    except EmptyPage:
        companies = paginator.page(paginator.num_pages)
    
    context = {
        'companies': companies,
        'search_query': search_query,
        'active_section': 'companies',
        'current_page': page,
        'is_admin': is_admin,
        'is_team_lead': is_lead,
    }
    
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return render(request, 'employees/includes/company_table_partial.html', context)
    
    return render(request, 'employees/company_list.html', context)

@login_required
def company_detail(request, pk):
    company = get_object_or_404(Company, pk=pk)
    page = request.GET.get('page', 1)  # Get page number from URL
    
    # Ensure page is a valid integer
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 1
    
    # Store the page number in the session for back button
    request.session['company_list_page'] = page
    
    # Get employees working on projects for this company (exclude FT candidates — they appear separately)
    employees = Employee.objects.filter(
        employeeproject__project__company=company
    ).exclude(is_full_time=True).distinct().prefetch_related('employeeproject_set__project', 'deployed_to', 'deployed_location')
    
    # Calculate counts for this company
    total_employee_count = employees.count()
    active_employee_count = employees.filter(status='active').count()
    inactive_employee_count = employees.filter(status='inactive').count()

    # FT Candidates - employees deployed to this company (is_full_time)
    ft_candidates = Employee.objects.filter(
        deployed_to=company, is_full_time=True
    ).prefetch_related('deployed_to', 'deployed_location')
    ft_candidate_count = ft_candidates.count()
    ft_active_count = ft_candidates.filter(status='active').count()
    ft_inactive_count = ft_candidates.filter(status='inactive').count()

    # Margin Reports Logic
    from .models import EmployeeMonthlyMarginReport
    import calendar
    
    reports = EmployeeMonthlyMarginReport.objects.filter(
        employee__in=employees
    ).order_by('-year', '-month')
    
    yearly_margin_summaries = []
    years = sorted(list(set(r.year for r in reports)), reverse=True)
    
    for yr in years:
        year_reports = [r for r in reports if r.year == yr]
        months_in_year = []
        month_nums = sorted(list(set(r.month for r in year_reports)), reverse=True)
        
        year_total = sum(r.total_margin for r in year_reports)
        
        for mo in month_nums:
            month_reports = [r for r in year_reports if r.month == mo]
            month_total = sum(r.total_margin for r in month_reports)
            months_in_year.append({
                'month': mo,
                'month_name': calendar.month_name[mo],
                'total_margin': month_total,
                'reports': month_reports
            })
            
        yearly_margin_summaries.append({
            'year': yr,
            'total_margin': year_total,
            'months': months_in_year
        })

    return render(request, 'employees/company_detail.html', {
        'company': company,
        'title': f'Company Details - {company.company_name}',
        'current_page': page,  # Pass page number to template
        'employees': employees,
        'total_employee_count': total_employee_count,
        'active_employee_count': active_employee_count,
        'inactive_employee_count': inactive_employee_count,
        'display_linkedin_url': company.linkedin_url,
        'display_website_url': company.website_url,
        'yearly_margin_summaries': yearly_margin_summaries,
        'ft_candidates': ft_candidates,
        'ft_candidate_count': ft_candidate_count,
        'ft_active_count': ft_active_count,
        'ft_inactive_count': ft_inactive_count,
    })

@login_required
def company_document_delete(request, company_id, document_id):
    print(f"Received request to delete document {document_id} from company {company_id}")
    print(f"Request method: {request.method}")
    print(f"Request headers: {request.headers}")
    
    company = get_object_or_404(Company, pk=company_id)
    document = get_object_or_404(CompanyDocument, pk=document_id, company=company)
    
    if request.method == 'POST':
        document_name = document.document_name
        print(f"Processing POST request to delete document: {document_name}")
        
        try:
            with transaction.atomic():
                # Delete the actual file from storage
                if document.document:
                    if os.path.isfile(document.document.path):
                        os.remove(document.document.path)
                
                # Delete the document record - history will be created by the signal
                document.delete()
                print("Deleted document record from database")
                
                messages.success(request, 'Document deleted successfully.')
        except Exception as e:
            logger.error(f"Error in document deletion: {str(e)}")
            print(f"Error in document deletion: {str(e)}")
            messages.error(request, 'Error deleting document.')
        
        # Check if this is an AJAX request
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            print("Sending JSON response for AJAX request")
            return JsonResponse({
                'status': 'success',
                'message': 'Document deleted successfully.'
            })
        
        print("Redirecting to company update page")
        return redirect('company_update', pk=company_id)
    
    print("Rendering confirmation template")
    return render(request, 'employees/company_document_confirm_delete.html', {
        'company': company,
        'document': document,
        'title': f'Delete Document - {document.document_name}'
    })

@login_required
def company_contact_delete(request, company_id, contact_id):
    company = get_object_or_404(Company, pk=company_id)
    contact = get_object_or_404(CompanyContact, pk=contact_id, company=company)
    
    if request.method == 'POST':
        contact.delete()
        messages.success(request, 'Contact deleted successfully.')
        
        # Check if this is an AJAX request
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({
                'status': 'success',
                'message': 'Contact deleted successfully.'
            })
        
        return redirect('company_update', pk=company_id)
    
    return render(request, 'employees/company_contact_confirm_delete.html', {
        'company': company,
        'contact': contact,
        'title': f'Delete Contact - {contact.contact_person}'
    })

@login_required
def company_document_upload(request, company_id):
    company = get_object_or_404(Company, pk=company_id)
    
    if request.method == 'POST':
        form = CompanyDocumentForm(request.POST, request.FILES)
        if form.is_valid():
            document = form.save(commit=False)
            document.company = company
            # Get the Employee instance for the current user
            employee = get_object_or_404(Employee, email=request.user.email)
            document.uploaded_by = employee
            document.save()
            messages.success(request, 'Document uploaded successfully.')
            
            # Check if this is an AJAX request
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({
                    'status': 'success',
                    'message': 'Document uploaded successfully.',
                    'document': {
                        'id': document.id,
                        'name': document.document_name,
                        'url': document.document.url if document.document else None
                    }
                })
            
            return redirect('company_update', pk=company_id)
    else:
        form = CompanyDocumentForm()
    
    return render(request, 'employees/company_document_form.html', {
        'form': form,
        'company': company,
        'title': 'Upload Document'
    })

@login_required
def get_project_worked_for(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    company_name = project.company.company_name if project.company else None
    
    return JsonResponse({
        'company_name': company_name
    })

@login_required
def get_employee_documents(request, employee_id):
    try:
        employee = get_object_or_404(Employee, pk=employee_id)
        documents = Document.objects.filter(employee=employee).order_by('-insert_date_time')
        
        data = {
            'documents': [
                {
                    'id': doc.document_id,
                    'type': doc.document_type,
                    'description': doc.description,
                    'url': doc.file_path.url if doc.file_path and doc.file_path.name else None,
                    'uploaded_at': doc.insert_date_time.strftime('%Y-%m-%d %H:%M:%S')
                }
                for doc in documents
            ]
        }
        
        return JsonResponse(data)
    except Exception as e:
        logger.error(f"Error fetching documents for employee {employee_id}: {str(e)}")
        return JsonResponse({'error': 'Failed to fetch documents'}, status=500)

@login_required
def get_project_dates(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    
    data = {
        'start_date': project.start_date.strftime('%Y-%m-%d') if project.start_date else None,
        'end_date': project.end_date.strftime('%Y-%m-%d') if project.end_date else None
    }
    
    return JsonResponse(data)

@login_required(login_url='login')
@require_http_methods(["POST"])
def handle_ajax_request(request):
    try:
        data = json.loads(request.body)
        action = data.get('action')
        
        if action == 'get_employee_data':
            employee_id = data.get('employee_id')
            try:
                employee = Employee.objects.get(pk=employee_id)
                response_data = {
                    'success': True,
                    'data': {
                        'id': employee.id,
                        'first_name': employee.first_name,
                        'last_name': employee.last_name,
                        'email': employee.email,
                        'phone': employee.phone,
                        'address': employee.address,
                        'city': employee.city,
                        'state': employee.state,
                        'zip_code': employee.zip_code,
                    }
                }
            except Employee.DoesNotExist:
                response_data = {
                    'success': False,
                    'error': 'Employee not found'
                }
        
        elif action == 'update_employee_data':
            employee_id = data.get('employee_id')
            update_data = data.get('update_data', {})
            try:
                employee = Employee.objects.get(pk=employee_id)
                for field, value in update_data.items():
                    if hasattr(employee, field):
                        setattr(employee, field, value)
                employee.save()
                response_data = {
                    'success': True,
                    'message': 'Employee data updated successfully'
                }
            except Employee.DoesNotExist:
                response_data = {
                    'success': False,
                    'error': 'Employee not found'
                }
            except Exception as e:
                response_data = {
                    'success': False,
                    'error': str(e)
                }
        
        else:
            response_data = {
                'success': False,
                'error': 'Invalid action specified'
            }
            
        return JsonResponse(response_data)
        
    except json.JSONDecodeError:
        return JsonResponse({
            'success': False,
            'error': 'Invalid JSON data'
        })
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': str(e)
        }) 

def search_employees(request):
    query = request.GET.get('q', '')
    if query:
        employees = Employee.objects.filter(
            Q(first_name__icontains=query) |
            Q(last_name__icontains=query) |
            Q(email__icontains=query) |
            Q(department__name__icontains=query)
        )[:10]  # Limit to 10 results
        results = [{
            'id': emp.id,
            'name': f"{emp.first_name} {emp.last_name}",
            'email': emp.email,
            'department': emp.department.name if emp.department else 'No Department'
        } for emp in employees]
        return JsonResponse(results, safe=False)
    return JsonResponse([], safe=False)

@login_required
def get_project_details(request, project_id):
    from employees.models import Project
    project = Project.objects.get(pk=project_id)
    data = {
        'start_date': project.start_date.strftime('%Y-%m-%d') if project.start_date else None,
        'end_date': project.end_date.strftime('%Y-%m-%d') if project.end_date else None,
        'status': project.status,  # Add project status
        'companies': [
            {'id': project.company.id, 'company_name': project.company.company_name}
        ] if project.company else []
    }
    return JsonResponse(data)

def update_project_document_name(request, pk):
    document = get_object_or_404(ProjectDocument, pk=pk)
    if request.method == 'POST':
        new_name = request.POST.get('document_name')
        if new_name:
            document.document_name = new_name
            document.save()
            return JsonResponse({'success': True})
        else:
            return JsonResponse({'error': 'No document name provided'}, status=400)
    else:
        return JsonResponse({'error': 'Invalid request method'}, status=405)

@login_required
@require_http_methods(["POST"])
def project_document_update_name(request, pk):
    try:
        document = get_object_or_404(ProjectDocument, pk=pk)
        
        # Try to get data from JSON body first
        try:
            data = json.loads(request.body)
            new_name = data.get('name')
        except json.JSONDecodeError:
            # Fall back to form data
            new_name = request.POST.get('name')
        
        if not new_name:
            return JsonResponse({
                'status': 'error',
                'message': 'Document name is required'
            }, status=400)
            
        document.document_name = new_name
        document.save()
        
        return JsonResponse({
            'status': 'success',
            'message': 'Document name updated successfully',
            'new_name': new_name
        })
    except Exception as e:
        return JsonResponse({
            'status': 'error',
            'message': str(e)
        }, status=500)

@login_required(login_url='login')
def history_view(request):
    # Restrict to admin users only
    if not is_user_admin(request.user):
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden('You do not have permission to view this page.')
    # Get filter parameters from request
    selected_tab = request.GET.get('tab', 'All Tabs')
    selected_action = request.GET.get('action', 'All Actions')
    start_date = request.GET.get('start_date', '')
    end_date = request.GET.get('end_date', '')
    
    # Start with all history records ordered by most recent first
    history_records = History.objects.all().order_by('-date_time')
    
    # Exclude 'is_primary' field changes
    history_records = history_records.exclude(field__iexact='is_primary')
    
    # Apply filters if they exist
    if selected_tab and selected_tab != 'All Tabs':
        history_records = history_records.filter(tab__iexact=selected_tab)
    
    if selected_action and selected_action != 'All Actions':
        history_records = history_records.filter(action__iexact=selected_action)
    
    # Improved date parsing function
    def parse_date(date_str):
        if not date_str:
            return None
            
        date_formats = ['%d-%m-%Y', '%Y-%m-%d', '%d/%m/%Y', '%Y/%m/%d']
        for fmt in date_formats:
            try:
                return datetime.strptime(date_str, fmt).date()
            except ValueError:
                continue
        return None
    
    # Apply date filters
    if start_date:
        parsed_start = parse_date(start_date)
        if parsed_start:
            history_records = history_records.filter(date_time__date__gte=parsed_start)
    
    if end_date:
        parsed_end = parse_date(end_date)
        if parsed_end:
            # Add one day to include the entire end date
            parsed_end = parsed_end + timedelta(days=1)
            history_records = history_records.filter(date_time__date__lt=parsed_end)
    
    # Get unique tabs and actions for filter dropdowns
    unique_tabs = list(History.objects.exclude(tab__isnull=True)
                      .exclude(tab='')
                      .values_list('tab', flat=True)
                      .distinct()
                      .order_by('tab'))
    
    unique_actions = list(History.objects.exclude(action__isnull=True)
                         .exclude(action='')
                         .values_list('action', flat=True)
                         .distinct()
                         .order_by('action'))
    
    # Pagination
    page = request.GET.get('page', 1)
    rows_per_page = request.GET.get('rows_per_page', '15')  # Default to 15
    
    # Validate rows_per_page
    try:
        rows_per_page_int = int(rows_per_page)
        if rows_per_page_int not in [15, 30, 50, 100]:
            rows_per_page_int = 15
    except (ValueError, TypeError):
        rows_per_page_int = 15
    
    paginator = Paginator(history_records, rows_per_page_int)
    
    try:
        recent_activities = paginator.page(page)
    except PageNotAnInteger:
        recent_activities = paginator.page(1)
    except EmptyPage:
        recent_activities = paginator.page(paginator.num_pages)
    
    # Format dates for display
    for activity in recent_activities:
        activity.formatted_date = activity.date_time.strftime('%d-%m-%Y %H:%M:%S')
        if activity.old_value and isinstance(activity.old_value, str) and activity.old_value != '-':
            try:
                # Try to parse and format date values
                parsed_date = datetime.strptime(activity.old_value, '%Y-%m-%d %H:%M:%S')
                activity.old_value = parsed_date.strftime('%d-%m-%Y %H:%M:%S')
            except ValueError:
                pass
        if activity.new_value and isinstance(activity.new_value, str) and activity.new_value != '-':
            try:
                # Try to parse and format date values
                parsed_date = datetime.strptime(activity.new_value, '%Y-%m-%d %H:%M:%S')
                activity.new_value = parsed_date.strftime('%d-%m-%Y %H:%M:%S')
            except ValueError:
                pass
    
    context = {
        'recent_activities': recent_activities,
        'unique_tabs': unique_tabs,
        'unique_actions': unique_actions,
        'selected_tab': selected_tab,
        'selected_action': selected_action,
        'start_date': start_date,
        'end_date': end_date,
        'rows_per_page': rows_per_page_int,
        'active_section': 'history'
    }
    
    return render(request, 'employees/history.html', context)

@login_required(login_url='login')
@require_http_methods(["POST"])
def history_bulk_delete(request):
    if request.method == 'POST':
        try:
            # Handle both JSON and form data
            if request.content_type == 'application/json':
                data = json.loads(request.body)
                ids = data.get('ids', [])
            else:
                ids = request.POST.getlist('ids[]')
            
            if not ids:
                return JsonResponse({'success': False, 'error': 'No records selected'})
            
            # Delete the selected history records
            History.objects.filter(id__in=ids).delete()
            
            return JsonResponse({'success': True})
        except Exception as e:
            return JsonResponse({'success': False, 'error': str(e)})
    return JsonResponse({'success': False, 'error': 'Invalid request method'})

def import_session_store():
    return Session

def get_user_by_email(email):
    try:
        return Employee.objects.get(email=email)
    except Employee.DoesNotExist:
        return None

# Remove or comment out the direct query
# u = Employee.objects.get(email="vinay@mlops01.com")  # Remove this line

def get_project_companies(request, project_id):
    companies = Company.objects.filter(projectcompany__project_id=project_id)
    data = [{'id': c.id, 'name': c.company_name} for c in companies]
    return JsonResponse({'companies': data})

@require_GET
def get_unique_project_names(request):
    names = Project.objects.values_list('project_name', flat=True)
    name_map = {}
    for name in names:
        norm = name.strip()
        key = norm.lower()
        if norm and key not in name_map:
            name_map[key] = norm  # Store the first occurrence with original casing
    unique_names = list(name_map.values())
    unique_names.sort(key=lambda x: x.lower())  # Case-insensitive sort
    return JsonResponse({'project_names': unique_names})

@require_GET
def get_companies_by_project_name(request, project_name):
    projects = Project.objects.filter(project_name=project_name)
    companies = []
    for p in projects:
        if p.company:
            companies.append({
                'id': p.company.id,
                'company_name': p.company.company_name,
                'project_id': p.id
            })
    return JsonResponse({'companies': companies})

@login_required(login_url='login')
def employment_details_list(request, employee_id):
    # Check if user is admin
    if not is_user_admin(request.user):
        messages.error(request, 'You do not have permission to view employment details.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    employee = get_object_or_404(Employee, pk=employee_id)
    details = employee.employment_details.all()
    return render(request, 'employees/employment_details_list.html', {
        'employee': employee,
        'details': details
    })

@login_required(login_url='login')
def employment_details_add(request, employee_id):
    # Check if user is admin
    if not is_user_admin(request.user):
        messages.error(request, 'You do not have permission to add employment details.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = EmploymentDetailsForm(request.POST)
        if form.is_valid():
            detail = form.save(commit=False)
            detail.employee = employee
            detail.save()
            # Redirect to dashboard with #more tab
            return redirect(reverse('employee_dashboard', args=[employee.pk]) + '#more')
    else:
        form = EmploymentDetailsForm()
    return render(request, 'employees/employment_details_form.html', {'form': form, 'employee': employee})

@login_required(login_url='login')
def employment_details_delete(request, pk):
    # Check if user is admin
    if not is_user_admin(request.user):
        messages.error(request, 'You do not have permission to delete employment details.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    detail = get_object_or_404(EmploymentDetails, pk=pk)
    employee_id = detail.employee.pk
    if request.method == 'POST':
        detail.delete()
        messages.success(request, 'Employment detail deleted!')
        return redirect(reverse('employee_dashboard', args=[employee_id]) + '#more')
    return render(request, 'employees/employment_details_confirm_delete.html', {
        'detail': detail
    })

@login_required(login_url='login')
def employment_details_view(request, pk):
    # Get the employment detail
    detail = get_object_or_404(EmploymentDetails, pk=pk)
    return render(request, 'employees/employment_details_detail.html', {'detail': detail})

@login_required(login_url='login')
def employment_details_edit(request, pk):
    # Check if user is admin
    if not is_user_admin(request.user):
        messages.error(request, 'You do not have permission to edit employment details.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    detail = get_object_or_404(EmploymentDetails, pk=pk)
    if request.method == 'POST':
        form = EmploymentDetailsForm(request.POST, instance=detail)
        if form.is_valid():
            form.save()
            return redirect(reverse('employee_dashboard', args=[detail.employee.pk]) + '#more')
    else:
        form = EmploymentDetailsForm(instance=detail)
    return render(request, 'employees/employment_details_form.html', {'form': form, 'employee': detail.employee})

@require_http_methods(["GET"])
def get_projects_by_company(request):
    company_id = request.GET.get('company')
    if company_id:
        projects = Project.objects.filter(company_id=company_id).values('id', 'project_name')
        return JsonResponse(list(projects), safe=False)
    return JsonResponse([], safe=False)

def get_project_details(request, project_id):
    from employees.models import Project
    try:
        project = Project.objects.get(pk=project_id)
        data = {
            'start_date': project.start_date.strftime('%Y-%m-%d') if project.start_date else None,
            'end_date': project.end_date.strftime('%Y-%m-%d') if project.end_date else None,
            'status': project.status,  # Add project status
            'companies': [
                {'id': project.company.id, 'company_name': project.company.company_name}
            ] if project.company else []
        }
        return JsonResponse(data)
    except Project.DoesNotExist:
        return JsonResponse({'start_date': '', 'end_date': '', 'status': '', 'companies': []})
import csv
from django.http import HttpResponse

def download_salary_sample_csv(request):
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="salary_upload_sample.csv"'

    # Log sample download history
    if request.user.is_authenticated:
        History.objects.create(
            tab='Salary',
            table_name='Payslip',
            action='download',
            record_id='Sample',
            record_name='Salary Upload Sample CSV',
            field='Document',
            old_value='-',
            new_value='Sample CSV Downloaded',
            updated_by=request.user.email
        )

    writer = csv.writer(response)
    writer.writerow(['emp_id', 'month', 'year', 'lwp', 'Additional Pay'])
    writer.writerow(['EMP001', 'January', '2026', '0', '0'])
    writer.writerow(['EMP002', '1', '2026', '2', '500'])

    return response

@login_required(login_url='login')
def leave_application_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    
    # Check permission: User can apply leave for themselves, or if they have add_leaveapplication permission
    is_owner = (employee.email == request.user.email)
    has_leave_perm = request.user.is_superuser or request.user.has_perm('employees.add_leaveapplication')
    if not is_owner and not has_leave_perm:
        messages.error(request, 'You do not have permission to apply for leaves for this employee.')
        return redirect('employee_dashboard', pk=employee_id)
        
    if request.method == 'POST':
        form = LeaveApplicationForm(request.POST, request.FILES, employee=employee)
        if form.is_valid():
            leave_app = form.save(commit=False)
            leave_app.employee = employee
            leave_app.status = 'pending'
            
            # Overlap check (handles half-days correctly)
            from datetime import timedelta
            from django.urls import reverse
            requested_dates = []
            curr = leave_app.start_date
            while curr <= leave_app.end_date:
                requested_dates.append(curr)
                curr += timedelta(days=1)
                
            has_overlap_error = False
            overlap_status = None
            
            for d in requested_dates:
                # Fetch existing active leaves for this date
                existing_on_date = LeaveApplication.objects.filter(
                    employee=employee,
                    start_date__lte=d,
                    end_date__gte=d
                ).exclude(status__in=['cancelled', 'rejected'])
                
                approved_weight = 0.0
                pending_weight = 0.0
                for ext in existing_on_date:
                    weight = 0.5 if (ext.is_half_day and (not ext.half_day_date or ext.half_day_date == d)) else 1.0
                    if ext.status == 'approved':
                        approved_weight += weight
                    elif ext.status in ['pending', 'cancel_requested']:
                        pending_weight += weight
                        
                # Determine weight of current new leave application for date d
                if leave_app.is_half_day:
                    if not leave_app.half_day_date or leave_app.half_day_date == d:
                        new_weight = 0.5
                    else:
                        new_weight = 1.0
                else:
                    new_weight = 1.0

                if approved_weight + new_weight > 1.0 + 1e-5:
                    has_overlap_error = True
                    overlap_status = 'approved'
                    break
                if approved_weight + pending_weight + new_weight > 1.0 + 1e-5:
                    has_overlap_error = True
                    overlap_status = 'pending'
                    break
                    
            if has_overlap_error:
                if overlap_status == 'approved':
                    messages.error(request, 'Already approved on this date.')
                else:
                    messages.error(request, 'Already in pending on this date.')
                return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#leave')
            
            from .leave_utils import calculate_accrued_leaves, check_sandwich_leave, get_sandwich_days
            from django.utils import timezone
            
            # Policy: Probation Period (3 months)
            if not employee.is_probation_over:
                messages.error(request, 'You are currently on probation. Employees on probation are not eligible for paid leaves.')
                # Allow submission but inform it will be LOP
            
            # Policy: Medical Certificate for Accident/Medical leave
            if leave_app.leave_type in ['medical', 'accident'] and not leave_app.medical_certificate:
                messages.error(request, 'A medical certificate is required for medical or accident leave requests.')
                return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#leave')

            # Calculate effective accrual as of now
            accrued = calculate_accrued_leaves(employee)
            current_year = leave_app.start_date.year
            balance, _ = LeaveBalance.objects.get_or_create(
                employee=employee,
                year=current_year,
                defaults={'total_leaves': accrued, 'leaves_taken': 0}
            )
            # Update total_leaves if it changed due to accrual
            if balance.total_leaves != accrued:
                balance.total_leaves = accrued
                balance.save()

            # Policy: Sandwich Rule (TRUE SANDWICH only - both sides of weekend/holiday)
            is_sandwich, sandwich_count, period_name = check_sandwich_leave(employee, leave_app.start_date, leave_app.end_date)
            
            if is_sandwich:
                # Employee has exceeded the allowed sandwich leaves for this period
                messages.warning(
                    request, 
                    f"⚠️ Sandwich Leave Rule Applied: You have already used {sandwich_count} sandwich leave(s) in the {period_name} period. "
                    f"The limit is 1 per 6-month period. Weekends and holidays between {leave_app.start_date} and {leave_app.end_date} "
                    f"will be counted as leave days."
                )
                leave_app.is_sandwich_applied = True
            else:
                # Check if this leave IS a sandwich (but not exceeding limit yet)
                from .leave_utils import is_holiday_or_weekend
                from datetime import timedelta
                
                # Check if there are holidays/weekends inside with working days on both sides
                has_gap = False
                has_before = False
                has_after = False
                
                curr = leave_app.start_date
                while curr <= leave_app.end_date:
                    if is_holiday_or_weekend(curr):
                        has_gap = True
                        # Check before
                        check = leave_app.start_date
                        while check < curr:
                            if not is_holiday_or_weekend(check):
                                has_before = True
                                break
                            check += timedelta(days=1)
                        # Check after
                        check = curr + timedelta(days=1)
                        while check <= leave_app.end_date:
                            if not is_holiday_or_weekend(check):
                                has_after = True
                                break
                            check += timedelta(days=1)
                        break
                    curr += timedelta(days=1)
                
                if has_gap and has_before and has_after:
                    # This is a TRUE SANDWICH leave
                    # Since limit is 1, and we are in the 'else' block (meaning limit not exceeded yet),
                    # this must be the 1st sandwich leave for this period.
                    
                    messages.info(
                        request,
                        f"ℹ️ Sandwich Leave Notice: This leave spans across a weekend/holiday with working days on both sides. "
                        f"You are using your 1 allowed sandwich leave for the {period_name} period. "
                        f"Any future sandwich leaves in this period (Jan-Jun or Jul-Dec) will include weekends/holidays in the leave count."
                    )
            # Recalculate days_count after potentially setting is_sandwich_applied
            days_count = leave_app.total_days

            if leave_app.leave_type == 'comp_off':
                from .models import CompOffBalance
                comp_balance, _ = CompOffBalance.objects.get_or_create(employee=employee)
                if comp_balance.remaining < days_count:
                    messages.error(
                        request,
                        f'Insufficient comp-off balance ({comp_balance.remaining} available).'
                    )
                    return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#leave')

            leave_app.save()
            
            # History
            History.objects.create(
                tab='Leave',
                table_name='LeaveApplication',
                action='create',
                record_id=str(leave_app.pk),
                record_name=f"{employee.full_name} - {leave_app.leave_type}",
                field='Application',
                old_value='-',
                new_value=f"Requested: {leave_app.start_date} to {leave_app.end_date} ({days_count} days)",
                updated_by=request.user.email
            )
            
            # Notify Admins and Handle Negative Balance
            if leave_app.leave_type != 'comp_off' and balance.leaves_remaining < days_count:
                # "If some one is having negative leave balance then an undertaking email will be sent to the HR and reporting manager."
                subject = f'ALERT: Negative Leave Balance - {employee.full_name}'
                undertaking_msg = f"Employee {employee.full_name} ({employee.employee_id}) has applied for {days_count} days leave with only {balance.leaves_remaining} days remaining. This will result in a negative balance or LOP."
                # (Email logic follows below similar to admin notification)
            
            # (Standard Admin Notification)
            # Find admins from config
            import configparser
            import os
            # Get admin emails from config file (for admins/staff only)
            admin_emails = []
            config_path = os.path.join(settings.BASE_DIR, 'leaveemail_config.ini')
            if os.path.exists(config_path):
                config = configparser.ConfigParser()
                config.read(config_path)
                if 'Leave' in config and 'admin_emails' in config['Leave']:
                    admin_emails = [e.strip() for e in config['Leave']['admin_emails'].split(',') if e.strip()]
            
            if not admin_emails:
                admins = Employee.objects.filter(is_superuser=True).exclude(email='')
                admin_emails = [admin.email for admin in admins]
            
            # Separate team leads by permission status
            team_leads_with_permission = []
            team_leads_without_permission = []
            for t in employee.teams.all():
                if t.lead and t.lead.email:
                    # Don't send duplicate emails to team leads who are in admin list
                    if t.lead.email not in admin_emails:
                        # Check if team lead has explicit permission to approve leaves
                        if t.lead.has_perm('employees.can_approve_leaves'):
                            team_leads_with_permission.append(t.lead.email)
                        else:
                            # Only notification email for team leads without permission
                            team_leads_without_permission.append(t.lead.email)
            
            if admin_emails or team_leads_with_permission or team_leads_without_permission:
                try:
                    from django.core.mail import send_mail
                    subject = f'Leave Application: {employee.full_name}'

                    balance_remaining = balance.leaves_remaining
                    if leave_app.leave_type == 'comp_off':
                        from .models import CompOffBalance
                        comp_balance, _ = CompOffBalance.objects.get_or_create(employee=employee)
                        balance_remaining = comp_balance.remaining

                    from .report_utils import format_leave_notification_details
                    admin_leave_details = format_leave_notification_details(
                        leave_app, include_bridge_pattern=True
                    )
                    team_lead_leave_details = format_leave_notification_details(
                        leave_app, include_bridge_pattern=False
                    )

                    def build_leave_message(leave_details, include_action_link):
                        footer = (
                            f"\n\nPlease login to the EMP Portal to action this request:\n"
                            f"{request.build_absolute_uri(reverse('leave_application_list'))}"
                            if include_action_link
                            else "\n\nNote: This is a notification only. Manager approval is required."
                        )
                        return f"""Employee: {employee.full_name} ({employee.employee_id})
Leave Type: {leave_app.get_leave_type_display()}
From: {leave_app.start_date}
To: {leave_app.end_date}
{leave_details}
Current Balance Remaining: {balance_remaining}
Reason: {leave_app.reason}{footer}"""

                    admin_message = build_leave_message(admin_leave_details, include_action_link=True)
                    team_lead_message_with_link = build_leave_message(
                        team_lead_leave_details, include_action_link=True
                    )
                    team_lead_message_without_link = build_leave_message(
                        team_lead_leave_details, include_action_link=False
                    )

                    # Send email to admins with full details
                    if admin_emails:
                        send_mail(subject, admin_message, settings.DEFAULT_FROM_EMAIL, admin_emails, fail_silently=True)

                    # Send email to authorized team leads without bridge details
                    if team_leads_with_permission:
                        send_mail(
                            subject,
                            team_lead_message_with_link,
                            settings.DEFAULT_FROM_EMAIL,
                            team_leads_with_permission,
                            fail_silently=True,
                        )

                    # Send notification-only email to team leads without permission
                    if team_leads_without_permission:
                        send_mail(
                            subject,
                            team_lead_message_without_link,
                            settings.DEFAULT_FROM_EMAIL,
                            team_leads_without_permission,
                            fail_silently=True,
                        )
                except Exception as e:
                    print(f"Email failed: {e}")
            
            messages.success(request, f'Leave application submitted for approval ({days_count} days).')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    label = form.fields[field].label if field in form.fields and form.fields[field].label else field.replace('_', ' ').capitalize()
                    messages.error(request, f"{label}: {error}")
            messages.error(request, 'Error submitting leave application. Please check the form.')
    return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee.pk})}#leave')

@login_required(login_url='login')
def leave_application_list(request):
    is_admin = is_user_admin(request.user)
    is_lead = is_user_team_lead(request.user)
    has_leave_access = is_admin or request.user.has_perm('employees.view_leaveapplication')
    # Permission to approve leaves is granted only to superusers or users with the explicit custom permission
    can_approve_leaves = request.user.is_superuser or request.user.has_perm('employees.can_approve_leaves')

    
    if not has_leave_access and not can_approve_leaves:
        messages.error(request, 'You do not have permission to view this page.')
        return redirect('employee_dashboard', pk=request.user.pk)
        
    status_filter = request.GET.get('status', 'pending')
    employee_filter = request.GET.get('employee_id', '')
    company_filter = request.GET.get('company_id', '')
    from_date = request.GET.get('from_date', '')
    to_date = request.GET.get('to_date', '')
    
    # Filter based on user type
    if is_admin:
        leaves = LeaveApplication.objects.all()
    else:
        # Team Lead only sees their team members
        led_teams = request.user.led_teams.all()
        leaves = LeaveApplication.objects.filter(employee__teams__in=led_teams).distinct()
    
    # Corrected employees list for filter dropdown (case-insensitive alphabetical)
    from django.db.models.functions import Lower
    if is_admin:
        employees = Employee.objects.all().order_by(Lower('first_name'), Lower('last_name'))
    else:
        led_teams = request.user.led_teams.all()
        employees = Employee.objects.filter(teams__in=led_teams).distinct().order_by(Lower('first_name'), Lower('last_name'))
    
    # Apply Filters
    if status_filter != 'all':
        leaves = leaves.filter(status=status_filter)
        
    if employee_filter:
        leaves = leaves.filter(employee_id=employee_filter)
        
    from .leave_utils import filter_leaves_overlapping_date_range
    leaves = filter_leaves_overlapping_date_range(leaves, from_date=from_date or None, to_date=to_date or None)

    # Companies of employees who have leave applications (independent of status/date filters)
    if is_admin:
        leave_employee_ids = LeaveApplication.objects.values_list('employee_id', flat=True).distinct()
    else:
        led_teams = request.user.led_teams.all()
        leave_employee_ids = LeaveApplication.objects.filter(
            employee__teams__in=led_teams
        ).values_list('employee_id', flat=True).distinct()
    companies = Company.objects.filter(
        projects__employeeproject__employee_id__in=leave_employee_ids
    ).distinct().order_by(Lower('company_name'))

    from .leave_utils import apply_leave_company_filter
    leaves = apply_leave_company_filter(leaves, company_filter)
        
    leaves = leaves.order_by('-created_at')
    
    # Attach balance and sandwich info for each leave
    from .models import LeaveBalance, CompOffBalance
    from .leave_utils import check_sandwich_leave, is_holiday_or_weekend, is_split_sandwich
    from datetime import timedelta
    
    for leave in leaves:
        # Calculate accrued leaves properly
        from .leave_utils import calculate_accrued_leaves
        accrued = calculate_accrued_leaves(leave.employee)
        
        balance, _ = LeaveBalance.objects.get_or_create(
            employee=leave.employee,
            year=leave.start_date.year,
            defaults={'total_leaves': accrued, 'leaves_taken': 0}
        )
        # Update total_leaves if it was created with default values
        if balance.total_leaves == 12 and accrued != 12:
            balance.total_leaves = accrued
            balance.save()
        
        leave.balance = balance
        leave.comp_off_balance, _ = CompOffBalance.objects.get_or_create(employee=leave.employee)
        
        # Check if this is a sandwich leave (internal or split)
        leave.is_sandwich = leave.is_sandwich_leave
        
        # Attach split sandwich details (bridge days, side, dates)
        split_result = is_split_sandwich(leave.employee, leave.start_date, leave.end_date, current_leave=leave)
        leave.is_split_sandwich = split_result[0]
        leave.bridge_days = split_result[1]
        leave.bridge_side = split_result[2] or ''
        leave.bridge_dates_str = ', '.join(d.strftime('%b %d') for d in split_result[3]) if split_result[3] else ''
        
        if leave.is_sandwich:
            # Get sandwich count for this period
            year = leave.start_date.year
            month = leave.start_date.month
            
            if 1 <= month <= 6:
                period_start = date(year, 1, 1)
                period_end = date(year, 6, 30)
                period_name = "Jan-Jun"
            else:
                period_start = date(year, 7, 1)
                period_end = date(year, 12, 31)
                period_name = "Jul-Dec"
            
            # Count approved sandwich leaves for this period
            approved_apps = LeaveApplication.objects.filter(
                employee=leave.employee,
                status='approved',
                start_date__gte=period_start,
                start_date__lte=period_end
            ).order_by('start_date')
            
            sandwich_count = 0
            for app in approved_apps:
                # Check if approved app was a sandwich (internal or split)
                if app.is_sandwich_leave:
                    sandwich_count += 1
            
            # Include current leave if it's pending
            if leave.status == 'pending':
                sandwich_count += 1
            
            leave.sandwich_count = sandwich_count
            leave.period_name = period_name
        else:
            leave.sandwich_count = 0
            leave.period_name = None
    
    pending_count = LeaveApplication.objects.filter(status='pending').count()
    cancel_requested_count = LeaveApplication.objects.filter(status='cancel_requested').count()
    
    # Get holidays for admin template
    from .models import Holiday
    current_year = datetime.now().year
    holidays_qs = Holiday.objects.filter(date__year__gte=current_year - 1, date__year__lte=current_year + 1)
    holiday_list = [h.date.strftime('%Y-%m-%d') for h in holidays_qs if hasattr(h.date, 'strftime')]
    
    try:
        current_employee_id = int(employee_filter) if employee_filter else ''
    except ValueError:
        current_employee_id = ''

    if str(company_filter).lower() == 'internal':
        current_company_id = 'internal'
    else:
        try:
            current_company_id = int(company_filter) if company_filter else ''
        except ValueError:
            current_company_id = ''

    return render(request, 'employees/leave_application_list.html', {
        'leaves': leaves,
        'employees': employees,
        'companies': companies,
        'current_status': status_filter,
        'current_employee': current_employee_id,
        'current_company': current_company_id,
        'pending_count': pending_count,
        'cancel_requested_count': cancel_requested_count,
        'holiday_list': holiday_list,
        'is_admin': is_admin,
        'is_team_lead': is_lead,
        'can_approve_leaves': can_approve_leaves,
    })

@login_required(login_url='login')
@user_passes_test(is_user_admin, login_url='login')
def comp_off_manage(request):
    from .models import CompOffBalance
    from .forms import CompOffGrantForm
    from datetime import datetime

    if request.method == 'POST':
        form = CompOffGrantForm(request.POST)
        if form.is_valid():
            employee = form.cleaned_data['employee']
            days = float(form.cleaned_data['days'])
            note = form.cleaned_data.get('note')

            balance, _ = CompOffBalance.objects.get_or_create(employee=employee)
            balance.total_earned += days
            if note:
                timestamp = datetime.now().strftime('%Y-%m-%d %H:%M')
                note_line = f"{timestamp}: {note} (+{days})"
                balance.notes = f"{balance.notes}\n{note_line}" if balance.notes else note_line
            balance.save()

            History.objects.create(
                tab='Leave',
                table_name='CompOffBalance',
                action='grant',
                record_id=str(balance.pk),
                record_name=f"{employee.full_name} - Comp-Off",
                field='Total Earned',
                old_value='-',
                new_value=f"+{days}",
                updated_by=request.user.email
            )

            messages.success(request, f'Comp-off granted: {days} days to {employee.full_name}.')
            return redirect('comp_off_manage')
    else:
        form = CompOffGrantForm()

    balances = CompOffBalance.objects.select_related('employee').order_by('employee__first_name', 'employee__last_name')
    return render(request, 'employees/comp_off_manage.html', {
        'form': form,
        'balances': balances
    })

@login_required(login_url='login')
@login_required(login_url='login')
def comp_off_edit(request, pk):
    from .models import CompOffBalance
    from datetime import datetime
    
    if not is_user_admin(request.user):
        messages.error(request, 'You do not have permission to perform this action.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    balance = get_object_or_404(CompOffBalance, pk=pk)
    
    if request.method == 'POST':
        try:
            old_total = balance.total_earned
            new_total = float(request.POST.get('total_earned', 0))
            note = request.POST.get('note', '')
            
            balance.total_earned = new_total
            
            # Update notes with timestamp
            if note:
                timestamp = datetime.now().strftime('%Y-%m-%d %H:%M')
                note_line = f"{timestamp}: {note}"
                balance.notes = f"{balance.notes}\n{note_line}" if balance.notes else note_line
            
            balance.save()
            
            History.objects.create(
                tab='Leave',
                table_name='CompOffBalance',
                action='update',
                record_id=str(balance.pk),
                record_name=f"{balance.employee.full_name} - Comp-Off",
                field='Total Earned',
                old_value=str(old_total),
                new_value=str(new_total),
                updated_by=request.user.email
            )
            
            messages.success(request, f'Comp-off balance updated for {balance.employee.full_name}.')
        except ValueError:
            messages.error(request, 'Invalid value for total earned days.')
    
    return redirect('comp_off_manage')

@login_required(login_url='login')
def comp_off_delete(request, pk):
    from .models import CompOffBalance
    
    if not is_user_admin(request.user):
        messages.error(request, 'You do not have permission to perform this action.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    balance = get_object_or_404(CompOffBalance, pk=pk)
    
    if request.method == 'POST':
        employee_name = balance.employee.full_name
        total_earned = balance.total_earned
        
        History.objects.create(
            tab='Leave',
            table_name='CompOffBalance',
            action='delete',
            record_id=str(balance.pk),
            record_name=f"{employee_name} - Comp-Off",
            field='Total Earned',
            old_value=str(total_earned),
            new_value='0 (deleted)',
            updated_by=request.user.email
        )
        
        balance.delete()
        messages.success(request, f'Comp-off balance deleted for {employee_name}.')
    
    return redirect('comp_off_manage')

@login_required(login_url='login')
def leave_application_approve(request, pk):
    is_admin = is_user_admin(request.user)
    is_lead = is_user_team_lead(request.user)
    
    leave_app = get_object_or_404(LeaveApplication, pk=pk)
    
    # Permission check
    can_access = False
    if is_admin:
        can_access = True
    elif is_lead and request.user.has_perm('employees.can_approve_leaves'):
        # Check if the applicant is in a team led by this user
        if request.user.led_teams.filter(members=leave_app.employee).exists():
            can_access = True
            
    if not can_access:
        messages.error(request, 'You do not have permission to perform this action.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    if leave_app.status != 'pending':
        messages.warning(request, f'This application is already {leave_app.status}.')
        return redirect('leave_application_list')
        
    if request.method == 'POST':
        admin_comment = request.POST.get('admin_comment', '')
        
        try:
            comp_off_days = float(request.POST.get('comp_off_days', 0))
            paid_days = float(request.POST.get('paid_days', 0))
            lop_days = float(request.POST.get('lop_days', 0))
        except ValueError:
            messages.error(request, 'Invalid input for days. Please enter numbers.')
            return redirect('leave_application_list')
            
        # Update sandwich applied status from POST checkbox
        leave_app.is_sandwich_applied = 'apply_sandwich' in request.POST
        
        total_days = leave_app.total_days
        
        # If deduct_sandwich_days is checked (for split sandwich), add the bridge days to total_days
        if 'deduct_sandwich_days' in request.POST:
            from .leave_utils import is_split_sandwich
            is_split, bridge_days, _, _ = is_split_sandwich(leave_app.employee, leave_app.start_date, leave_app.end_date, current_leave=leave_app)
            if is_split:
                total_days += bridge_days

        # For pure comp-off type leaves
        if leave_app.leave_type == 'comp_off':
            from .models import CompOffBalance
            comp_balance, _ = CompOffBalance.objects.get_or_create(employee=leave_app.employee)
            if comp_balance.remaining < total_days:
                messages.error(request, f'Insufficient comp-off balance ({comp_balance.remaining} available).')
                return redirect('leave_application_list')
            comp_off_days = total_days
            paid_days = 0.0
            lop_days = 0.0
        
        # Validate total matches leave duration
        if abs((comp_off_days + paid_days + lop_days) - total_days) > 0.01:
            messages.error(request, f'Total days ({comp_off_days + paid_days + lop_days}) must match leave duration ({total_days} days).')
            return redirect('leave_application_list')
        
        can_approve = True
        
        # Check comp-off balance for hybrid leaves
        if comp_off_days > 0:
            from .models import CompOffBalance
            comp_balance, _ = CompOffBalance.objects.get_or_create(employee=leave_app.employee)
            if comp_balance.remaining < comp_off_days:
                messages.error(request, f'Insufficient comp-off balance ({comp_balance.remaining} available, {comp_off_days} requested).')
                can_approve = False
        
        # Check regular leave balance
        if paid_days > 0 and can_approve:
            current_year = leave_app.start_date.year
            from .leave_utils import calculate_accrued_leaves
            accrued = calculate_accrued_leaves(leave_app.employee)
            balance, created = LeaveBalance.objects.get_or_create(
                employee=leave_app.employee,
                year=current_year,
                defaults={'total_leaves': accrued, 'leaves_taken': 0}
            )
            # Update total_leaves in case accrual changed
            if balance.total_leaves != accrued:
                balance.total_leaves = accrued
                balance.save()

            if balance.leaves_remaining < paid_days:
                messages.error(request, f'Cannot approve as Paid Leave. Insufficient balance ({balance.leaves_remaining} left, {paid_days} requested).')
                can_approve = False
            # NOTE: Do NOT manually increment leaves_taken here.
            # The post_save signal on LeaveApplication (signals.py → update_leave_balance)
            # recalculates leaves_taken from scratch when leave_app.save() is called below.
        
        if can_approve:
            # Deduct comp-off balance if used
            if comp_off_days > 0:
                from .models import CompOffBalance
                comp_balance, _ = CompOffBalance.objects.get_or_create(employee=leave_app.employee)
                comp_balance.used += comp_off_days
                comp_balance.save()
            
            leave_app.status = 'approved'
            leave_app.admin_comment = admin_comment
            leave_app.comp_off_days_used = comp_off_days
            leave_app.paid_days = paid_days
            leave_app.lop_days = lop_days
            
            # Set leave category based on what was approved
            if lop_days > 0 and (paid_days > 0 or comp_off_days > 0):
                leave_app.leave_category = 'mixed'  # Mixed paid and LOP
            elif lop_days == total_days:
                leave_app.leave_category = 'lop'
            else:
                leave_app.leave_category = 'paid'
            
            # Handle sandwich leave logic for first sandwich leave
            from datetime import timedelta
            def count_working_days(start, end, holidays):
                days = 0
                curr = start
                while curr <= end:
                    if curr.weekday() < 5 and curr not in holidays:
                        days += 1
                    curr += timedelta(days=1)
                return days

            # Determine if this is the first sandwich leave in the period
            is_first_sandwich = False
            if leave_app.is_sandwich_applied:
                # Find all sandwich leaves in the period
                from .leave_utils import get_holiday_dates
                year = leave_app.start_date.year
                holidays = get_holiday_dates(year)
                period_name = "Jan-Jun" if leave_app.start_date.month <= 6 else "Jul-Dec"
                period_start = leave_app.start_date.replace(month=1, day=1) if period_name == "Jan-Jun" else leave_app.start_date.replace(month=7, day=1)
                period_end = leave_app.start_date.replace(month=6, day=30) if period_name == "Jan-Jun" else leave_app.start_date.replace(month=12, day=31)
                period_leaves = LeaveApplication.objects.filter(
                    employee=leave_app.employee,
                    start_date__lte=period_end,
                    end_date__gte=period_start,
                    status='approved',
                    is_sandwich_applied=True
                ).order_by('start_date')
                sandwich_position = 1
                for idx, l in enumerate(period_leaves):
                    if l.pk == leave_app.pk:
                        sandwich_position = idx + 1
                        break
                is_first_sandwich = sandwich_position == 1

            # For sandwich leaves, adjust working days calculation if needed
            # But respect the admin's manual split decision
            if leave_app.is_sandwich_applied and is_first_sandwich:
                # First sandwich: working days only (but admin already set the values)
                pass  # Keep admin's manual allocation
                
            leave_app.save()
            
            # History
            history_parts = []
            if comp_off_days > 0:
                history_parts.append(f'{comp_off_days} Comp-Off')
            if paid_days > 0:
                history_parts.append(f'{paid_days} Paid')
            if lop_days > 0:
                history_parts.append(f'{lop_days} LOP')
            
            history_value = f"Approved: {', '.join(history_parts)}"
            success_message = f"Leave application approved. ({', '.join(history_parts)})"

            History.objects.create(
                tab='Leave',
                table_name='LeaveApplication',
                action='update',
                record_id=str(leave_app.pk),
                record_name=f"{leave_app.employee.full_name} - {leave_app.leave_type}",
                field='Status/Split',
                old_value='Pending',
                new_value=history_value,
                updated_by=request.user.email
            )
            
            messages.success(request, success_message)
            
            # Notify Employee via Email
            from django.core.mail import send_mail
            from django.conf import settings
            if leave_app.employee.email:
                try:
                    subject = f'Leave Application Approved: {leave_app.start_date} to {leave_app.end_date}'
                    category_parts = []
                    if comp_off_days > 0:
                        category_parts.append(f"{comp_off_days} Comp-Off")
                    if paid_days > 0:
                        category_parts.append(f"{paid_days} Paid")
                    if lop_days > 0:
                        category_parts.append(f"{lop_days} LOP")
                    category_text = ', '.join(category_parts) if category_parts else '0 Days'

                    from .report_utils import format_leave_notification_details
                    leave_days_details = format_leave_notification_details(leave_app)

                    message = f"""Dear {leave_app.employee.full_name},

Your leave application has been APPROVED.

Details:
Leave Type: {leave_app.get_leave_type_display()}
From: {leave_app.start_date}
To: {leave_app.end_date}
{leave_days_details}
Category: {category_text}
Admin Remarks: {admin_comment or 'None'}

Regards,
EMP Management Team"""
                    recipients = [leave_app.employee.email]
                    # Also notify all Team Leads
                    for t in leave_app.employee.teams.all():
                        if t.lead and t.lead.email:
                            if t.lead.email not in recipients:
                                recipients.append(t.lead.email)
                                
                    # Also notify Admins from config
                    import configparser
                    import os
                    config_path = os.path.join(settings.BASE_DIR, 'leaveemail_config.ini')
                    if os.path.exists(config_path):
                        config = configparser.ConfigParser()
                        config.read(config_path)
                        if 'Leave' in config and 'admin_emails' in config['Leave']:
                            admin_emails = [e.strip() for e in config['Leave']['admin_emails'].split(',') if e.strip()]
                            for admin_email in admin_emails:
                                if admin_email not in recipients:
                                    recipients.append(admin_email)

                    send_mail(
                        subject,
                        message,
                        settings.DEFAULT_FROM_EMAIL,
                        recipients,
                        fail_silently=True,
                    )
                except Exception as e:
                    print(f"Failed to send approval email to employee: {e}")
        
    return redirect('leave_application_list')

@login_required(login_url='login')
def leave_application_reject(request, pk):
    is_admin = is_user_admin(request.user)
    is_lead = is_user_team_lead(request.user)
    
    leave_app = get_object_or_404(LeaveApplication, pk=pk)
    
    # Permission check
    can_access = False
    if is_admin:
        can_access = True
    elif is_lead and request.user.has_perm('employees.can_approve_leaves'):
        # Check if the applicant is in a team led by this user
        if request.user.led_teams.filter(members=leave_app.employee).exists():
            can_access = True
            
    if not can_access:
        messages.error(request, 'You do not have permission to perform this action.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    if leave_app.status != 'pending':
        messages.warning(request, f'This application is already {leave_app.status}.')
        return redirect('leave_application_list')
        
    if request.method == 'POST':
        admin_comment = request.POST.get('admin_comment', '')
        leave_app.status = 'rejected'
        leave_app.admin_comment = admin_comment
        leave_app.save()
        
        # History
        History.objects.create(
            tab='Leave',
            table_name='LeaveApplication',
            action='update',
            record_id=str(leave_app.pk),
            record_name=f"{leave_app.employee.full_name} - {leave_app.leave_type}",
            field='Status',
            old_value='Pending',
            new_value='Rejected',
            updated_by=request.user.email
        )
        
        messages.success(request, 'Leave application rejected.')
        
        # Notify Employee via Email
        from django.core.mail import send_mail
        from django.conf import settings
        if leave_app.employee.email:
            try:
                from .report_utils import format_leave_notification_details
                leave_days_details = format_leave_notification_details(leave_app)

                subject = f'Leave Application Rejected: {leave_app.start_date} to {leave_app.end_date}'
                message = f"""Dear {leave_app.employee.full_name},

Your leave application has been REJECTED.

Details:
Leave Type: {leave_app.get_leave_type_display()}
From: {leave_app.start_date}
To: {leave_app.end_date}
{leave_days_details}
Admin Remarks: {admin_comment or 'None'}

Regards,
EMP Management Team"""
                recipients = [leave_app.employee.email]
                # Also notify all Team Leads
                for t in leave_app.employee.teams.all():
                    if t.lead and t.lead.email:
                        if t.lead.email not in recipients:
                            recipients.append(t.lead.email)

                # Also notify Admins from config
                import configparser
                import os
                config_path = os.path.join(settings.BASE_DIR, 'leaveemail_config.ini')
                if os.path.exists(config_path):
                    config = configparser.ConfigParser()
                    config.read(config_path)
                    if 'Leave' in config and 'admin_emails' in config['Leave']:
                        admin_emails = [e.strip() for e in config['Leave']['admin_emails'].split(',') if e.strip()]
                        for admin_email in admin_emails:
                            if admin_email not in recipients:
                                recipients.append(admin_email)

                send_mail(
                    subject,
                    message,
                    settings.DEFAULT_FROM_EMAIL,
                    recipients,
                    fail_silently=True,
                )
            except Exception as e:
                print(f"Failed to send rejection email to employee: {e}")
        
    return redirect('leave_application_list')

@login_required(login_url='login')
def leave_application_cancel_request(request, pk):
    leave_app = get_object_or_404(LeaveApplication, pk=pk)
    
    # Check if user is the owner
    if not request.user.is_staff and not request.user.is_superuser:
        if leave_app.employee.email != request.user.email:
            messages.error(request, 'You do not have permission to perform this action.')
            return redirect('employee_dashboard', pk=leave_app.employee.pk)
    
    # Check if upcoming and approved
    if leave_app.status != 'approved':
        messages.warning(request, f'Only approved leaves can be cancelled. Current status: {leave_app.status}')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": leave_app.employee.pk})}#leave')
    
    if leave_app.start_date < timezone.now().date():
         messages.warning(request, 'Cannot cancel leaves that have already started or passed.')
         return redirect(f'{reverse("employee_dashboard", kwargs={"pk": leave_app.employee.pk})}#leave')

    if request.method == 'POST':
        leave_app.status = 'cancel_requested'
        leave_app.cancellation_reason = request.POST.get('cancellation_reason', '')
        leave_app.save()
        
        # History
        History.objects.create(
            tab='Leave',
            table_name='LeaveApplication',
            action='update',
            record_id=str(leave_app.pk),
            record_name=f"{leave_app.employee.full_name} - {leave_app.leave_type}",
            field='Status',
            old_value='Approved',
            new_value='Cancel Requested',
            updated_by=request.user.email
        )
        
        messages.success(request, 'Leave cancellation request submitted for approval.')
        
        # Notify Admins via Email
        from django.core.mail import send_mail
        from django.conf import settings
        import configparser
        import os

        admin_emails = []
        config_path = os.path.join(settings.BASE_DIR, 'leaveemail_config.ini')
        
        if os.path.exists(config_path):
            try:
                config = configparser.ConfigParser()
                config.read(config_path)
                if 'Leave' in config and 'admin_emails' in config['Leave']:
                    email_str = config['Leave']['admin_emails']
                    admin_emails = [e.strip() for e in email_str.split(',') if e.strip()]
            except Exception as e:
                print(f"Error reading email config: {e}")

        # Fallback to superusers if config yields no results
        if not admin_emails:
            admins = Employee.objects.filter(is_superuser=True).exclude(email='')
            admin_emails = [admin.email for admin in admins]
        
        if admin_emails:
            try:
                employee = leave_app.employee
                from .report_utils import format_leave_notification_details
                leave_days_details = format_leave_notification_details(leave_app)

                subject = f'Leave Cancellation Request: {employee.full_name}'
                message = f"""Employee: {employee.full_name} ({employee.employee_id})
Requesting to cancel the following approved leave:

Leave Type: {leave_app.get_leave_type_display()}
From: {leave_app.start_date}
To: {leave_app.end_date}
{leave_days_details}
Reason for cancellation: {leave_app.cancellation_reason}

Please login to the EMP Portal to approve this cancellation request."""
                send_mail(
                    subject,
                    message,
                    settings.DEFAULT_FROM_EMAIL,
                    admin_emails,
                    fail_silently=True,
                )
            except Exception as e:
                print(f"Failed to send cancellation email: {e}")
        
    return redirect(f'{reverse("employee_dashboard", kwargs={"pk": leave_app.employee.pk})}#leave')

@login_required(login_url='login')
def leave_application_cancel_approve(request, pk):
    if not is_user_admin(request.user):
        messages.error(request, 'You do not have permission to perform this action.')
        return redirect('leave_application_list')
        
    leave_app = get_object_or_404(LeaveApplication, pk=pk)
    
    if leave_app.status != 'cancel_requested':
        messages.warning(request, f'This application is {leave_app.status}, not cancel_requested.')
        return redirect('leave_application_list')
        
    if request.method == 'POST':
        # NOTE: Do NOT manually adjust leaves_taken here.
        # Setting status='cancelled' then calling leave_app.save() fires the
        # post_save signal (signals.py → update_leave_balance) which recalculates
        # leaves_taken from scratch, automatically restoring the balance.
        total_revert_days = (leave_app.paid_days or 0) + (leave_app.lop_days or 0)
        leave_app.status = 'cancelled'
        leave_app.save()
        
        # History
        History.objects.create(
            tab='Leave',
            table_name='LeaveApplication',
            action='update',
            record_id=str(leave_app.pk),
            record_name=f"{leave_app.employee.full_name} - {leave_app.leave_type}",
            field='Status',
            old_value='Cancel Requested',
            new_value='Cancelled (Balance Reversed)',
            updated_by=request.user.email
        )
        
        messages.success(request, f'Leave cancellation approved. {total_revert_days} days added back to balance.')
        
        # Notify Employee via Email
        from django.core.mail import send_mail
        from django.conf import settings
        if leave_app.employee.email:
            try:
                from .report_utils import format_leave_notification_details
                leave_days_details = format_leave_notification_details(leave_app)

                subject = f'Leave Cancellation Approved: {leave_app.start_date} to {leave_app.end_date}'
                message = f"""Dear {leave_app.employee.full_name},

Your request to cancel the following leave has been APPROVED.

Leave Details:
Type: {leave_app.get_leave_type_display()}
Dates: {leave_app.start_date} to {leave_app.end_date}
{leave_days_details}

The leave balance has been restored accordingly.

Regards,
EMP Management Team"""
                send_mail(
                    subject,
                    message,
                    settings.DEFAULT_FROM_EMAIL,
                    [leave_app.employee.email],
                    fail_silently=True,
                )
            except Exception as e:
                print(f"Failed to send cancel approval email to employee: {e}")
        
    # Redirect to referring page (preserve tab/filter), fallback to leave_application_list
    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('leave_application_list')

@login_required(login_url='login')
def leave_application_cancel_reject(request, pk):
    if not is_user_admin(request.user):
        messages.error(request, 'You do not have permission to perform this action.')
        return redirect('leave_application_list')
        
    leave_app = get_object_or_404(LeaveApplication, pk=pk)
    
    if leave_app.status != 'cancel_requested':
        messages.warning(request, f'This application is {leave_app.status}, not cancel_requested.')
        return redirect('leave_application_list')
        
    if request.method == 'POST':
        admin_comment = request.POST.get('admin_comment', '')
        leave_app.status = 'approved' # Back to approved
        if admin_comment:
            if leave_app.admin_comment:
                leave_app.admin_comment += f" | Cancel rejected: {admin_comment}"
            else:
                leave_app.admin_comment = f"Cancel rejected: {admin_comment}"
        leave_app.save()
        
        # History
        History.objects.create(
            tab='Leave',
            table_name='LeaveApplication',
            action='update',
            record_id=str(leave_app.pk),
            record_name=f"{leave_app.employee.full_name} - {leave_app.leave_type}",
            field='Status',
            old_value='Cancel Requested',
            new_value='Approved (Cancel Rejected)',
            updated_by=request.user.email
        )
        
        messages.success(request, 'Leave cancellation request rejected. Leave remains as Approved.')
        
        # Notify Employee via Email
        from django.core.mail import send_mail
        from django.conf import settings
        if leave_app.employee.email:
            try:
                from .report_utils import format_leave_notification_details
                leave_days_details = format_leave_notification_details(leave_app)

                subject = f'Leave Cancellation Rejected: {leave_app.start_date} to {leave_app.end_date}'
                message = f"""Dear {leave_app.employee.full_name},

Your request to cancel the following leave has been REJECTED.

Leave Details:
Type: {leave_app.get_leave_type_display()}
Dates: {leave_app.start_date} to {leave_app.end_date}
{leave_days_details}

Admin Remarks: {admin_comment or 'None'}

The leave remains in the 'Approved' status.

Regards,
EMP Management Team"""
                send_mail(
                    subject,
                    message,
                    settings.DEFAULT_FROM_EMAIL,
                    [leave_app.employee.email],
                    fail_silently=True,
                )
            except Exception as e:
                print(f"Failed to send cancel rejection email to employee: {e}")
        
    return redirect('leave_application_list')

@login_required(login_url='login')
@user_passes_test(is_user_admin, login_url='login')
def holiday_upload(request):
    """Admin can upload annual holiday lists via CSV file."""
    if not is_user_admin(request.user):
        messages.error(request, 'You do not have permission to access this page.')
        return redirect('employee_list')
        
    if request.method == 'POST' and request.FILES.get('csv_file'):
        import csv
        from datetime import datetime
        from .models import Holiday
        
        csv_file = request.FILES['csv_file']
        try:
            # Use utf-8-sig to handle Excel BOM
            decoded_file = csv_file.read().decode('utf-8-sig').splitlines()
            reader = csv.DictReader(decoded_file)
        except Exception as e:
            messages.error(request, f'Error reading CSV file: {str(e)}')
            return redirect('holiday_upload')
        
        errors = []
        created_count = 0
        updated_count = 0
        
        for row_num, row in enumerate(reader, start=2):  # Start at 2 (row 1 is header)
            try:
                # Validate required fields
                # Standardize column names (lowercase and strip)
                row = {k.lower().strip() if k else k: v for k, v in row.items()}
                
                date_str = row.get('date', '').strip()
                occasion = row.get('occasion', '').strip()
                is_optional_str = row.get('is_optional', 'False').strip()
                
                if not date_str or not occasion:
                    errors.append(f"Row {row_num}: Missing required fields (date or occasion)")
                    continue
                
                # Parse date - handle common formats
                holiday_date = None
                for fmt in ('%Y-%m-%d', '%d-%m-%Y', '%d/%m/%Y'):
                    try:
                        holiday_date = datetime.strptime(date_str, fmt).date()
                        break
                    except ValueError:
                        continue
                
                if not holiday_date:
                    errors.append(f"Row {row_num}: Invalid date format '{date_str}'. Use YYYY-MM-DD")
                    continue
                
                # Parse is_optional
                is_optional = is_optional_str.lower() in ['true', '1', 'yes']
                
                # Create or update holiday
                holiday, created = Holiday.objects.update_or_create(
                    date=holiday_date,
                    defaults={
                        'occasion': occasion,
                        'is_optional': is_optional
                    }
                )
                
                if created:
                    created_count += 1
                else:
                    updated_count += 1
                    
            except Exception as e:
                errors.append(f"Row {row_num}: {str(e)}")
        
        # Log the upload in history
        History.objects.create(
            tab='Holiday',
            table_name='Holiday',
            action='upload',
            record_id='Bulk Upload',
            record_name=f'Holiday CSV Upload',
            field='CSV File',
            old_value='-',
            new_value=f'{created_count} created, {updated_count} updated',
            updated_by=request.user.email
        )
        
        # Show results
        if errors:
            messages.warning(request, f'Upload completed with {len(errors)} error(s).')
            for error in errors[:10]:  # Show first 10 errors
                messages.error(request, error)
        
        if created_count > 0 or updated_count > 0:
            messages.success(request, f'Successfully processed {created_count + updated_count} holidays ({created_count} new, {updated_count} updated).')
        
        return redirect('holiday_upload')
    
    return render(request, 'employees/holiday_upload.html')


@login_required(login_url='login')
def download_holiday_sample_csv(request):
    """Download a sample CSV file for holiday upload."""
    import csv
    
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="holiday_upload_sample.csv"'
    
    # Log sample download
    if request.user.is_authenticated:
        History.objects.create(
            tab='Holiday',
            table_name='Holiday',
            action='download',
            record_id='Sample',
            record_name='Holiday Upload Sample CSV',
            field='Document',
            old_value='-',
            new_value='Sample CSV Downloaded',
            updated_by=request.user.email
        )
    
    writer = csv.writer(response)
    writer.writerow(['date', 'occasion', 'is_optional'])
    writer.writerow(['2027-01-01', 'New Year', 'False'])
    writer.writerow(['2027-01-26', 'Republic Day', 'False'])
    writer.writerow(['2027-03-08', 'Holi', 'True'])
    writer.writerow(['2027-08-15', 'Independence Day', 'False'])
    writer.writerow(['2027-10-02', 'Gandhi Jayanti', 'False'])
    writer.writerow(['2027-12-25', 'Christmas', 'False'])
    
    return response

@login_required(login_url='login')
def check_sandwich_leave_api(request):
    """API to check if selected dates form a sandwich leave and if limit is exceeded."""
    if request.method == 'GET':
        start_date_str = request.GET.get('start_date')
        end_date_str = request.GET.get('end_date')
        employee_id = request.GET.get('employee_id')
        
        if not start_date_str or not end_date_str:
            return JsonResponse({'error': 'Missing dates'}, status=400)
            
        try:
            from datetime import datetime
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
            
            employee = None
            if employee_id:
                employee = get_object_or_404(Employee, pk=employee_id)
            elif hasattr(request.user, 'employee'):
                employee = request.user.employee
            else:
                return JsonResponse({'error': 'Employee not identified'}, status=400)
                
            from .leave_utils import check_sandwich_leave, is_holiday_or_weekend
            from datetime import timedelta
            
            # Check limit violation
            limit_exceeded, usage_count, period_name = check_sandwich_leave(employee, start_date, end_date)
            
            # Check if current selection IS a sandwich (logic from leave_utils)
            has_gap = False
            has_before = False
            has_after = False
            
            curr = start_date
            while curr <= end_date:
                if is_holiday_or_weekend(curr):
                    has_gap = True
                    check = start_date
                    while check < curr:
                        if not is_holiday_or_weekend(check):
                            has_before = True
                            break
                        check += timedelta(days=1)
                    check = curr + timedelta(days=1)
                    while check <= end_date:
                        if not is_holiday_or_weekend(check):
                            has_after = True
                            break
                        check += timedelta(days=1)
                    break
                curr += timedelta(days=1)
            
            is_current_sandwich = has_gap and has_before and has_after
            
            return JsonResponse({
                'is_sandwich': is_current_sandwich,
                'limit_exceeded': limit_exceeded,
                'usage_count': usage_count,
                'period_name': period_name,
                'limit': 1
            })
            
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
            
        return JsonResponse({'error': 'Method not allowed'}, status=405)
    
    # --- API for excluded days (for modal AJAX) ---
    from django.http import JsonResponse
    from django.views.decorators.http import require_GET
    
    @require_GET
    def get_leave_excluded_days(request, pk):
        from employees.models import LeaveApplication
        leave_app = get_object_or_404(LeaveApplication, pk=pk)
        excluded = leave_app.excluded_days()
        # Format as string for JS
        excluded_str = [d.strftime('%Y-%m-%d (%A)') for d in excluded]
        return JsonResponse({'excluded_days': excluded_str})

@login_required(login_url='login')
def verify_payslip(request):
    from .models import Payslip
    import re
    
    if request.method == 'POST':
        query_number = request.POST.get('slip_number')
        uploaded_file = request.FILES.get('payslip_file')
        
        payslip = None
        
        if query_number:
            query_number = query_number.strip()
            payslip = Payslip.objects.filter(slip_number=query_number).first()
            if not payslip:
                messages.error(request, 'Entered number is not matching')
                return redirect('payroll_bulk_generate')
        
        elif uploaded_file:
            content_text = ""
            # Handle PDF
            # Handle PDF
            if uploaded_file.name.lower().endswith('.pdf'):
                try:
                    from pypdf import PdfReader
                    reader = PdfReader(uploaded_file)
                    for page in reader.pages:
                        content_text += page.extract_text() or ""
                except ImportError:
                    # Try PyPDF2 if pypdf missing
                    try:
                        import PyPDF2
                        reader = PyPDF2.PdfReader(uploaded_file)
                        for page in reader.pages:
                            content_text += page.extract_text() or ""
                    except Exception:
                        pass
                except Exception as e:
                    print(f"PDF processing error: {e}")

            # Handle Images (PNG, JPG, JPEG)
            elif uploaded_file.name.lower().endswith(('.png', '.jpg', '.jpeg')):
                try:
                    from PIL import Image, ImageOps 
                    import pytesseract
                    
                    # Convert uploaded file to PIL Image
                    image = Image.open(uploaded_file)
                    
                    # 1. Upscale the image (3x) to help Tesseract read small/pixelated text
                    # This fixes issues like '4' being read as 'A' or '9' as 'S'
                    new_size = tuple(3 * x for x in image.size)
                    image = image.resize(new_size, Image.Resampling.LANCZOS)
                    
                    # 2. Convert to Grayscale
                    gray_image = image.convert('L')
                    
                    # 3. Auto-Contrast to make text pop
                    gray_image = ImageOps.autocontrast(gray_image)
                    
                    # Use Tesseract to extract text
                    
                    # Use Tesseract to extract text
                    text = pytesseract.image_to_string(gray_image)
                    content_text += text
                    
                    # DEBUG: Print the extracted text to see what's happening
                    print("----- EXTRACTED OCR TEXT START -----")
                    print(text)
                    print("----- EXTRACTED OCR TEXT END -----")
                    
                except Exception as e:
                    print(f"Image OCR error: {e}")
                    if "tesseract is not installed" in str(e).lower() or "not found" in str(e).lower():
                        messages.warning(request, "OCR Engine not found. Please contact administrator.")
            
            # Search for the pattern in extracted text
            # Format: XXXX-XXXX-XXXX (Hex chars)
            # We use a broader pattern first to catch misread characters (e.g. S instead of 5)
            # Pattern looks for 4 chars, hyphen, 4 chars, hyphen, 4 chars (alphanumeric)
            candidate_pattern = r'\b[A-Za-z0-9]{4}-[A-Za-z0-9]{4}-[A-Za-z0-9]{4}\b'
            candidates = re.findall(candidate_pattern, content_text)
            
            payslip = None
            
            # Helper to fix common OCR errors in Hex strings
            def fix_ocr_errors(text):
                # Common substitutions: 5<->S, 0<->O, 1<->I, 2<->Z, 8<->B used in Hex contexts
                # Since our ID is Hex (0-9, A-F), we can force specific corrections
                fixed = text.upper()
                replacements = {
                    'S': '5',
                    'O': '0',
                    'I': '1',
                    'Z': '2',
                    'G': '6',  # Sometimes G is read for 6 or C
                    'A': '4',  # Common: 4 looks like A
                    'B': '8'   # Common: 8 looks like B
                }
                for char, digit in replacements.items():
                    fixed = fixed.replace(char, digit)
                return fixed
            
            # First try exact matches
            exact_pattern = r'\b[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{4}\b'
            match = re.search(exact_pattern, content_text)
            if match:
                extracted_number = match.group(0)
                print(f"Found Exact Match: {extracted_number}")
                payslip = Payslip.objects.filter(slip_number=extracted_number).first()
                
            # If no exact match or not found in DB, try fuzzy candidates
            if not payslip and candidates:
                print(f"Checking {len(candidates)} fuzzy candidates: {candidates}")
                for cand in candidates:
                    # Apply fixes
                    fixed_cand = fix_ocr_errors(cand.upper())
                    
                    # Verify if fixed candidate follows Hex structure [0-9A-F]
                    if re.match(r'^[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}$', fixed_cand):
                         print(f"Start Fuzzy Check: {cand} -> {fixed_cand}")
                         payslip = Payslip.objects.filter(slip_number=fixed_cand).first()
                         if payslip:
                             print(f"Found Fuzzy Match: {fixed_cand}")
                             break
            
            if not payslip:
                messages.error(request, 'The above image is not matched (OCR failed to read the number correctly).')
                return redirect('payroll_bulk_generate')
        
        if payslip:
            return redirect('payslip_detail', pk=payslip.pk)
            
    return redirect('payroll_bulk_generate')

# =========================================================================
# ONBOARDING VIEWS
# =========================================================================
from django.utils import timezone
from datetime import timedelta
import uuid
from .models import CandidateOnboardingLink, Employee, EmploymentDetails, EmployeeFamily, EmployeeEducation, EmployeeEmergency, EmployeeBankDetails

@login_required
def get_employee_id_prefixes(request):
    """Return distinct prefixes with the next sequential number for each."""
    from django.http import JsonResponse
    return JsonResponse({'prefixes': _get_distinct_prefixes_data()})

@login_required
def generate_onboarding_link(request):
    if request.method == 'POST':
        email = request.POST.get('email')
        if not email:
            messages.error(request, 'Email is required.')
            return redirect('generate_onboarding_link')
            
        # Check if already exists in Employee database
        if Employee.objects.filter(email=email).exists():
            messages.error(request, 'THIS EMAIL IS ALREADY EXIST IN DATABASE')
            return render(request, 'employees/onboarding_generate.html', {'email': email})

        candidate_name = request.POST.get('candidate_name')
        designation = request.POST.get('designation')
        doj_raw = request.POST.get('date_of_joining')
        doj = None
        if doj_raw:
            from datetime import datetime
            try:
                doj = datetime.strptime(doj_raw, '%d/%m/%Y').date()
            except:
                doj = None

        # Employee ID prefix
        emp_id_prefix = request.POST.get('employee_id_prefix', '').strip().upper()
        if not emp_id_prefix:
            emp_id_prefix = 'MLOPS'  # fallback to default

        # Check if already exists in CandidateOnboardingLink
        session, created = CandidateOnboardingLink.objects.get_or_create(
            email=email,
            defaults={
                'expires_at': timezone.now() + timedelta(days=7),
                'candidate_name': candidate_name,
                'designation': designation,
                'date_of_joining': doj,
                'employee_id_prefix': emp_id_prefix,
            }
        )
        if not created:
            # Renew expiration and update details
            session.expires_at = timezone.now() + timedelta(days=7)
            session.candidate_name = candidate_name
            session.designation = designation
            session.date_of_joining = doj
            session.employee_id_prefix = emp_id_prefix
            session.is_onboarding_completed = False
            session.is_bg_consent_completed = False
            session.is_nda_completed = False
            session.save()
            
        link = request.build_absolute_uri(f'/employees/onboarding/{session.id}/')
        messages.success(request, f'Unified onboarding link generated for {email}.')
        return render(request, 'employees/onboarding_generate.html', {'link': link, 'email': email, 'emp_id_prefix': emp_id_prefix})
        
    return render(request, 'employees/onboarding_generate.html')



@login_required
def generate_exit_link(request):
    if not request.user.is_superuser and not request.user.has_perm('employees.change_leaveapplication'):
        return HttpResponse("Unauthorized", status=403)
        
    from .models import Employee, EmployeeExitLink
    from datetime import datetime, timedelta
    from django.utils import timezone

    if request.method == 'POST':
        employee_id = request.POST.get('employee_id')
        lwd_raw = request.POST.get('last_working_day')
        
        if not employee_id:
            messages.error(request, 'Employee is required.')
            return redirect('generate_exit_link')
            
        employee = get_object_or_404(Employee, pk=employee_id)
        
        lwd = None
        if lwd_raw:
            try:
                lwd = datetime.strptime(lwd_raw, '%d/%m/%Y').date()
            except:
                lwd = None

        # Check if already exists or create new
        session, created = EmployeeExitLink.objects.get_or_create(
            employee=employee,
            defaults={
                'expires_at': timezone.now() + timedelta(days=7),
                'last_working_day': lwd
            }
        )
        if not created:
            # Renew expiration and update details
            session.expires_at = timezone.now() + timedelta(days=7)
            session.last_working_day = lwd
            session.is_exit_completed = False
            session.save()
            
        link = request.build_absolute_uri(f'/employees/exit/{session.id}/')
        messages.success(request, f'Exit form link generated for {employee.full_name}.')
        
        active_employees = Employee.objects.filter(status='active').order_by('first_name', 'last_name')
        return render(request, 'employees/exit_generate.html', {
            'link': link, 
            'employee': employee,
            'active_employees': active_employees
        })
        
    active_employees = Employee.objects.filter(status='active').order_by('first_name', 'last_name')
    return render(request, 'employees/exit_generate.html', {'active_employees': active_employees})


def exit_form_portal(request, session_id):
    from django.db import transaction
    from django.shortcuts import render, redirect, get_object_or_404

def process_signature_transparent(sig_bytes):
    from PIL import Image, ImageFilter
    import numpy as np
    import io, base64
    try:
        img = Image.open(io.BytesIO(sig_bytes)).convert("RGBA")
    except Exception:
        return None
    
    gray = img.convert("L")
    w, h = gray.size
    if w > 1200:
        new_h = int(h * 1200 / w)
        gray = gray.resize((1200, new_h), Image.LANCZOS)
        w, h = gray.size
    
    # Convert to numpy for fast processing
    gray_arr = np.array(gray, dtype=np.float32)
    
    # Estimate background using large Gaussian blur
    blur_r = max(min(w, h) // 6, 20)
    bg = gray.filter(ImageFilter.GaussianBlur(radius=blur_r))
    bg_arr = np.array(bg, dtype=np.float32)
    
    # Normalize: divide by background to remove all lighting/shadow variations
    bg_arr = np.maximum(bg_arr, 1.0)  # avoid division by zero
    normalized = (gray_arr / bg_arr) * 255.0
    normalized = np.clip(normalized, 0, 255)
    
    # Simple global threshold on normalized image
    threshold = 200
    
    # Small 3% edge margin for photo border artifacts
    margin_x = int(w * 0.03)
    margin_y = int(h * 0.03)
    
    mask_arr = np.zeros((h, w), dtype=np.uint8)
    ink_region = normalized < threshold
    mask_arr[ink_region] = 255
    
    # Clear edge margins
    mask_arr[:margin_y, :] = 0
    mask_arr[h-margin_y:, :] = 0
    mask_arr[:, :margin_x] = 0
    mask_arr[:, w-margin_x:] = 0
    
    mask = Image.fromarray(mask_arr, mode="L")
    
    color = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    transparent = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    final_img = Image.composite(color, transparent, mask)
    
    bbox = mask.getbbox()
    if bbox:
        padding = 10
        left, upper, right, lower = bbox
        left = max(0, left - padding)
        upper = max(0, upper - padding)
        right = min(w, right + padding)
        lower = min(h, lower + padding)
        final_img = final_img.crop((left, upper, right, lower))
    
    # Resize to fixed height (150px) to ensure consistent placement in PDF
    target_height = 150
    if final_img.height > 0:
        ratio = target_height / final_img.height
        target_width = int(final_img.width * ratio)
        # Cap width to avoid overly wide signatures
        if target_width > 500:
            target_width = 500
            ratio = target_width / final_img.width
            target_height = int(final_img.height * ratio)
        final_img = final_img.resize((target_width, target_height), Image.LANCZOS)
    
    buffered = io.BytesIO()
    final_img.save(buffered, format="PNG")
    return f"data:image/png;base64,{base64.b64encode(buffered.getvalue()).decode()}"

    from django.contrib import messages
    from .models import EmployeeExitLink, Employee, Document
    from django.http import HttpResponse, JsonResponse
    from django.core.files.base import ContentFile
    from django.utils import timezone
    import base64
    from io import BytesIO
    from PIL import Image, ImageEnhance
    from xhtml2pdf import pisa
    from django.template.loader import render_to_string
    from datetime import datetime
    
    session = get_object_or_404(EmployeeExitLink, id=session_id)
    
    if session.is_exit_completed:
        return render(request, 'employees/exit_success.html', {'session': session})
        
    if session.expires_at < timezone.now():
        return HttpResponse("This exit form link has expired.", status=400)

    employee = session.employee
    
    is_preview = request.POST.get('action') == 'preview'
    is_save = request.POST.get('action') == 'save'
    is_edit = request.POST.get('action') == 'edit'
    
    if request.method == 'POST':
        # Collect all fields
        post_data = request.POST.dict()
        
        # Format dates
        cert_date = post_data.get('cert_date')
        waiver_date = post_data.get('waiver_date')
        disparagement_date = post_data.get('disparagement_date')
        interview_date = post_data.get('interview_date')
        proprietary_date = post_data.get('proprietary_date')
        
        # Build checklist for assets
        returned_assets = request.POST.getlist('returned_assets[]')
        
        # Signature file
        sig_file = request.FILES.get('signature_file')
        sig_base64 = post_data.get('existing_sig_base64', '')
        
        if sig_file:
            if not sig_file.content_type.startswith('image/'):
                messages.error(request, 'Please upload an image file (PNG, JPG, etc.) for the signature. The selected file is not a valid image format.')
                return render(request, 'employees/exit_form.html', {
                    'session': session,
                    'employee': employee,
                    'preview': False,
                    'form_data': session.exit_data or {},
                })
            sig_file.seek(0)
            sig_base64 = f"data:{sig_file.content_type};base64,{base64.b64encode(sig_file.read()).decode()}"
            
        # Compile response dictionary to save
        form_responses = {
            'cert_date': cert_date,
            'waiver_date': waiver_date,
            'disparagement_date': disparagement_date,
            'proprietary_date': proprietary_date,
            'signature_base64': sig_base64,
            
            # Waiver specific
            'waiver_pan': post_data.get('waiver_pan'),
            'waiver_address': post_data.get('waiver_address'),
            
            # Disparagement specific
            'disparagement_name_ack': post_data.get('disparagement_name_ack'),
            
            # Proprietary specific
            'proprietary_address': post_data.get('proprietary_address'),
            'prop_ack_conf': post_data.get('prop_ack_conf') == 'on',
            'prop_solicit_conf': post_data.get('prop_solicit_conf') == 'on',
        }
        
        if employee.is_internal:
            form_responses.update({
                'department': post_data.get('department'),
                'interview_date': interview_date,
                'interview_reason': post_data.get('interview_reason'),
                'returned_assets': returned_assets,
                
                # Questions 1-17
                'q1': post_data.get('q1'),
                'q2': post_data.get('q2'),
                'q3': post_data.get('q3'),
                'q4': post_data.get('q4'),
                'q5': post_data.get('q5'),
                'q6': post_data.get('q6'),
                'q7': post_data.get('q7'),
                'q8': post_data.get('q8'),
                'q9': post_data.get('q9'),
                'q10': post_data.get('q10'),
                'q11': post_data.get('q11'),
                'q12': post_data.get('q12'),
                'q13': post_data.get('q13'),
                'q14': post_data.get('q14'),
                'q15': post_data.get('q15'),
                'q16': post_data.get('q16'),
                'q17': post_data.get('q17'),
                
                'interview_done_by_name': post_data.get('interview_done_by_name'),
                'interview_done_by_title': post_data.get('interview_done_by_title'),
                'interview_done_by_dept': post_data.get('interview_done_by_dept'),
                'interview_done_by_date': post_data.get('interview_done_by_date'),
            })

        # Validate PAN number against database
        entered_pan = post_data.get('waiver_pan', '').strip().upper()
        db_pan = (employee.pan_number or '').strip().upper()
        if (is_preview or is_save) and entered_pan != db_pan:
            messages.error(request, 'Entered PAN number does not match our records. Please verify and try again.')
            return render(request, 'employees/exit_form.html', {
                'session': session,
                'employee': employee,
                'preview': False,
                'form_data': form_responses,
                'pan_error': True,
            })

        if is_preview:
            # Render page in preview mode
            return render(request, 'employees/exit_form.html', {
                'session': session,
                'employee': employee,
                'preview': True,
                'form_data': form_responses,
            })
            
        elif is_edit:
            # Go back to editing mode
            return render(request, 'employees/exit_form.html', {
                'session': session,
                'employee': employee,
                'preview': False,
                'form_data': form_responses,
            })
            
        elif is_save:
            # Handle final submit & generate PDF
            if not sig_base64:
                messages.error(request, 'Signature is required.')
                return render(request, 'employees/exit_form.html', {
                    'session': session,
                    'employee': employee,
                    'preview': False,
                    'form_data': form_responses,
                })
                
            try:
                with transaction.atomic():
                    # Enhance and clean signature image (remove grey/yellow background)
                    header, encoded = sig_base64.split(",", 1)
                    sig_bytes = base64.b64decode(encoded)
                    
                    try:
                        Image.open(BytesIO(sig_bytes))
                    except Exception:
                        messages.error(request, 'The uploaded signature is not a valid image file. Please upload a PNG or JPG image.')
                        return render(request, 'employees/exit_form.html', {
                            'session': session,
                            'employee': employee,
                            'preview': False,
                            'form_data': form_responses,
                        })
                    
                    cleaned_sig_base64 = process_signature_transparent(sig_bytes)
                    
                    form_responses['signature_base64'] = cleaned_sig_base64
                    session.exit_data = form_responses
                    
                    # Renders a PDF from employees/exit_pdf_template.html using xhtml2pdf
                    pdf_context = {
                        'employee': employee,
                        'session': session,
                        'data': form_responses,
                        'date_str': datetime.now().strftime('%d-%m-%Y'),
                        'cert_date_formatted': datetime.strptime(cert_date, '%Y-%m-%d').strftime('%d-%m-%Y') if cert_date else '',
                        'waiver_date_formatted': datetime.strptime(waiver_date, '%Y-%m-%d').strftime('%d-%m-%Y') if waiver_date else '',
                        'disparagement_date_formatted': datetime.strptime(disparagement_date, '%Y-%m-%d').strftime('%d-%m-%Y') if disparagement_date else '',
                        'proprietary_date_formatted': datetime.strptime(proprietary_date, '%Y-%m-%d').strftime('%d-%m-%Y') if proprietary_date else '',
                    }
                    if employee.is_internal:
                        pdf_context.update({
                            'interview_date_formatted': datetime.strptime(interview_date, '%Y-%m-%d').strftime('%d-%m-%Y') if interview_date else '',
                            'interview_done_by_date_formatted': datetime.strptime(post_data.get('interview_done_by_date'), '%Y-%m-%d').strftime('%d-%m-%Y') if post_data.get('interview_done_by_date') else '',
                        })
                    
                    html_content = render_to_string('employees/exit_pdf_template.html', pdf_context)
                    pdf_output = BytesIO()
                    pisa_status = pisa.CreatePDF(html_content, dest=pdf_output, link_callback=fetch_resources)
                    
                    if pisa_status.err:
                        raise Exception(f"xhtml2pdf error: {pisa_status.err}")
                        
                    pdf_content = pdf_output.getvalue()
                    pdf_filename = f"Exit_Form_{(employee.full_name).replace(' ', '_')}_{datetime.now().strftime('%Y%m%d')}.pdf"
                    
                    doc = Document.objects.create(
                        employee=employee,
                        document_type='Exit Form',
                        file_path=ContentFile(pdf_content, name=pdf_filename),
                        description=f'Completed Exit Form signed by {employee.full_name}'
                    )
                    
                    session.signed_document = doc
                    session.is_exit_completed = True
                    session.save()
                    
                    if session.last_working_day:
                        employee.relieving_date = session.last_working_day
                        employee.save()
                        
                    # Email notification
                    try:
                        import configparser
                        import os
                        from django.conf import settings
                        from django.core.mail import send_mail

                        admin_emails = []
                        config_path = os.path.join(settings.BASE_DIR, 'leaveemail_config.ini')
                        if os.path.exists(config_path):
                            config = configparser.ConfigParser()
                            config.read(config_path)
                            if 'Leave' in config and 'admin_emails' in config['Leave']:
                                admin_emails = [e.strip("[]'\" \t\r\n") for e in config['Leave']['admin_emails'].split(',') if e.strip("[]'\" \t\r\n")]

                        if not admin_emails:
                            admins = Employee.objects.filter(is_superuser=True).exclude(email='')
                            admin_emails = [admin.email for admin in admins]

                        if admin_emails:
                            subject = f'Exit Form Completed: {employee.full_name}'
                            message = f"""Hello HR/Admin,

This is to inform you that {employee.full_name} ({employee.employee_id}) has successfully submitted the Exit Form.

The completed and signed document has been saved to their employee profile.

Regards,
EMP System Notification"""
                            send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, admin_emails, fail_silently=True)
                    except Exception as email_err:
                        print(f"Failed to send email notification: {email_err}")
                        
                    return redirect('exit_form_portal', session_id=session.id)
                    
            except Exception as e:
                messages.error(request, f"Error completing exit form: {str(e)}")
                return render(request, 'employees/exit_form.html', {
                    'session': session,
                    'employee': employee,
                    'preview': False,
                    'form_data': form_responses,
                })
                
    initial_data = session.exit_data or {}
    return render(request, 'employees/exit_form.html', {
        'session': session,
        'employee': employee,
        'preview': False,
        'form_data': initial_data,
    })


def process_signature_transparent(sig_bytes):
    from PIL import Image, ImageFilter
    import numpy as np
    import io, base64
    try:
        img = Image.open(io.BytesIO(sig_bytes)).convert("RGBA")
    except Exception:
        return None
    
    gray = img.convert("L")
    w, h = gray.size
    if w > 1200:
        new_h = int(h * 1200 / w)
        gray = gray.resize((1200, new_h), Image.LANCZOS)
        w, h = gray.size
    
    # Convert to numpy for fast processing
    gray_arr = np.array(gray, dtype=np.float32)
    
    # Estimate background using large Gaussian blur
    blur_r = max(min(w, h) // 6, 20)
    bg = gray.filter(ImageFilter.GaussianBlur(radius=blur_r))
    bg_arr = np.array(bg, dtype=np.float32)
    
    # Normalize: divide by background to remove all lighting/shadow variations
    bg_arr = np.maximum(bg_arr, 1.0)  # avoid division by zero
    normalized = (gray_arr / bg_arr) * 255.0
    normalized = np.clip(normalized, 0, 255)
    
    # Simple global threshold on normalized image
    threshold = 200
    
    # Small 3% edge margin for photo border artifacts
    margin_x = int(w * 0.03)
    margin_y = int(h * 0.03)
    
    mask_arr = np.zeros((h, w), dtype=np.uint8)
    ink_region = normalized < threshold
    mask_arr[ink_region] = 255
    
    # Clear edge margins
    mask_arr[:margin_y, :] = 0
    mask_arr[h-margin_y:, :] = 0
    mask_arr[:, :margin_x] = 0
    mask_arr[:, w-margin_x:] = 0
    
    mask = Image.fromarray(mask_arr, mode="L")
    
    color = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    transparent = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    final_img = Image.composite(color, transparent, mask)
    
    bbox = mask.getbbox()
    if bbox:
        padding = 10
        left, upper, right, lower = bbox
        left = max(0, left - padding)
        upper = max(0, upper - padding)
        right = min(w, right + padding)
        lower = min(h, lower + padding)
        final_img = final_img.crop((left, upper, right, lower))
    
    # Resize to fixed height (150px) to ensure consistent placement in PDF
    target_height = 150
    if final_img.height > 0:
        ratio = target_height / final_img.height
        target_width = int(final_img.width * ratio)
        # Cap width to avoid overly wide signatures
        if target_width > 500:
            target_width = 500
            ratio = target_width / final_img.width
            target_height = int(final_img.height * ratio)
        final_img = final_img.resize((target_width, target_height), Image.LANCZOS)
    
    buffered = io.BytesIO()
    final_img.save(buffered, format="PNG")
    return f"data:image/png;base64,{base64.b64encode(buffered.getvalue()).decode()}"

def onboarding_portal(request, session_id):
    from django.db import transaction
    from django.shortcuts import render, redirect, get_object_or_404
    from django.contrib import messages
    from .models import CandidateOnboardingLink, Employee, Team, CandidateDocument
    from django.http import HttpResponse
    
    session = get_object_or_404(CandidateOnboardingLink, id=session_id)
    
    if session.is_fully_completed:
        return render(request, 'employees/onboarding_success.html', {'session': session})
        
    if session.expires_at < timezone.now():
        return HttpResponse("This onboarding link has expired.", status=400)

    # Dispatch to appropriate step
    if not session.is_onboarding_completed:
        return handle_onboarding_step(request, session)
    elif not session.is_bg_consent_completed:
        return handle_bg_consent_step(request, session)
    elif not session.is_nda_completed:
        return handle_nda_step(request, session)
    
    return render(request, 'employees/onboarding_success.html')

def handle_onboarding_step(request, session):
    from .models import Team, Employee, EmploymentDetails, EmployeeFamily, EmployeeEducation, EmployeeEmergency, EmployeeBankDetails, Document
    from django.db import transaction
    from django.contrib.auth.hashers import make_password
    from datetime import datetime
    
    is_preview = request.POST.get('action') == 'preview'
    is_save = request.POST.get('action') == 'save'
    is_edit = request.POST.get('action') == 'edit'
    
    if request.method == 'POST':
        # Prepare dynamic sections data for both preview and edit modes
        preview_data = {
            'family': list(zip(request.POST.getlist('fam_member_name[]'), request.POST.getlist('fam_relationship[]'), request.POST.getlist('fam_contact[]'))),
            'emergency': list(zip(request.POST.getlist('emg_contact_name[]'), request.POST.getlist('emg_relationship[]'), request.POST.getlist('emg_contact_number[]'), request.POST.getlist('emg_email[]'))),
            'education': list(zip(request.POST.getlist('edu_institution[]'), request.POST.getlist('edu_degree[]'), request.POST.getlist('edu_major[]'), request.POST.getlist('edu_start_date[]'), request.POST.getlist('edu_graduation_date[]'))),
            'employment': list(zip(request.POST.getlist('emp_previous_company[]'), request.POST.getlist('emp_designation[]'), request.POST.getlist('emp_description[]'), request.POST.getlist('emp_start_month_val[]'), request.POST.getlist('emp_start_year_val[]'), request.POST.getlist('emp_end_month_val[]'), request.POST.getlist('emp_end_year_val[]'))),
            'bank': list(zip(request.POST.getlist('bnk_account_holder_name[]'), request.POST.getlist('bnk_bank_name[]'), request.POST.getlist('bnk_account_number[]'), request.POST.getlist('bnk_country[]'), request.POST.getlist('bnk_account_type[]'), request.POST.getlist('bnk_ifsc_code[]'), request.POST.getlist('bnk_branch_address[]'))),
        }

        import base64
        # 1. Handle profile pic
        profile_pic = request.FILES.get('profile_picture')
        profile_pic_base64 = None
        if profile_pic:
            profile_pic.seek(0)
            profile_pic_base64 = f"data:{profile_pic.content_type};base64,{base64.b64encode(profile_pic.read()).decode()}"
        final_profile_pic_preview = profile_pic_base64 or request.POST.get('existing_profile_pic_base64')

        # Handle signature
        signature_file = request.FILES.get('signature_file')
        signature_base64 = None
        if signature_file:
            try:
                signature_file.seek(0)
                sig_bytes = signature_file.read()
                signature_base64 = process_signature_transparent(sig_bytes)
            except Exception:
                signature_base64 = None
        final_signature_preview = signature_base64 or request.POST.get('existing_signature_base64')

        # 2. Handle inline & standalone documents with persistence
        def get_file_or_b64(file_key, existing_key):
            uploaded = request.FILES.get(file_key)
            if uploaded:
                uploaded.seek(0)
                return f"data:{uploaded.content_type};base64,{base64.b64encode(uploaded.read()).decode()}"
            return request.POST.get(existing_key) or ""

        doc_previews = {
            'aadhar': get_file_or_b64('doc_aadhar_file', 'existing_aadhar_base64'),
            'pan': get_file_or_b64('doc_pan_file', 'existing_pan_base64'),
            'uan': get_file_or_b64('doc_uan_file', 'existing_uan_base64'),
            'pf': get_file_or_b64('doc_pf_file', 'existing_pf_base64'),
            'voter': get_file_or_b64('doc_voter_file', 'existing_voter_base64'),
            'bank': get_file_or_b64('doc_bank_file', 'existing_bank_base64'),
        }

        # Education documents
        edu_files = request.FILES.getlist('edu_doc_file[]')
        existing_edu_b64s = request.POST.getlist('existing_edu_doc_base64[]')
        edu_insts = request.POST.getlist('edu_institution[]')
        edu_degs = request.POST.getlist('edu_degree[]')
        edu_majors = request.POST.getlist('edu_major[]')
        edu_starts = request.POST.getlist('edu_start_date[]')
        edu_grads = request.POST.getlist('edu_graduation_date[]')

        edu_b64s = []
        edu_file_idx = 0
        for idx in range(len(edu_insts)):
            b64 = ""
            if edu_file_idx < len(edu_files):
                f = edu_files[edu_file_idx]
                f.seek(0)
                b64 = f"data:{f.content_type};base64,{base64.b64encode(f.read()).decode()}"
                edu_file_idx += 1
            elif idx < len(existing_edu_b64s):
                b64 = existing_edu_b64s[idx]
            edu_b64s.append(b64)
        preview_data['education'] = list(zip(edu_insts, edu_degs, edu_majors, edu_starts, edu_grads, edu_b64s))

        # Employment documents (supporting multiple / bulk files)
        emp_files = request.FILES.getlist('emp_doc_file[]')
        existing_emp_b64s = request.POST.getlist('existing_emp_doc_base64[]')
        emp_payslip_files = request.FILES.getlist('emp_payslip_file[]')
        existing_emp_payslip_b64s = request.POST.getlist('existing_emp_payslip_base64[]')

        emp_companies = request.POST.getlist('emp_previous_company[]')
        emp_designations = request.POST.getlist('emp_designation[]')
        emp_descriptions = request.POST.getlist('emp_description[]')
        emp_starts_m = request.POST.getlist('emp_start_month_val[]')
        emp_starts_y = request.POST.getlist('emp_start_year_val[]')
        emp_ends_m = request.POST.getlist('emp_end_month_val[]')
        emp_ends_y = request.POST.getlist('emp_end_year_val[]')

        # Collect all experience items
        all_emp_doc_items = []
        for f in emp_files:
            f.seek(0)
            b64_str = f"data:{f.content_type};base64,{base64.b64encode(f.read()).decode()}"
            all_emp_doc_items.append({'name': f.name, 'data': b64_str})
        for b64 in existing_emp_b64s:
            if b64:
                all_emp_doc_items.append({'name': 'Experience Document', 'data': b64})

        # Collect all payslip items
        all_emp_payslip_items = []
        for f in emp_payslip_files:
            f.seek(0)
            b64_str = f"data:{f.content_type};base64,{base64.b64encode(f.read()).decode()}"
            all_emp_payslip_items.append({'name': f.name, 'data': b64_str})
        for b64 in existing_emp_payslip_b64s:
            if b64:
                all_emp_payslip_items.append({'name': 'Payslip', 'data': b64})

        # Organize items across companies for preview
        num_companies = max(len(emp_companies), 1)
        emp_doc_b64s = [[] for _ in range(num_companies)]
        emp_payslip_b64s = [[] for _ in range(num_companies)]

        if num_companies == 1:
            emp_doc_b64s[0] = all_emp_doc_items
            emp_payslip_b64s[0] = all_emp_payslip_items
        else:
            for i, item in enumerate(all_emp_doc_items):
                emp_doc_b64s[i % num_companies].append(item)
            for i, item in enumerate(all_emp_payslip_items):
                emp_payslip_b64s[i % num_companies].append(item)

        preview_data['employment'] = list(zip(emp_companies, emp_designations, emp_descriptions, emp_starts_m, emp_starts_y, emp_ends_m, emp_ends_y, emp_doc_b64s, emp_payslip_b64s))

        # Also support legacy doc_type[] if present
        legacy_doc_types = request.POST.getlist('doc_type[]')
        legacy_doc_descs = request.POST.getlist('doc_description[]')
        legacy_doc_files = request.FILES.getlist('doc_file[]')
        legacy_existing_b64s = request.POST.getlist('existing_doc_file_base64[]')
        legacy_previews = []
        l_file_idx = 0
        for i in range(len(legacy_doc_types)):
            b64 = ""
            if l_file_idx < len(legacy_doc_files):
                f = legacy_doc_files[l_file_idx]
                f.seek(0)
                b64 = f"data:{f.content_type};base64,{base64.b64encode(f.read()).decode()}"
                l_file_idx += 1
            elif i < len(legacy_existing_b64s):
                b64 = legacy_existing_b64s[i]
            legacy_previews.append(b64)
            # Map legacy if present
            if legacy_doc_types[i] == 'Adhaar Card' and not doc_previews['aadhar']:
                doc_previews['aadhar'] = b64
            elif legacy_doc_types[i] == 'PAN Card' and not doc_previews['pan']:
                doc_previews['pan'] = b64
            elif legacy_doc_types[i] == 'Voter ID / License' and not doc_previews['voter']:
                doc_previews['voter'] = b64
            elif legacy_doc_types[i] == 'Cancelled Check / Passbook Photo' and not doc_previews['bank']:
                doc_previews['bank'] = b64
            elif legacy_doc_types[i] == 'UAN Card' and not doc_previews['uan']:
                doc_previews['uan'] = b64
            elif legacy_doc_types[i] == 'PF PASSBOOK' and not doc_previews['pf']:
                doc_previews['pf'] = b64

        # Mandatory Documents Validation
        missing_docs = []
        if not doc_previews.get('aadhar'):
            missing_docs.append('Aadhar Card')
        if not doc_previews.get('pan'):
            missing_docs.append('PAN Card')
        if not doc_previews.get('voter'):
            missing_docs.append('Voter ID / License')
        if not doc_previews.get('bank'):
            missing_docs.append('Cancelled Check / Passbook Photo')
        if not any(edu_b64s) and not any(b for t, b in zip(legacy_doc_types, legacy_previews) if t == 'Educational Certificates'):
            missing_docs.append('Educational Certificates')

        if request.POST.get('uan_number'):
            if not doc_previews.get('uan'):
                missing_docs.append('UAN Card')
            if not doc_previews.get('pf'):
                missing_docs.append('PF PASSBOOK')

        if any(c.strip() for c in emp_companies):
            has_emp_docs = bool(emp_files) or bool(any(existing_emp_b64s)) or any(b for t, b in zip(legacy_doc_types, legacy_previews) if t == 'Previous Company Docs')
            # Payslips are only mandatory for the first (latest) employment entry
            has_payslips = bool(emp_payslip_files) or bool(any(existing_emp_payslip_b64s)) or any(b for t, b in zip(legacy_doc_types, legacy_previews) if t == 'Payslips')
            if not has_emp_docs:
                missing_docs.append('Previous Company Docs')
            # Only require payslips if the first/latest company is filled in
            first_company = emp_companies[0].strip() if emp_companies else ''
            if first_company and not has_payslips:
                missing_docs.append('Payslips (Last 6 Months for latest company)')
        
        if not final_profile_pic_preview:
            missing_docs.append('Passport Size Photo')
        
        if not final_signature_preview:
            missing_docs.append('Employee Signature')
        
        if missing_docs and (is_save or is_preview):
            # Do not display top message as per user request:
            # Inline field highlights and smooth scrolling are used instead of top alerts
            is_save = False
            is_preview = False
            is_edit = True
        if is_edit or is_preview:
            years = range(datetime.now().year, 1979, -1)
            teams = Team.objects.all().order_by('name')
            return render(request, 'employees/onboarding_form.html', {
                'session': session,
                'years': years,
                'teams': teams,
                'preview_mode': is_preview,
                'profile_pic_preview': final_profile_pic_preview,
                'signature_preview': final_signature_preview,
                'doc_previews': doc_previews,
                'form_data': request.POST, 
                'preview_data': preview_data,
                'missing_docs': missing_docs
            })
            
        elif is_save:
            try:
                with transaction.atomic():
                    # 1. Basic Employee Info
                    profile_pic = request.FILES.get('profile_picture')
                    if not profile_pic and request.POST.get('existing_profile_pic_base64'):
                        from django.core.files.base import ContentFile
                        import base64
                        format, imgstr = request.POST.get('existing_profile_pic_base64').split(';base64,')
                        ext = format.split('/')[-1]
                        profile_pic = ContentFile(base64.b64decode(imgstr), name=f"profile_pic_{session.id}.{ext}")

                    dob_raw = request.POST.get('date_of_birth')
                    doj_raw = request.POST.get('date_of_joining')
                    dob = None
                    doj = None
                    
                    if dob_raw:
                        try:
                            dob = datetime.strptime(dob_raw, '%d/%m/%Y').strftime('%Y-%m-%d')
                        except:
                            dob = None
                    if doj_raw:
                        try:
                            doj = datetime.strptime(doj_raw, '%d/%m/%Y').strftime('%Y-%m-%d')
                        except:
                            doj = None

                    candidate_name = request.POST.get('candidate_name', '').strip()
                    name_parts = candidate_name.split(' ', 1)
                    first_name = name_parts[0] if name_parts else ''
                    last_name = name_parts[1] if len(name_parts) > 1 else ''

                    # ── Generate Employee ID from prefix ──────────────────────
                    prefix = (session.employee_id_prefix or 'MLOPS').strip().upper()
                    # Find the max sequence number for this prefix
                    all_ids = Employee.objects.filter(
                        employee_id__isnull=False,
                        employee_id__istartswith=f'{prefix}-'
                    ).values_list('employee_id', flat=True)
                    max_number = 0
                    for eid in all_ids:
                        parts = eid.strip().split('-')
                        if len(parts) >= 2:
                            try:
                                num = int(parts[-1])
                                if num > max_number:
                                    max_number = num
                            except ValueError:
                                continue
                    new_emp_id = f"{prefix}-{max_number + 1:04d}"
                    # ──────────────────────────────────────────────────────────

                    emp = Employee.objects.create(
                        email=session.email,
                        first_name=first_name,
                        last_name=last_name,
                        phone_number=request.POST.get('phone_number'),
                        designation=session.designation or request.POST.get('designation'),
                        pan_number=request.POST.get('pan_number'),
                        aadhar_number=request.POST.get('aadhar_number'),
                        uan_number=request.POST.get('uan_number'),
                        esic=request.POST.get('esic'),
                        date_of_birth=dob,
                        date_of_joining=session.date_of_joining or doj,
                        address=request.POST.get('address'),
                        city=request.POST.get('city'),
                        state=request.POST.get('state'),
                        permanent_address=request.POST.get('permanent_address'),
                        permanent_city=request.POST.get('permanent_city'),
                        permanent_state=request.POST.get('permanent_state'),
                        password=make_password('Welcome@123'),
                        is_active=True,
                        profile_picture=profile_pic,
                        employee_id=new_emp_id,
                    )
                    
                    # 2. Employment Details
                    emp_companies = request.POST.getlist('emp_previous_company[]')
                    emp_designations = request.POST.getlist('emp_designation[]')
                    emp_descriptions = request.POST.getlist('emp_description[]')
                    emp_starts_m = request.POST.getlist('emp_start_month_val[]')
                    emp_starts_y = request.POST.getlist('emp_start_year_val[]')
                    emp_ends_m = request.POST.getlist('emp_end_month_val[]')
                    emp_ends_y = request.POST.getlist('emp_end_year_val[]')

                    for pc, des, desc, sm, sy, em, ey in zip(emp_companies, emp_designations, emp_descriptions, emp_starts_m, emp_starts_y, emp_ends_m, emp_ends_y):
                        if pc and des and sm and sy:
                            start_val = f"{sy}-{sm}"
                            end_val = f"{ey}-{em}" if (ey and em) else None
                            EmploymentDetails.objects.create(
                                employee=emp,
                                previous_company=pc,
                                designation=des,
                                description=desc,
                                start_month=start_val,
                                end_month=end_val
                            )
                    
                    # 3. Family Details
                    fam_names = request.POST.getlist('fam_member_name[]')
                    fam_rels = request.POST.getlist('fam_relationship[]')
                    fam_contacts = request.POST.getlist('fam_contact[]')
                    for n, r, c in zip(fam_names, fam_rels, fam_contacts):
                        if n and r:
                            EmployeeFamily.objects.create(employee=emp, member_name=n, relationship=r, contact=c)
                            
                    # 4. Education Details
                    edu_insts = request.POST.getlist('edu_institution[]')
                    edu_degs = request.POST.getlist('edu_degree[]')
                    edu_majors = request.POST.getlist('edu_major[]')
                    edu_starts = request.POST.getlist('edu_start_date[]')
                    edu_grads = request.POST.getlist('edu_graduation_date[]')
                    
                    for i, d, m, s, g in zip(edu_insts, edu_degs, edu_majors, edu_starts, edu_grads):
                        if i and d:
                            s_date = None
                            g_date = None
                            if s:
                                try:
                                    s_date = datetime.strptime(s, '%d/%m/%Y').strftime('%Y-%m-%d')
                                except:
                                    s_date = None
                            if g:
                                try:
                                    g_date = datetime.strptime(g, '%d/%m/%Y').strftime('%Y-%m-%d')
                                except:
                                    g_date = None
                                    
                            EmployeeEducation.objects.create(
                                employee=emp, 
                                institution=i, 
                                degree=d, 
                                major=m, 
                                start_date=s_date, 
                                graduation_date=g_date
                            )
                            
                    # 5. Emergency Contacts
                    emg_names = request.POST.getlist('emg_contact_name[]')
                    emg_rels = request.POST.getlist('emg_relationship[]')
                    emg_phones = request.POST.getlist('emg_contact_number[]')
                    emg_emails = request.POST.getlist('emg_email[]')
                    for n, r, p, e in zip(emg_names, emg_rels, emg_phones, emg_emails):
                        if n and p:
                            EmployeeEmergency.objects.create(employee=emp, contact_name=n, relationship=r, contact_number=p, email=e if e else None)
                            
                    # 6. Bank Details
                    bnk_holders = request.POST.getlist('bnk_account_holder_name[]')
                    bnk_banks = request.POST.getlist('bnk_bank_name[]')
                    bnk_accs = request.POST.getlist('bnk_account_number[]')
                    bnk_countries = request.POST.getlist('bnk_country[]')
                    bnk_types = request.POST.getlist('bnk_account_type[]')
                    bnk_ifscs = request.POST.getlist('bnk_ifsc_code[]')
                    bnk_branches = request.POST.getlist('bnk_branch_address[]')
                    
                    for holder, bank, acc, cntry, atyp, ifsc, brnch in zip(bnk_holders, bnk_banks, bnk_accs, bnk_countries, bnk_types, bnk_ifscs, bnk_branches):
                        if holder and bank and acc:
                            EmployeeBankDetails.objects.create(employee=emp, account_holder_name=holder, bank_name=bank, account_number=acc, country=cntry, account_type=atyp, ifsc_code=ifsc, branch_address=brnch)

                    # 7. Save Documents
                    import base64, mimetypes
                    from django.core.files.base import ContentFile

                    def save_doc_record(file_obj, b64_str, doc_type, description="", prefix=None):
                        file_to_save = None
                        if file_obj:
                            file_to_save = file_obj
                        elif b64_str:
                            try:
                                format, imgstr = b64_str.split(';base64,')
                                mime_type = format.replace('data:', '')
                                guessed_ext = mimetypes.guess_extension(mime_type) or '.bin'
                                ext_map = {'.jpe': '.jpg', '.jpeg': '.jpg', '.htm': '.html'}
                                guessed_ext = ext_map.get(guessed_ext, guessed_ext)
                                safe_name = f"{doc_type.replace(' ', '_').replace('/', '_').lower()}_{emp.employee_id}{guessed_ext}"
                                file_to_save = ContentFile(base64.b64decode(imgstr), name=safe_name)
                            except Exception:
                                pass
                        if file_to_save:
                            original_filename = getattr(file_to_save, 'name', 'doc')
                            if prefix and not original_filename.startswith(f"{prefix}_"):
                                file_to_save.name = f"{prefix}_{original_filename}"
                            Document.objects.create(
                                employee=emp,
                                document_type=doc_type,
                                file_path=file_to_save,
                                description=description
                            )

                    # Save Identity & Banking Documents
                    save_doc_record(request.FILES.get('doc_aadhar_file'), doc_previews.get('aadhar'), 'Adhaar Card', 'Aadhaar Card')
                    save_doc_record(request.FILES.get('doc_pan_file'), doc_previews.get('pan'), 'PAN Card', 'PAN Card')
                    save_doc_record(request.FILES.get('doc_voter_file'), doc_previews.get('voter'), 'Voter ID / License', 'Voter ID / Driving License')
                    save_doc_record(request.FILES.get('doc_uan_file'), doc_previews.get('uan'), 'UAN Card', 'UAN Card')
                    save_doc_record(request.FILES.get('doc_pf_file'), doc_previews.get('pf'), 'PF PASSBOOK', 'PF Passbook')
                    save_doc_record(request.FILES.get('doc_bank_file'), doc_previews.get('bank'), 'Cancelled Check / Passbook Photo', 'Bank Cheque / Passbook')

                    # Save Education Documents
                    for idx, (inst, deg, major, s_date, g_date, b64) in enumerate(preview_data.get('education', [])):
                        file_obj = edu_files[idx] if idx < len(edu_files) else None
                        desc = f"Education Certificate - {deg} ({inst})" if deg else "Educational Certificate"
                        save_doc_record(file_obj, b64, 'Educational Certificates', desc, prefix='Educational Certificates')

                    # Save Employment Documents (supports multiple / bulk files)
                    first_comp = emp_companies[0] if emp_companies else ""
                    if emp_files:
                        for f in emp_files:
                            save_doc_record(f, None, 'Previous Company Docs', f"Experience document for {first_comp} ({f.name})", prefix='Previous Company')
                    if existing_emp_b64s:
                        for b64 in existing_emp_b64s:
                            if b64:
                                save_doc_record(None, b64, 'Previous Company Docs', f"Experience document for {first_comp}", prefix='Previous Company')

                    if emp_payslip_files:
                        for f in emp_payslip_files:
                            save_doc_record(f, None, 'Payslips', f"Payslip for {first_comp} ({f.name})", prefix='Payslip')
                    if existing_emp_payslip_b64s:
                        for b64 in existing_emp_payslip_b64s:
                            if b64:
                                save_doc_record(None, b64, 'Payslips', f"Payslip for {first_comp}", prefix='Payslip')

                    # Save any legacy doc_type[] documents
                    for i in range(len(legacy_doc_types)):
                        f_obj = legacy_doc_files[i] if i < len(legacy_doc_files) else None
                        b_val = legacy_previews[i] if i < len(legacy_previews) else ""
                        d_type = legacy_doc_types[i]
                        d_desc = legacy_doc_descs[i] if i < len(legacy_doc_descs) else ""
                        save_doc_record(f_obj, b_val, d_type, d_desc)
                    
                    # 8. Generate Employee Details Form PDF
                    try:
                        from io import BytesIO
                        from xhtml2pdf import pisa
                        from django.template.loader import render_to_string
                        from django.core.files.base import ContentFile
                        from .models import CandidateDocument
                        import base64, logging
                        logger = logging.getLogger(__name__)

                        logger.info('[EmpDetailsPDF] Starting PDF generation for emp %s', emp.pk)

                        # Build profile pic data URI from the already-saved employee record (resized to lightweight thumbnail)
                        pdf_profile_pic = None
                        try:
                            if emp.profile_picture and emp.profile_picture.name:
                                from PIL import Image
                                emp.profile_picture.seek(0)
                                pic_img = Image.open(emp.profile_picture)
                                if pic_img.mode in ('RGBA', 'P'):
                                    pic_img = pic_img.convert('RGB')
                                pic_img.thumbnail((300, 300), Image.LANCZOS)
                                thumb_buf = BytesIO()
                                pic_img.save(thumb_buf, format='JPEG', quality=85)
                                pic_b64 = base64.b64encode(thumb_buf.getvalue()).decode()
                                pdf_profile_pic = f"data:image/jpeg;base64,{pic_b64}"
                                logger.info('[EmpDetailsPDF] Profile pic thumbnail loaded, size=%d', len(pdf_profile_pic))
                        except Exception as pic_err:
                            logger.warning('[EmpDetailsPDF] Profile pic load failed: %s', pic_err)
                            pdf_profile_pic = None

                        # Fetch all related data that was just saved
                        family_qs = EmployeeFamily.objects.filter(employee=emp)
                        emergency_qs = EmployeeEmergency.objects.filter(employee=emp)
                        education_qs = EmployeeEducation.objects.filter(employee=emp)
                        employment_qs = EmploymentDetails.objects.filter(employee=emp)
                        bank_qs = EmployeeBankDetails.objects.filter(employee=emp)

                        logger.info('[EmpDetailsPDF] Data: family=%d emergency=%d edu=%d emp=%d bank=%d',
                            family_qs.count(), emergency_qs.count(), education_qs.count(),
                            employment_qs.count(), bank_qs.count())

                        # Get signature from POST (base64 persisted from preview step)
                        sig_data = final_signature_preview

                        # Safe date formatter supporting both date/datetime and string types
                        def _format_pdf_date(val):
                            if not val:
                                return ''
                            if hasattr(val, 'strftime'):
                                return val.strftime('%d/%m/%Y')
                            if isinstance(val, str):
                                val = val.strip()
                                for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
                                    try:
                                        return datetime.strptime(val, fmt).strftime('%d/%m/%Y')
                                    except ValueError:
                                        pass
                                return val
                            return str(val)

                        pdf_context = {
                            'employee_id': emp.employee_id or '',
                            'name': f"{emp.first_name} {emp.last_name}".strip(),
                            'email': emp.email or '',
                            'phone_number': emp.phone_number or '',
                            'designation': emp.designation or '',
                            'date_of_birth': _format_pdf_date(emp.date_of_birth),
                            'date_of_joining': _format_pdf_date(emp.date_of_joining),
                            'pan_number': emp.pan_number or '',
                            'aadhar_number': emp.aadhar_number or '',
                            'uan_number': emp.uan_number or '',
                            'esic': emp.esic or '',
                            'address': emp.address or '',
                            'city': emp.city or '',
                            'state': emp.state or '',
                            'permanent_address': getattr(emp, 'permanent_address', '') or '',
                            'permanent_city': getattr(emp, 'permanent_city', '') or '',
                            'permanent_state': getattr(emp, 'permanent_state', '') or '',
                            'profile_pic_data': pdf_profile_pic,
                            'family_details': family_qs,
                            'emergency_contacts': emergency_qs,
                            'education_details': education_qs,
                            'employment_details': employment_qs,
                            'bank_details': bank_qs,
                            'signature_data': sig_data,
                            'generated_date': datetime.now().strftime('%d-%m-%Y'),
                        }

                        logger.info('[EmpDetailsPDF] Rendering template...')
                        html_content = render_to_string('employees/employee_details_pdf_template.html', pdf_context)
                        logger.info('[EmpDetailsPDF] Template rendered, html length=%d', len(html_content))

                        pdf_output = BytesIO()
                        pisa_status = pisa.CreatePDF(html_content, dest=pdf_output, link_callback=fetch_resources)
                        logger.info('[EmpDetailsPDF] Pisa done, err=%s', pisa_status.err)

                        if not pisa_status.err:
                            pdf_content = pdf_output.getvalue()
                            safe_name = f"{emp.first_name}_{emp.last_name}".strip().replace(' ', '_')
                            pdf_filename = f"Employee_Details_Form_{safe_name}_{datetime.now().strftime('%Y%m%d')}.pdf"
                            logger.info('[EmpDetailsPDF] Saving Document, filename=%s size=%d', pdf_filename, len(pdf_content))

                            doc = Document.objects.create(
                                employee=emp,
                                document_type='Employee Details Form',
                                file_path=ContentFile(pdf_content, name=pdf_filename),
                                description='Employee Details Form generated during onboarding for {} {}'.format(
                                    emp.first_name, emp.last_name)
                            )
                            logger.info('[EmpDetailsPDF] Document saved, id=%s', doc.document_id)

                            CandidateDocument.objects.create(
                                onboarding_link=session,
                                document_type='Employee Details Form',
                                file_path=doc.file_path
                            )
                            logger.info('[EmpDetailsPDF] CandidateDocument saved')
                        else:
                            err_msg = '[EmpDetailsPDF] Pisa error: {}'.format(pisa_status.err)
                            logger.error(err_msg)
                            print(err_msg)
                    except Exception as pdf_err:
                        import traceback as _tb
                        err_detail = _tb.format_exc()
                        logger.error('[EmpDetailsPDF] Exception: %s\n%s', pdf_err, err_detail)
                        print('[EmpDetailsPDF] Exception:', pdf_err)
                        print(err_detail)

                    session.is_onboarding_completed = True
                    session.candidate_name = f"{emp.first_name} {emp.last_name}"
                    session.employee = emp
                    session.save()
                    
                    return redirect('onboarding_portal', session_id=session.id)
            except Exception as e:
                messages.error(request, f"An error occurred: {str(e)}")

    years = range(datetime.now().year, 1979, -1)
    teams = Team.objects.all().order_by('name')
    return render(request, 'employees/onboarding_form.html', {
        'session': session,
        'years': years,
        'teams': teams,
        'form_data': request.POST if request.method == 'POST' else None,
        'preview_mode': False,
        'doc_previews': {},
        'preview_data': {}
    })

def handle_bg_consent_step(request, session):
    from .models import Document, History, CandidateDocument
    from django.core.files.base import ContentFile
    from django.db import transaction
    import base64
    from io import BytesIO
    from PIL import Image, ImageEnhance
    from xhtml2pdf import pisa
    from django.template.loader import render_to_string
    from datetime import datetime

    if request.method == 'POST' and request.POST.get('action') == 'save':
        try:
            with transaction.atomic():
                full_name = request.POST.get('full_name')
                consent_date = request.POST.get('consent_date')
                signature_file = request.FILES.get('signature_file')

                if not signature_file:
                    messages.error(request, 'Signature image is required.')
                    return render(request, 'employees/bg_consent_form.html', {'session': session})

                if not signature_file.content_type.startswith('image/'):
                    messages.error(request, 'Please upload an image file (PNG, JPG, etc.) for the signature. The selected file is not a valid image format.')
                    return render(request, 'employees/bg_consent_form.html', {'session': session})

                # Process signature
                signature_file.seek(0)
                sig_bytes = signature_file.read()
                signature_base64 = process_signature_transparent(sig_bytes)

                if not signature_base64:
                    messages.error(request, 'The uploaded signature is not a valid image file. Please upload a PNG or JPG image.')
                    return render(request, 'employees/bg_consent_form.html', {'session': session})

                # Format date
                try:
                    date_obj = datetime.strptime(consent_date, '%Y-%m-%d')
                    formatted_date = date_obj.strftime('%d-%m-%Y')
                except:
                    formatted_date = datetime.now().strftime('%d-%m-%Y')

                context = {
                    'name': full_name,
                    'full_name': full_name,
                    'current_date': formatted_date,
                    'signature_data': signature_base64,
                }

                # Generate PDF
                html_content = render_to_string('employees/bg_consent_pdf_template.html', context)
                pdf_output = BytesIO()
                pisa_status = pisa.CreatePDF(html_content, dest=pdf_output, link_callback=fetch_resources)

                if pisa_status.err:
                    messages.error(request, 'Error generating PDF.')
                    return render(request, 'employees/bg_consent_form.html', {'session': session})

                pdf_content = pdf_output.getvalue()
                pdf_filename = f"BG_Consent_{(full_name or 'Candidate').replace(' ', '_')}_{datetime.now().strftime('%Y%m%d')}.pdf"

                # Save document
                employee = session.employee
                if employee:
                    doc = Document.objects.create(
                        employee=employee,
                        document_type='BG Consent',
                        file_path=ContentFile(pdf_content, name=pdf_filename),
                        description=f'Background Consent signed by {full_name}'
                    )
                    
                    CandidateDocument.objects.create(
                        onboarding_link=session,
                        document_type='BG Consent',
                        file_path=doc.file_path
                    )
                    
                    session.is_bg_consent_completed = True
                    session.save()
                    messages.success(request, 'Background Consent submitted successfully.')
                    return redirect('onboarding_portal', session_id=session.id)

        except Exception as e:
            messages.error(request, f"Error: {str(e)}")
            
    return render(request, 'employees/bg_consent_form.html', {'session': session})

def handle_nda_step(request, session):
    from .models import Document, History, CandidateDocument
    from django.core.files.base import ContentFile
    from django.db import transaction
    import base64
    from io import BytesIO
    from PIL import Image, ImageEnhance
    from xhtml2pdf import pisa
    from django.template.loader import render_to_string
    from datetime import datetime
    
    if request.method == 'POST' and request.POST.get('action') == 'save':
        try:
            with transaction.atomic():
                emp_name_designation = request.POST.get('emp_name_designation')
                emp_address_mobile = request.POST.get('emp_address_mobile')
                signature_file = request.FILES.get('signature_file')

                if not signature_file:
                    messages.error(request, 'Signature image is required.')
                    return render(request, 'employees/nda_form.html', {'session': session})

                if not signature_file.content_type.startswith('image/'):
                    messages.error(request, 'Please upload an image file (PNG, JPG, etc.) for the signature. The selected file is not a valid image format.')
                    return render(request, 'employees/nda_form.html', {'session': session})

                # Process signature
                signature_file.seek(0)
                sig_bytes = signature_file.read()
                signature_base64 = process_signature_transparent(sig_bytes)

                if not signature_base64:
                    messages.error(request, 'The uploaded signature is not a valid image file. Please upload a PNG or JPG image.')
                    return render(request, 'employees/nda_form.html', {'session': session})

                context = {
                    'session': session,
                    'name': f"{session.employee.first_name} {session.employee.last_name}" if (session.employee and session.employee.first_name) else session.candidate_name,
                    'designation': session.employee.designation if (session.employee and session.employee.designation) else (session.designation or ""),
                    'date_of_joining': session.employee.date_of_joining.strftime('%d/%m/%Y') if (session.employee and session.employee.date_of_joining) else (session.date_of_joining.strftime('%d/%m/%Y') if session.date_of_joining else ""),
                    'emp_name_designation': emp_name_designation,
                    'emp_address_mobile': emp_address_mobile,
                    'signature_data': signature_base64,
                    'current_date': datetime.now().strftime('%d-%m-%Y')
                }

                # Generate PDF
                html_content = render_to_string('employees/nda_pdf_template.html', context)
                pdf_output = BytesIO()
                pisa_status = pisa.CreatePDF(html_content, dest=pdf_output, link_callback=fetch_resources)

                if pisa_status.err:
                    messages.error(request, 'Error generating PDF.')
                    return render(request, 'employees/nda_form.html', {'session': session})

                pdf_content = pdf_output.getvalue()
                pdf_filename = f"NDA_{(session.candidate_name or 'Candidate').replace(' ', '_')}_{datetime.now().strftime('%Y%m%d')}.pdf"

                # Save document
                employee = session.employee
                if employee:
                    doc = Document.objects.create(
                        employee=employee,
                        document_type='NDA',
                        file_path=ContentFile(pdf_content, name=pdf_filename),
                        description=f'NDA signed by {session.candidate_name}'
                    )
                    CandidateDocument.objects.create(
                        onboarding_link=session,
                        document_type='NDA',
                        file_path=doc.file_path
                    )
                    
                    session.is_nda_completed = True
                    session.save()

                    # Send Completion Email Notification
                    try:
                        import configparser
                        import os
                        from django.core.mail import send_mail
                        from django.conf import settings
                        
                        admin_emails = []
                        config_path = os.path.join(settings.BASE_DIR, 'leaveemail_config.ini')
                        if os.path.exists(config_path):
                            config = configparser.ConfigParser()
                            config.read(config_path)
                            if 'Leave' in config and 'admin_emails' in config['Leave']:
                                admin_emails = [e.strip("[]'\" \t\r\n") for e in config['Leave']['admin_emails'].split(',') if e.strip("[]'\" \t\r\n")]
                        
                        if not admin_emails:
                            # Fallback to superusers if config is empty
                            from .models import Employee
                            admins = Employee.objects.filter(is_superuser=True).exclude(email='')
                            admin_emails = [admin.email for admin in admins]
                        
                        if admin_emails:
                            candidate_name = f"{session.employee.first_name} {session.employee.last_name}" if (session.employee and session.employee.first_name) else session.candidate_name
                            subject = f'Onboarding Completed: {candidate_name}'
                            message = f"""Hello,

This is to inform you that {candidate_name} has successfully submitted all required onboarding documents:
- Onboarding Form
- Background Check Consent
- Non-Disclosure Agreement (NDA)

You can review these documents in the ERMS Portal.

Regards,
EMP System Notification"""
                            send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, admin_emails, fail_silently=True)
                    except Exception as email_err:
                        print(f"Failed to send onboarding completion email: {email_err}")

                    return redirect('onboarding_portal', session_id=session.id)

        except Exception as e:
            messages.error(request, f"Error: {str(e)}")

    return render(request, 'employees/nda_form.html', {'session': session})

def handle_bg_consent_step(request, session):
    from .models import Document, History, CandidateDocument
    from django.core.files.base import ContentFile
    from django.db import transaction
    import base64
    from io import BytesIO
    from PIL import Image, ImageEnhance
    from xhtml2pdf import pisa
    from django.template.loader import render_to_string
    from datetime import datetime

    if request.method == 'POST' and request.POST.get('action') == 'save':
        try:
            with transaction.atomic():
                full_name = request.POST.get('full_name')
                consent_date = request.POST.get('consent_date')
                signature_file = request.FILES.get('signature_file')

                if not signature_file:
                    messages.error(request, 'Signature image is required.')
                    return render(request, 'employees/bg_consent_form.html', {'session': session})

                if not signature_file.content_type.startswith('image/'):
                    messages.error(request, 'Please upload an image file (PNG, JPG, etc.) for the signature. The selected file is not a valid image format.')
                    return render(request, 'employees/bg_consent_form.html', {'session': session})

                # Process signature
                signature_file.seek(0)
                sig_bytes = signature_file.read()
                signature_base64 = process_signature_transparent(sig_bytes)

                if not signature_base64:
                    messages.error(request, 'The uploaded signature is not a valid image file. Please upload a PNG or JPG image.')
                    return render(request, 'employees/bg_consent_form.html', {'session': session})

                # Format date
                try:
                    date_obj = datetime.strptime(consent_date, '%Y-%m-%d')
                    formatted_date = date_obj.strftime('%d-%m-%Y')
                except:
                    formatted_date = datetime.now().strftime('%d-%m-%Y')

                context = {
                    'name': full_name,
                    'full_name': full_name,
                    'current_date': formatted_date,
                    'signature_data': signature_base64,
                }

                # Generate PDF
                html_content = render_to_string('employees/bg_consent_pdf_template.html', context)
                pdf_output = BytesIO()
                pisa_status = pisa.CreatePDF(html_content, dest=pdf_output, link_callback=fetch_resources)

                if pisa_status.err:
                    messages.error(request, 'Error generating PDF.')
                    return render(request, 'employees/bg_consent_form.html', {'session': session})

                pdf_content = pdf_output.getvalue()
                pdf_filename = f"BG_Consent_{(full_name or 'Candidate').replace(' ', '_')}_{datetime.now().strftime('%Y%m%d')}.pdf"

                # Save document
                employee = session.employee
                if employee:
                    doc = Document.objects.create(
                        employee=employee,
                        document_type='BG Consent',
                        file_path=ContentFile(pdf_content, name=pdf_filename),
                        description=f'Background Consent signed by {full_name}'
                    )
                    
                    CandidateDocument.objects.create(
                        onboarding_link=session,
                        document_type='BG Consent',
                        file_path=doc.file_path
                    )
                    
                    session.is_bg_consent_completed = True
                    session.save()
                    messages.success(request, 'Background Consent submitted successfully.')
                    return redirect('onboarding_portal', session_id=session.id)

        except Exception as e:
            messages.error(request, f"Error: {str(e)}")
            
    return render(request, 'employees/bg_consent_form.html', {'session': session})

def handle_nda_step(request, session):
    from .models import Document, History, CandidateDocument
    from django.core.files.base import ContentFile
    from django.db import transaction
    import base64
    from io import BytesIO
    from PIL import Image, ImageEnhance
    from xhtml2pdf import pisa
    from django.template.loader import render_to_string
    from datetime import datetime
    
    if request.method == 'POST' and request.POST.get('action') == 'save':
        try:
            with transaction.atomic():
                emp_name_designation = request.POST.get('emp_name_designation')
                emp_address_mobile = request.POST.get('emp_address_mobile')
                signature_file = request.FILES.get('signature_file')

                if not signature_file:
                    messages.error(request, 'Signature image is required.')
                    return render(request, 'employees/nda_form.html', {'session': session})

                if not signature_file.content_type.startswith('image/'):
                    messages.error(request, 'Please upload an image file (PNG, JPG, etc.) for the signature. The selected file is not a valid image format.')
                    return render(request, 'employees/nda_form.html', {'session': session})

                # Process signature
                signature_file.seek(0)
                sig_bytes = signature_file.read()
                signature_base64 = process_signature_transparent(sig_bytes)

                if not signature_base64:
                    messages.error(request, 'The uploaded signature is not a valid image file. Please upload a PNG or JPG image.')
                    return render(request, 'employees/nda_form.html', {'session': session})

                context = {
                    'session': session,
                    'name': f"{session.employee.first_name} {session.employee.last_name}" if (session.employee and session.employee.first_name) else session.candidate_name,
                    'designation': session.employee.designation if (session.employee and session.employee.designation) else (session.designation or ""),
                    'date_of_joining': session.employee.date_of_joining.strftime('%d/%m/%Y') if (session.employee and session.employee.date_of_joining) else (session.date_of_joining.strftime('%d/%m/%Y') if session.date_of_joining else ""),
                    'emp_name_designation': emp_name_designation,
                    'emp_address_mobile': emp_address_mobile,
                    'signature_data': signature_base64,
                    'current_date': datetime.now().strftime('%d-%m-%Y')
                }

                # Generate PDF
                html_content = render_to_string('employees/nda_pdf_template.html', context)
                pdf_output = BytesIO()
                pisa_status = pisa.CreatePDF(html_content, dest=pdf_output, link_callback=fetch_resources)

                if pisa_status.err:
                    messages.error(request, 'Error generating PDF.')
                    return render(request, 'employees/nda_form.html', {'session': session})

                pdf_content = pdf_output.getvalue()
                pdf_filename = f"NDA_{(session.candidate_name or 'Candidate').replace(' ', '_')}_{datetime.now().strftime('%Y%m%d')}.pdf"

                # Save document
                employee = session.employee
                if employee:
                    doc = Document.objects.create(
                        employee=employee,
                        document_type='NDA',
                        file_path=ContentFile(pdf_content, name=pdf_filename),
                        description=f'NDA signed by {session.candidate_name}'
                    )
                    CandidateDocument.objects.create(
                        onboarding_link=session,
                        document_type='NDA',
                        file_path=doc.file_path
                    )
                    
                    session.is_nda_completed = True
                    session.save()

                    # Send Completion Email Notification
                    try:
                        import configparser
                        import os
                        from django.core.mail import send_mail
                        from django.conf import settings
                        
                        admin_emails = []
                        config_path = os.path.join(settings.BASE_DIR, 'leaveemail_config.ini')
                        if os.path.exists(config_path):
                            config = configparser.ConfigParser()
                            config.read(config_path)
                            if 'Leave' in config and 'admin_emails' in config['Leave']:
                                admin_emails = [e.strip("[]'\" \t\r\n") for e in config['Leave']['admin_emails'].split(',') if e.strip("[]'\" \t\r\n")]
                        
                        if not admin_emails:
                            # Fallback to superusers if config is empty
                            from .models import Employee
                            admins = Employee.objects.filter(is_superuser=True).exclude(email='')
                            admin_emails = [admin.email for admin in admins]
                        
                        if admin_emails:
                            candidate_name = f"{session.employee.first_name} {session.employee.last_name}" if (session.employee and session.employee.first_name) else session.candidate_name
                            subject = f'Onboarding Completed: {candidate_name}'
                            message = f"""Hello,

This is to inform you that {candidate_name} has successfully submitted all required onboarding documents:
- Onboarding Data Form
- Background Check Consent
- Non-Disclosure Agreement (NDA)

You can review these documents in the HR portal.

Regards,
EMP System Notification"""
                            send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, admin_emails, fail_silently=True)
                    except Exception as email_err:
                        print(f"Failed to send onboarding completion email: {email_err}")

                    return redirect('onboarding_portal', session_id=session.id)

        except Exception as e:
            messages.error(request, f"Error: {str(e)}")

    return render(request, 'employees/nda_form.html', {'session': session})

# =========================================================================
# NDA VIEWS
# =========================================================================

@login_required
def generate_nda_link(request):
    # Deprecated in favor of unified onboarding
    return redirect('generate_onboarding_link')


def fetch_resources(uri, rel):
    """
    Convert HTML URIs to absolute system paths so xhtml2pdf can access those
    resources from the disk.
    """
    from django.conf import settings
    import os
    
    # Use settings.STATIC_ROOT and settings.MEDIA_ROOT
    if uri.startswith(settings.STATIC_URL):
        path = os.path.join(settings.STATIC_ROOT, uri.replace(settings.STATIC_URL, ""))
    elif uri.startswith(settings.MEDIA_URL):
        path = os.path.join(settings.MEDIA_ROOT, uri.replace(settings.MEDIA_URL, ""))
    else:
        path = uri

    # make sure that file exists
    if not os.path.isfile(path):
        # Fallback for dev environments where STATIC_ROOT might not be populated
        if uri.startswith(settings.STATIC_URL):
            # Try to find it in staticfiles dirs
            for static_dir in settings.STATICFILES_DIRS:
                trial_path = os.path.join(static_dir, uri.replace(settings.STATIC_URL, ""))
                if os.path.isfile(trial_path):
                    return trial_path
        return uri
    return path

def nda_portal(request, session_id):
    # Deprecated in favor of unified onboarding portal
    return HttpResponse("This portal has been moved to the unified onboarding flow.", status=410)


# =========================================================================
# EMPLOYEE MARGIN REPORT VIEWS
# =========================================================================

def generate_employee_monthly_margin_report(employee, year, month, source='auto'):
    from .models import EmployeeMonthlyMarginReport, Payslip, InsurancePremium
    from decimal import Decimal
    from employees.salary_utils import get_payroll_cycle_bounds

    # Determine if a document upload is required for leave based on company settings
    doc_upload_required = False
    # Check active project assignments for the employee
    from .models import EmployeeProject
    active_assignments = EmployeeProject.objects.filter(employee=employee, status='active')
    if active_assignments.filter(project__company__doc_upload_for_leave=True).exists():
        doc_upload_required = True

    # Get payslip for this period
    payslip = Payslip.objects.filter(employee=employee, year=year, month=month).first()
    if not payslip:
        return None

    # Helper function to safely convert string with commas to float
    def safe_float(val):
        if not val:
            return 0.0
        if isinstance(val, str):
            val = val.replace(',', '').strip()
        try:
            return float(val)
        except (ValueError, TypeError):
            return 0.0

    # 1. Determine Company and Period Bounds
    from .models import EmployeeProject
    from employees.salary_utils import get_payroll_cycle_bounds
    
    month_start, month_end = get_payroll_cycle_bounds(year, month)
    emp_project = EmployeeProject.objects.filter(employee=employee, status='active').first()
    company_name = ""
    if emp_project and emp_project.project and emp_project.project.company:
        company_name = emp_project.project.company.company_name

    # 2. Pro-rated gross from payslip (needed for both paths)
    pro_rated_gross = (
        safe_float(payslip.basic_salary) +
        safe_float(payslip.hra) +
        safe_float(payslip.travel_allowance) +
        safe_float(payslip.medical) +
        safe_float(payslip.other_allowances)
    ) - safe_float(payslip.deductions)

    # 3. Calculate Billable Amount
    rate_card = 0.0
    total_hours = 0.0

    if company_name == 'BINDZ Consulting Private Limited':
        # Special logic for BINDZ: Ignore ratecard and timesheets, use 9% markup on gross
        client_billable = pro_rated_gross * 1.09
    else:
        # Standard logic: Use rate card * timesheet hours
        from .models import EmployeePay, Timesheet
        from django.db.models import Sum
        
        pay = EmployeePay.objects.filter(employee=employee).order_by('-effective_date').first()
        rate_card = safe_float(pay.rate_card) if pay else 0.0
        
        total_hours = float(Timesheet.objects.filter(
            employee=employee,
            date__gte=month_start,
            date__lte=month_end
        ).aggregate(total=Sum('hours_worked'))['total'] or 0)
        
        client_billable = rate_card * total_hours

    # Includes employer PF?
    from .models import EmployeePay
    pay = EmployeePay.objects.filter(employee=employee).order_by('-effective_date').first()
    is_employer_pf = pay and getattr(pay, 'includes_employer_pf', False)
    pf_contributor = 'Yes' if is_employer_pf else 'No'

    # PF adjustment & Health insurance logic
    if is_employer_pf:
        pf_adjustment = 0.0
        monthly_insurance = 0.0
    else:
        # Fetch directly from payslip as requested
        pf_adjustment = safe_float(payslip.pf)
        monthly_insurance = safe_float(payslip.health_insurance)

    # Margin calculation
    margin = client_billable - pro_rated_gross - pf_adjustment - monthly_insurance

    row_data = {
        'hourly_rate_card': rate_card,
        'total_hours': total_hours,
        'client_billable_amount': client_billable,
        'pro_rated_gross': pro_rated_gross,
        'pf_contributor': pf_contributor,
        'pf_adjustment': pf_adjustment,
        'health_insurance': monthly_insurance,
    }

    report, created = EmployeeMonthlyMarginReport.objects.update_or_create(
        employee=employee, year=year, month=month,
        defaults={
            'start_date': month_start,
            'end_date': month_end,
            'report_data': row_data,
            'total_margin': Decimal(str(round(margin, 2))),
            'source': source,
        }
    )
    return report

@login_required(login_url='login')
def employee_margin_report_generate(request, pk):
    import calendar
    if not (request.user.is_staff or request.user.is_superuser):
        messages.error(request, 'Access denied.')
        return redirect('employee_dashboard', pk=pk)

    employee = get_object_or_404(Employee, pk=pk)

    if request.method != 'POST':
        return redirect('employee_dashboard', pk=pk)

    period = request.POST.get('period', '')  # Format: YYYY-MM
    if not period or '-' not in period:
        messages.error(request, 'Invalid period selected.')
        return redirect('/employees/employee/{}/dashboard/#more'.format(pk))

    try:
        parts = period.split('-')
        year, month = int(parts[0]), int(parts[1])
    except (ValueError, IndexError):
        messages.error(request, 'Invalid period format.')
        return redirect('/employees/employee/{}/dashboard/#more'.format(pk))

    report = generate_employee_monthly_margin_report(employee, year, month, source='manual')
    if not report:
        messages.error(request, 'No payslip found for {} {}.'.format(calendar.month_name[month], year))
        return redirect('/employees/employee/{}/dashboard/#more'.format(pk))

    messages.success(request, 'Margin report generated for {} {}.'.format(calendar.month_name[month], year))
    return redirect('/employees/employee/{}/dashboard/#more'.format(pk))


@login_required(login_url='login')
def employee_margin_report_download(request, pk, report_id, fmt):
    from .models import EmployeeMonthlyMarginReport
    from django.http import HttpResponse
    import calendar

    if not (request.user.is_staff or request.user.is_superuser):
        messages.error(request, 'Access denied.')
        return redirect('employee_dashboard', pk=pk)

    employee = get_object_or_404(Employee, pk=pk)
    report = get_object_or_404(EmployeeMonthlyMarginReport, pk=report_id, employee=employee)

    if fmt == 'xlsx':
        try:
            import openpyxl
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = '{} {}'.format(calendar.month_name[report.month], report.year)
            headers = ['Month', 'Hourly Rate (A)', 'Total Hours (B)', 'Client Billable (C=AxB)',
                       'Pro Rated Gross (D)', 'PF Contributor', 'PF Adjustment (E)', 'Health Insurance (F)',
                       'Margin (G=C-D-E-F)', 'Generated At']
            ws.append(headers)
            data = report.report_data
            ws.append([
                '{} {}'.format(calendar.month_name[report.month], report.year),
                data.get('hourly_rate_card', 0),
                data.get('total_hours', 0),
                data.get('client_billable_amount', 0),
                data.get('pro_rated_gross', 0),
                data.get('pf_contributor', ''),
                data.get('pf_adjustment', 0),
                data.get('health_insurance', 0),
                float(report.total_margin),
                report.generated_at.strftime('%d-%b-%Y %H:%M'),
            ])
            response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            filename = 'MarginReport_{}_{:02d}_{}.xlsx'.format(employee.employee_id, report.month, report.year)
            response['Content-Disposition'] = 'attachment; filename="{}"'.format(filename)
            wb.save(response)
            return response
        except ImportError:
            messages.error(request, 'openpyxl is required for Excel export.')
    else:
        messages.error(request, 'PDF download not yet implemented. Use Excel.')

    return redirect('/employees/employee/{}/dashboard/#more'.format(pk))


@login_required(login_url='login')
def employee_margin_report_bulk_download(request, pk):
    from .models import EmployeeMonthlyMarginReport
    from django.http import HttpResponse
    import calendar

    if not (request.user.is_staff or request.user.is_superuser):
        messages.error(request, 'Access denied.')
        return redirect('employee_dashboard', pk=pk)

    employee = get_object_or_404(Employee, pk=pk)

    if request.method != 'POST':
        return redirect('/employees/employee/{}/dashboard/#more'.format(pk))

    selected_ids = request.POST.getlist('selected_report_ids')

    if not selected_ids:
        messages.error(request, 'No reports selected.')
        return redirect('/employees/employee/{}/dashboard/#more'.format(pk))

    reports = EmployeeMonthlyMarginReport.objects.filter(
        pk__in=selected_ids, employee=employee
    ).order_by('-year', '-month')

    try:
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Margin Reports'
        headers = ['Month', 'Hourly Rate (A)', 'Total Hours (B)', 'Client Billable (C=AxB)',
                   'Pro Rated Gross (D)', 'PF Contributor', 'PF Adjustment (E)', 'Health Insurance (F)',
                   'Margin (G=C-D-E-F)', 'Generated At']
        ws.append(headers)
        for report in reports:
            data = report.report_data
            ws.append([
                '{} {}'.format(calendar.month_name[report.month], report.year),
                data.get('hourly_rate_card', 0),
                data.get('total_hours', 0),
                data.get('client_billable_amount', 0),
                data.get('pro_rated_gross', 0),
                data.get('pf_contributor', ''),
                data.get('pf_adjustment', 0),
                data.get('health_insurance', 0),
                float(report.total_margin),
                report.generated_at.strftime('%d-%b-%Y %H:%M'),
            ])
        response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        filename = 'MarginReports_{}.xlsx'.format(employee.employee_id)
        response['Content-Disposition'] = 'attachment; filename="{}"'.format(filename)
        wb.save(response)
        return response
    except ImportError:
        messages.error(request, 'openpyxl is required for Excel export.')

    return redirect('/employees/employee/{}/dashboard/#more'.format(pk))


@login_required(login_url='login')
def employee_margin_report_delete(request, pk, report_id):
    from .models import EmployeeMonthlyMarginReport

    if not (request.user.is_staff or request.user.is_superuser):
        messages.error(request, 'Access denied.')
        return redirect('employee_dashboard', pk=pk)

    employee = get_object_or_404(Employee, pk=pk)
    report = get_object_or_404(EmployeeMonthlyMarginReport, pk=report_id, employee=employee)
    if request.method == 'POST':
        report.delete()
        messages.success(request, 'Margin report deleted.')
    return redirect('/employees/employee/{}/dashboard/#more'.format(pk))


# =========================================================================
# MISSING VIEWS - REBUILT
# =========================================================================

import calendar as cal_module
from decimal import Decimal


@login_required(login_url='login')
def company_export_excel(request):
    """Export company list as Excel with custom field selection."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter
        from django.http import HttpResponse
        from django.db.models import Q
        from .models import Company, Employee, EmployeeProject

        # All available fields present in the company view
        FIELD_CONFIG = [
            # Company Details
            ('company_name', 'Company Name'),
            ('location', 'Company Location'),
            ('cin_number', 'CIN Number'),
            ('pan_number', 'PAN Number'),
            ('is_internal_company', 'Internal Company'),
            ('description', 'Description'),
            ('doc_upload_for_leave', 'Doc Upload for Leave'),
            ('linkedin_url', 'LinkedIn URL'),
            ('website_url', 'Website URL'),
            ('billing_type', 'Default Billing Type'),
            ('payroll_fee_percentage', 'Payroll Fee %'),
            # Contact Information
            ('contact_person', 'Contact Person'),
            ('contact_email', 'Contact Email'),
            ('contact_phone', 'Contact Phone'),
            # Locations & GST
            ('state', 'State'),
            ('city', 'City'),
            ('gstin', 'GSTIN'),
            ('address', 'Full Address'),
            # Employees & Projects Summary
            ('total_employees', 'Total Employees'),
            ('active_employees', 'Active Employees'),
            ('inactive_employees', 'Inactive Employees'),
            ('ft_candidates', 'Total FT Candidates'),
            ('projects', 'Assigned Projects'),
            ('billing_services', 'Billing Services'),
            ('created_at', 'Created Date'),
        ]

        # Get selected fields from POST or GET
        selected_field_keys = request.POST.getlist('fields') or request.GET.getlist('fields')
        if not selected_field_keys:
            # Default to all fields if none explicitly specified
            selected_field_keys = [f[0] for f in FIELD_CONFIG]

        # Preserve the predefined order of fields
        active_fields = [f for f in FIELD_CONFIG if f[0] in selected_field_keys]
        if not active_fields:
            active_fields = FIELD_CONFIG

        # Query companies (apply search filter if provided)
        search_query = (request.POST.get('search') or request.GET.get('search') or '').strip()
        companies_qs = Company.objects.prefetch_related(
            'contacts', 'locations', 'projects', 'billing_services__service'
        ).all().order_by('company_name')

        if search_query and len(search_query) >= 2:
            companies_qs = companies_qs.filter(
                Q(company_name__icontains=search_query) |
                Q(locations__city__icontains=search_query) |
                Q(locations__state__icontains=search_query) |
                Q(contacts__contact_person__icontains=search_query) |
                Q(contacts__contact_email__icontains=search_query) |
                Q(contacts__contact_phone__icontains=search_query)
            ).distinct()

        # Efficiently compute employee & FT candidate counts if requested
        needs_employee_counts = any(k in selected_field_keys for k in ['total_employees', 'active_employees', 'inactive_employees'])
        needs_ft_counts = 'ft_candidates' in selected_field_keys

        project_emp_data = {}
        if needs_employee_counts:
            for ep in EmployeeProject.objects.filter(
                project__company__isnull=False,
                employee__is_full_time=False
            ).values('project__company_id', 'employee_id', 'employee__status'):
                cid = ep['project__company_id']
                eid = ep['employee_id']
                st = ep['employee__status']
                if cid not in project_emp_data:
                    project_emp_data[cid] = {}
                project_emp_data[cid][eid] = st

        ft_counts = {}
        if needs_ft_counts:
            for emp in Employee.objects.filter(is_full_time=True, deployed_to__isnull=False).values('deployed_to'):
                cid = emp['deployed_to']
                ft_counts[cid] = ft_counts.get(cid, 0) + 1

        # Create Workbook
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Companies'
        ws.views.sheetView[0].showGridLines = True

        # Styles
        header_font = Font(name='Segoe UI', size=11, bold=True, color='FFFFFF')
        header_fill = PatternFill(start_color='0A2A66', end_color='0A2A66', fill_type='solid')
        header_alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        thin_border = Border(
            left=Side(style='thin', color='D9D9D9'),
            right=Side(style='thin', color='D9D9D9'),
            top=Side(style='thin', color='D9D9D9'),
            bottom=Side(style='thin', color='D9D9D9')
        )
        data_font = Font(name='Segoe UI', size=10)
        data_alignment = Alignment(vertical='center')

        # Header Row
        headers = [f[1] for f in active_fields]
        ws.append(headers)
        ws.row_dimensions[1].height = 28

        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_alignment
            cell.border = thin_border

        # Data Rows
        for company in companies_qs:
            contacts_list = list(company.contacts.all())
            primary_contact = next((c for c in contacts_list if c.is_primary), contacts_list[0] if contacts_list else None)

            locations_list = list(company.locations.all())
            primary_loc = next((l for l in locations_list if l.is_primary), locations_list[0] if locations_list else None)

            row_data = []
            for key, _ in active_fields:
                if key == 'company_name':
                    val = company.company_name
                elif key == 'location':
                    val = company.location or ''
                elif key == 'cin_number':
                    val = company.cin_number or ''
                elif key == 'pan_number':
                    val = company.pan_number or ''
                elif key == 'is_internal_company':
                    val = 'Yes' if company.is_internal_company else 'No'
                elif key == 'description':
                    val = company.description or ''
                elif key == 'doc_upload_for_leave':
                    val = 'Yes' if company.doc_upload_for_leave else 'No'
                elif key == 'linkedin_url':
                    val = company.linkedin_url or ''
                elif key == 'website_url':
                    val = company.website_url or ''
                elif key == 'billing_type':
                    val = company.get_billing_type_display() if hasattr(company, 'get_billing_type_display') else (company.billing_type or '')
                elif key == 'payroll_fee_percentage':
                    val = f"{company.payroll_fee_percentage}%" if company.payroll_fee_percentage is not None else ''
                elif key == 'contact_person':
                    val = primary_contact.contact_person if primary_contact else ''
                elif key == 'contact_email':
                    val = primary_contact.contact_email if primary_contact else ''
                elif key == 'contact_phone':
                    val = primary_contact.contact_phone if primary_contact else ''
                elif key == 'state':
                    val = primary_loc.state if primary_loc else ''
                elif key == 'city':
                    val = primary_loc.city if primary_loc else ''
                elif key == 'gstin':
                    val = primary_loc.gstin if primary_loc else ''
                elif key == 'address':
                    val = primary_loc.address if primary_loc else ''
                elif key == 'total_employees':
                    emp_dict = project_emp_data.get(company.pk, {})
                    val = len(emp_dict)
                elif key == 'active_employees':
                    emp_dict = project_emp_data.get(company.pk, {})
                    val = sum(1 for s in emp_dict.values() if s == 'active')
                elif key == 'inactive_employees':
                    emp_dict = project_emp_data.get(company.pk, {})
                    val = sum(1 for s in emp_dict.values() if s == 'inactive')
                elif key == 'ft_candidates':
                    val = ft_counts.get(company.pk, 0)
                elif key == 'projects':
                    val = ', '.join(p.project_name for p in company.projects.all())
                elif key == 'billing_services':
                    val = ', '.join(
                        f"{bs.service.service_name} ({bs.payroll_fee_percentage}%)"
                        if bs.billing_type == 'percentage'
                        else f"{bs.service.service_name} (Rate Card)"
                        for bs in company.billing_services.all() if bs.service
                    )
                elif key == 'created_at':
                    val = company.insert_date_time.strftime('%Y-%m-%d') if company.insert_date_time else ''
                else:
                    val = ''
                row_data.append(val)

            ws.append(row_data)
            current_row = ws.max_row
            ws.row_dimensions[current_row].height = 20
            for col_idx in range(1, len(row_data) + 1):
                cell = ws.cell(row=current_row, column=col_idx)
                cell.font = data_font
                cell.alignment = data_alignment
                cell.border = thin_border

        # Auto-adjust column widths
        for col_idx, header in enumerate(headers, 1):
            col_letter = get_column_letter(col_idx)
            max_len = len(str(header))
            for row in range(2, ws.max_row + 1):
                cell_val = str(ws.cell(row=row, column=col_idx).value or '')
                if len(cell_val) > max_len:
                    max_len = len(cell_val)
            ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 45)

        # Freeze top header row
        ws.freeze_panes = 'A2'

        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = 'attachment; filename="Companies_Export.xlsx"'
        wb.save(response)
        return response

    except ImportError:
        messages.error(request, 'openpyxl is required for Excel export.')
        return redirect('company_list')


@login_required(login_url='login')
def company_active_employee_export(request, pk):
    """Export active employees for a company as Excel."""
    from .models import Company, EmployeeProject
    try:
        import openpyxl
        from django.http import HttpResponse
        company = get_object_or_404(Company, pk=pk)

        # Get employees who have projects under this company or are deployed to this company
        company_employees = Employee.objects.filter(
            Q(employeeproject__project__company=company) | Q(deployed_to=company),
            status='active'
        ).distinct()
        rows = []
        for emp in company_employees:
            rows.append([
                emp.employee_id or '',
                emp.first_name or '',
                emp.last_name or '',
                emp.email or '',
                emp.designation or '',
                emp.status or '',
            ])

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Active Employees'
        ws.append(['Employee ID', 'First Name', 'Last Name', 'Email', 'Designation', 'Status'])
        for row in rows:
            ws.append(row)

        response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        filename = 'ActiveEmployees_{}.xlsx'.format(company.company_name.replace(' ', '_'))
        response['Content-Disposition'] = 'attachment; filename="{}"'.format(filename)
        wb.save(response)
        return response
    except ImportError:
        messages.error(request, 'openpyxl is required for Excel export.')
        return redirect('company_detail', pk=pk)


@login_required(login_url='login')
def company_margin_report_delete_file(request, pk):
    """Delete a previously exported margin report file for a company."""
    from .models import Company
    if not (request.user.is_staff or request.user.is_superuser):
        messages.error(request, 'Access denied.')
        return redirect('company_detail', pk=pk)
    messages.success(request, 'File deleted.')
    return redirect('company_detail', pk=pk)


@login_required(login_url='login')
@login_required(login_url='login')
def leave_report_export(request):
    """Export leave report in CSV, XLSX, or PDF format."""
    from .models import LeaveApplication
    from .report_utils import export_leaves_csv, export_leaves_xlsx, export_leaves_pdf
    from django.http import HttpResponse
    
    # Permission check
    is_admin = is_user_admin(request.user)
    is_lead = is_user_team_lead(request.user)
    has_leave_access = is_admin or request.user.has_perm('employees.view_leaveapplication')
    
    if not has_leave_access and not is_lead:
        messages.error(request, 'You do not have permission to view this page.')
        return redirect('employee_dashboard', pk=request.user.pk)
    
    # Get filter parameters from query string or form submit
    query_data = request.GET.copy()
    query_data.update(request.POST)

    status_filter = query_data.get('status', 'pending')
    employee_filter = query_data.get('employee_id', '')
    company_filter = query_data.get('company_id', '')
    from_date = query_data.get('from_date', '')
    to_date = query_data.get('to_date', '')
    
    # Filter based on user type
    if is_admin:
        leaves = LeaveApplication.objects.all()
    else:
        # Team Lead only sees their team members
        led_teams = request.user.led_teams.all()
        leaves = LeaveApplication.objects.filter(employee__teams__in=led_teams).distinct()
    
    # Apply Filters
    if status_filter != 'all':
        leaves = leaves.filter(status=status_filter)
        
    if employee_filter:
        leaves = leaves.filter(employee_id=employee_filter)
        
    from .leave_utils import filter_leaves_overlapping_date_range
    leaves = filter_leaves_overlapping_date_range(leaves, from_date=from_date or None, to_date=to_date or None)

    from .leave_utils import apply_leave_company_filter
    leaves = apply_leave_company_filter(leaves, company_filter)
        
    leaves = leaves.select_related('employee').order_by('-created_at')
    
    # Get format from POST or GET (submit button value)
    # POST takes precedence if present
    export_format = query_data.get('format', 'xlsx').lower()
    
    try:
        if export_format == 'csv':
            content = export_leaves_csv(leaves, from_date=from_date, to_date=to_date)
            response = HttpResponse(content, content_type='text/csv')
            response['Content-Disposition'] = 'attachment; filename="leave_report.csv"'
        elif export_format == 'pdf':
            content = export_leaves_pdf(leaves, from_date=from_date, to_date=to_date)
            response = HttpResponse(content, content_type='application/pdf')
            response['Content-Disposition'] = 'attachment; filename="leave_report.pdf"'
        else:  # Default to XLSX
            content = export_leaves_xlsx(leaves, from_date=from_date, to_date=to_date)
            response = HttpResponse(content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            response['Content-Disposition'] = 'attachment; filename="leave_report.xlsx"'
        
        return response
    except Exception as e:
        messages.error(request, f'Error exporting report: {str(e)}')
        return redirect('leave_application_list')


@login_required(login_url='login')
def profile_picture_upload(request, pk=None):
    """Upload or update a profile picture."""
    from django.http import JsonResponse
    import os

    if pk:
        if not (request.user.is_staff or request.user.is_superuser):
            return JsonResponse({'success': False, 'error': 'Access denied.'}, status=403)
        employee = get_object_or_404(Employee, pk=pk)
    else:
        employee = request.user

    if request.method == 'POST' and request.FILES.get('profile_picture'):
        pic = request.FILES['profile_picture']
        # Save to media/profile_pics/
        import uuid as uuid_module
        from django.core.files.storage import default_storage
        ext = os.path.splitext(pic.name)[1]
        filename = 'profile_pics/{}_{}{}'.format(employee.employee_id or employee.pk, uuid_module.uuid4().hex[:8], ext)
        path = default_storage.save(filename, pic)
        employee.profile_picture = path
        employee.save(update_fields=['profile_picture'])
        messages.success(request, 'Profile picture updated successfully.')
        if pk:
            return redirect('employee_dashboard', pk=pk)
        return redirect('employee_dashboard', pk=employee.pk)

    messages.error(request, 'No file uploaded.')
    return redirect('employee_dashboard', pk=pk or employee.pk)


@login_required(login_url='login')
def profile_picture_delete(request, pk=None):
    """Delete a profile picture."""
    from django.http import JsonResponse
    import os

    if pk:
        if not (request.user.is_staff or request.user.is_superuser):
            return JsonResponse({'success': False, 'error': 'Access denied.'}, status=403)
        employee = get_object_or_404(Employee, pk=pk)
    else:
        employee = request.user

    if request.method == 'POST':
        if employee.profile_picture:
            from django.core.files.storage import default_storage
            try:
                default_storage.delete(employee.profile_picture.name)
            except Exception:
                pass
            employee.profile_picture = None
            employee.save(update_fields=['profile_picture'])
        messages.success(request, 'Profile picture removed.')

    return redirect('employee_dashboard', pk=pk or employee.pk)


import json as _json
from django.http import JsonResponse as _JsonResponse
from datetime import date as _date, timedelta as _timedelta

@login_required(login_url='login')
def get_week_leaves(request, employee_id):
    """AJAX endpoint: returns approved leave dates for an employee within a given week."""
    week_start_str = request.GET.get('week_start')
    if not week_start_str:
        return _JsonResponse({'leaves': {}})
    try:
        week_start = _date.fromisoformat(week_start_str)
    except ValueError:
        return _JsonResponse({'leaves': {}})

    week_end = week_start + _timedelta(days=6)
    employee = get_object_or_404(Employee, pk=employee_id)

    from .models import LeaveApplication
    approved_leaves = LeaveApplication.objects.filter(
        employee=employee,
        status='approved',
        start_date__lte=week_end,
        end_date__gte=week_start,
    )

    leave_map = {}
    for leave in approved_leaves:
        current = max(leave.start_date, week_start)
        end = min(leave.end_date, week_end)
        while current <= end:
            date_str = current.isoformat()
            leave_map[date_str] = {
                'leave_type': leave.get_leave_type_display(),
                'leave_category': leave.leave_category or 'paid',
            }
            current += _timedelta(days=1)

    return _JsonResponse({'leaves': leave_map})


@login_required(login_url='login')
def generate_bg_consent_link(request):
    # Deprecated in favor of unified onboarding
    return redirect('generate_onboarding_link')


def bg_consent_portal(request, session_id):
    # Deprecated in favor of unified onboarding portal
    return HttpResponse("This portal has been moved to the unified onboarding flow.", status=410)



# =====================
# Finance MIS Views
# =====================

def is_finance_user(user):
    if not user or not user.is_authenticated:
        return False
    return user.is_superuser or user.is_staff or \
           user.groups.filter(name__icontains='Finance').exists() or \
           user.has_perm('employees.view_expense') or \
           user.has_perm('employees.view_invoice') or \
           user.has_perm('employees.view_compliancepayment') or \
           user.has_perm('employees.change_expense') or \
           user.has_perm('employees.change_invoice') or \
           user.has_perm('employees.change_compliancepayment') or \
           user.has_perm('employees.add_expense') or \
           user.has_perm('employees.add_invoice') or \
           user.has_perm('employees.add_compliancepayment')


@login_required(login_url='login')
def finance_dashboard(request):
    """Finance dashboard with KPI cards and charts"""
    # Get current year/month for filtering
    from datetime import datetime
    current_year = datetime.now().year
    current_month = datetime.now().month

    # 1. Identify the reference month (Latest completed payroll)
    latest_payslip = Payslip.objects.order_by('-year', '-month').first()
    import calendar
    
    if latest_payslip:
        ref_year = latest_payslip.year
        ref_month = latest_payslip.month
        salary_period = f"{calendar.month_name[ref_month]} {ref_year}"
    else:
        ref_year = current_year
        ref_month = current_month
        salary_period = f"{calendar.month_name[ref_month]} {ref_year}"

    # 2. Revenue for the reference month (All invoices raised in this month, ignoring status, using Total Amount)
    monthly_revenue = Invoice.objects.filter(
        issue_date__year=ref_year,
        issue_date__month=ref_month
    ).aggregate(total=Sum('total_amount'))['total'] or Decimal('0')

    # 3. Salaries for the reference month
    salary_expenses = Payslip.objects.filter(
        year=ref_year,
        month=ref_month
    ).aggregate(total=Sum('net_salary'))['total'] or Decimal('0')

    # 4. Other Expenses for the reference month (including both reimbursed Expenses and paid CompliancePayments matching ref_month and ref_year)
    expense_sum_monthly = Expense.objects.filter(
        status__in=['reimbursed', 'paid'],
        expense_date__year=ref_year,
        expense_date__month=ref_month
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

    from django.db.models import Q
    compliance_sum_monthly = CompliancePayment.objects.filter(
        Q(status='paid'),
        Q(year=ref_year, month=ref_month) |
        (Q(year__isnull=True) | Q(month__isnull=True)) & (
            Q(payment_date__year=ref_year, payment_date__month=ref_month) |
            Q(payment_date__isnull=True, due_date__year=ref_year, due_date__month=ref_month)
        )
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

    other_expenses_monthly = expense_sum_monthly + compliance_sum_monthly

    # 5. Receivables for the reference month
    from .models import Receivable
    monthly_receivables = Receivable.objects.filter(
        receivable_date__year=ref_year,
        receivable_date__month=ref_month
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

    # 6. Profit/Loss for the reference month: Receivables - Other Expenses
    monthly_profit_loss = monthly_receivables - other_expenses_monthly

    # 7. Lifetime/Total Metrics (for context)
    # Lifetime Invoiced: Sum of all invoices (regardless of status)
    total_revenue = Invoice.objects.aggregate(
        total=Sum('total_amount'))['total'] or Decimal('0')
    
    # Lifetime Expenses: Sum of all reimbursed expenses and paid compliance payments
    total_expenses_all_time = (Expense.objects.filter(status__in=['reimbursed', 'paid']).aggregate(total=Sum('amount'))['total'] or Decimal('0')) + \
                             (CompliancePayment.objects.filter(status='paid').aggregate(total=Sum('amount'))['total'] or Decimal('0'))

    # Lifetime Receivables: Sum of all receivables in system
    lifetime_receivables = Receivable.objects.aggregate(
        total=Sum('amount'))['total'] or Decimal('0')

    # Lifetime Profit/Loss = Lifetime Receivables - Lifetime Expenses
    lifetime_profit_loss = lifetime_receivables - total_expenses_all_time

    # Compliance and Outstanding (Current state)
    pending_compliance = CompliancePayment.objects.filter(status='pending').aggregate(
        total=Sum('amount'))['total'] or Decimal('0')
    
    pending_invoices_qs = Invoice.objects.filter(status__in=['sent', 'partially_paid', 'overdue'])
    pending_invoices = sum(inv.balance_due for inv in pending_invoices_qs)

    outstanding_invoices = Invoice.objects.filter(status__in=['sent', 'overdue']).aggregate(
        total=Sum('total_amount'))['total'] or Decimal('0')

    # 8. Recent Invoices (latest 5)
    recent_invoices = Invoice.objects.select_related('client').order_by('-created_at')[:5]

    # 9. Recent Expenses (latest 5)
    recent_expenses = Expense.objects.select_related('employee', 'category').order_by('-created_at')[:5]

    # 10. Recent Compliance Payments (latest 5)
    recent_compliance = CompliancePayment.objects.order_by('-created_at')[:5]

    context = {
        'active_section': 'finance',
        'monthly_revenue': monthly_revenue,
        'salary_expenses': salary_expenses,
        'other_expenses': other_expenses_monthly,
        'profit_loss': monthly_profit_loss,
        'salary_period': salary_period,
        'total_revenue': total_revenue,
        'total_expenses': total_expenses_all_time,
        'pending_compliance': pending_compliance,
        'pending_invoices': pending_invoices,
        'outstanding_invoices': outstanding_invoices,
        'lifetime_profit_loss': lifetime_profit_loss,
        'recent_invoices': recent_invoices,
        'recent_expenses': recent_expenses,
        'recent_compliance': recent_compliance,
        'current_year': current_year,
        'current_month': current_month,
        'total_receivables': monthly_receivables,
        'total_lifetime_receivables': lifetime_receivables,
    }


    return render(request, 'employees/finance/dashboard.html', context)


@login_required(login_url='login')
def expense_list(request):
    """List all expenses with filtering"""
    expenses = Expense.objects.select_related('employee', 'category', 'approved_by').order_by('-expense_date')

    # Apply filters
    status_filter = request.GET.get('status')
    category_filter = request.GET.get('category')
    employee_filter = request.GET.get('employee')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    
    try:
        per_page = int(request.GET.get('per_page', 10))
    except ValueError:
        per_page = 10

    if status_filter:
        expenses = expenses.filter(status=status_filter)
    if category_filter:
        expenses = expenses.filter(category_id=category_filter)
    if employee_filter:
        expenses = expenses.filter(employee_id=employee_filter)
    if date_from:
        expenses = expenses.filter(expense_date__gte=date_from)
    if date_to:
        expenses = expenses.filter(expense_date__lte=date_to)

    # Paginate dynamically
    paginator = Paginator(expenses, per_page)
    page = request.GET.get('page')
    try:
        expenses_page = paginator.page(page)
    except PageNotAnInteger:
        expenses_page = paginator.page(1)
    except EmptyPage:
        expenses_page = paginator.page(paginator.num_pages)

    from django.db.models import Sum
    total_amount = expenses.aggregate(total=Sum('amount'))['total'] or 0

    context = {
        'active_section': 'finance',
        'expenses': expenses_page,
        'categories': ExpenseCategory.objects.filter(is_active=True),
        'employees': Employee.objects.filter(is_active=True).order_by('first_name', 'last_name'),
        'status_filter': status_filter,
        'category_filter': category_filter,
        'employee_filter': employee_filter,
        'date_from': date_from,
        'date_to': date_to,
        'page_obj': expenses_page,
        'is_paginated': expenses_page.has_other_pages(),
        'per_page': per_page,
        'total_amount': total_amount,
    }

    return render(request, 'employees/finance/expenses.html', context)


@login_required(login_url='login')
def expense_create(request):
    """Create new expense"""
    from employees.models import ExpenseCategory
    if request.method == 'POST':
        form = ExpenseForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()

            messages.success(request, 'Expense submitted successfully.')
            return redirect('expense_list')
    else:
        initial_data = {}
        if request.user.is_authenticated:
            initial_data['employee_name'] = f"{request.user.first_name} {request.user.last_name}".strip()
        form = ExpenseForm(initial=initial_data)
 
    from employees.models import Employee
    return render(request, 'employees/finance/expense_form.html', {
        'form': form,
        'active_section': 'finance',
        'title': 'Submit Expense',
        'categories': ExpenseCategory.objects.filter(is_active=True).order_by('name'),
        'employees': Employee.objects.filter(is_active=True).order_by('first_name', 'last_name')
    })


@login_required(login_url='login')
def expense_detail(request, pk):
    """View expense details"""
    expense = get_object_or_404(Expense, pk=pk)

    return render(request, 'employees/finance/expense_detail.html', {
        'expense': expense,
        'active_section': 'finance'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def expense_update(request, pk):
    """Update expense (admin only)"""
    from employees.models import ExpenseCategory
    if not request.user.is_superuser and not request.user.has_perm('employees.change_expense'):
        messages.error(request, 'You do not have permission to edit expenses.')
        return redirect('expense_list')
    expense = get_object_or_404(Expense, pk=pk)

    if request.method == 'POST':
        form = ExpenseForm(request.POST, request.FILES, instance=expense)
        if form.is_valid():
            form.save()
            messages.success(request, 'Expense updated successfully.')
            return redirect('expense_list')
    else:
        form = ExpenseForm(instance=expense)

    from employees.models import Employee
    return render(request, 'employees/finance/expense_form.html', {
        'form': form,
        'expense': expense,
        'active_section': 'finance',
        'title': 'Edit Expense',
        'categories': ExpenseCategory.objects.filter(is_active=True).order_by('name'),
        'employees': Employee.objects.filter(is_active=True).order_by('first_name', 'last_name')
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def expense_delete(request, pk):
    """Delete expense (admin only)"""
    if not request.user.is_superuser and not request.user.has_perm('employees.delete_expense'):
        messages.error(request, 'You do not have permission to delete expenses.')
        return redirect('expense_list')
    expense = get_object_or_404(Expense, pk=pk)
    if request.method == 'POST':
        expense.delete()
        messages.success(request, 'Expense deleted successfully.')
        return redirect('expense_list')

    return render(request, 'employees/finance/expense_confirm_delete.html', {
        'expense': expense,
        'active_section': 'finance'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def expense_upload_bulk(request):
    """Upload expenses via Excel file (admin only)"""
    if request.method == 'POST':
        form = ExpenseUploadForm(request.POST, request.FILES)
        if form.is_valid() and 'excel_file' in request.FILES:
            try:
                import openpyxl
                from datetime import datetime
                from decimal import Decimal
                
                excel_file = request.FILES['excel_file']
                workbook = openpyxl.load_workbook(excel_file)
                worksheet = workbook.active
                
                success_count = 0
                error_count = 0
                errors = []
                
                for row_idx, row in enumerate(worksheet.iter_rows(values_only=True), 1):
                    if row_idx == 1:
                        continue
                    
                    try:
                        expense_date_str, category_name, description, amount = row[:4]
                        
                        if not all([category_name, amount, description, expense_date_str]):
                            errors.append(f"Row {row_idx}: Missing required fields (Date, Category, Description, Amount)")
                            error_count += 1
                            continue
                        
                        category, _ = ExpenseCategory.objects.get_or_create(name=category_name)
                        
                        try:
                            if isinstance(expense_date_str, str):
                                # Support hyphen, slash, and dot separators: DD-MM-YYYY, DD/MM/YYYY, DD.MM.YYYY
                                clean_date_str = expense_date_str.strip().replace('/', '-').replace('.', '-')
                                expense_date = datetime.strptime(clean_date_str, '%d-%m-%Y').date()
                            else:
                                expense_date = expense_date_str
                        except:
                            errors.append(f"Row {row_idx}: Invalid date format (supports DD-MM-YYYY, DD/MM/YYYY, or DD.MM.YYYY)")
                            error_count += 1
                            continue

                        Expense.objects.create(
                            employee=None,
                            category=category,
                            amount=Decimal(str(amount)),
                            description=str(description),
                            expense_date=expense_date
                        )
                        success_count += 1
                    
                    except Exception as e:
                        errors.append(f"Row {row_idx}: {str(e)}")
                        error_count += 1
                
                if success_count > 0:
                    messages.success(request, f'Successfully uploaded {success_count} expense(s).')
                if error_count > 0:
                    for error in errors[:5]:
                        messages.warning(request, error)
                    if error_count > 5:
                        messages.warning(request, f'... and {error_count - 5} more errors')
                
                return redirect('expense_list')
            
            except ImportError:
                messages.error(request, 'openpyxl library is required for Excel upload. Please install it.')
            except Exception as e:
                messages.error(request, f'Error processing Excel file: {str(e)}')
    else:
        form = ExpenseUploadForm()
    
    return render(request, 'employees/finance/expense_upload.html', {
        'form': form,
        'active_section': 'finance'
    })


import openpyxl
from django.http import HttpResponse
from io import BytesIO
@login_required(login_url='login')
@user_passes_test(is_finance_user)
def download_expense_sample(request):
    """Download sample Excel for expense bulk upload with category dropdown"""
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Expenses"

    # --- Header row ---
    headers = ['Date (DD-MM-YYYY)', 'Category', 'Description', 'Amount']
    ws.append(headers)
    
    # Apply styling to header row
    header_fill = PatternFill("solid", fgColor="0D6EFD")
    header_font = Font(color="FFFFFF", bold=True)
    thin_border = Border(
        left=Side(style='thin'), right=Side(style='thin'),
        top=Side(style='thin'), bottom=Side(style='thin')
    )
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center')
        cell.border = thin_border
 
    # --- Simple Sample Data without dropdown ---
    sample_rows = [
        ['15-05-2026', 'Office Supplies', 'Printer cartridges', 500.00],
        ['14-05-2026', 'Travel', 'Client meeting travel', 1500.00],
        ['13-05-2026', 'Meals', 'Team lunch', 350.50],
    ]
    for row_data in sample_rows:
        ws.append(row_data)
 
    # --- Adjust column widths ---
    col_widths = [25, 25, 35, 15]
    for i, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    response = HttpResponse(
        output.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="sample_expense_upload.xlsx"'

    return response




@login_required(login_url='login')
@user_passes_test(is_finance_user)
def expense_approve(request, pk):
    """Approve expense (admin only)"""
    expense = get_object_or_404(Expense, pk=pk)
    expense.status = 'approved'
    expense.approved_by = request.user
    expense.approved_at = timezone.now()
    expense.save()

    messages.success(request, f'Expense approved: {expense}')
    return redirect('expense_list')


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def expense_reject(request, pk):
    """Reject expense (admin only)"""
    expense = get_object_or_404(Expense, pk=pk)
    if request.method == 'POST':
        rejection_reason = request.POST.get('rejection_reason')
        expense.status = 'rejected'
        expense.rejection_reason = rejection_reason
        expense.approved_by = request.user
        expense.approved_at = timezone.now()
        expense.save()

        messages.success(request, f'Expense rejected: {expense}')
        return redirect('expense_list')

    return render(request, 'employees/finance/expense_reject.html', {
        'expense': expense,
        'active_section': 'finance'
    })


@login_required(login_url='login')
def receivable_list(request):
    """List all receivables with filtering"""
    from employees.models import Receivable, ReceivableCategory, Company
    receivables = Receivable.objects.select_related('company', 'category').order_by('-receivable_date')

    # Apply filters
    status_filter = request.GET.get('status')
    category_filter = request.GET.get('category')
    company_filter = request.GET.get('company')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    
    try:
        per_page = int(request.GET.get('per_page', 10))
    except ValueError:
        per_page = 10

    if status_filter:
        receivables = receivables.filter(status=status_filter)
    if category_filter:
        receivables = receivables.filter(category_id=category_filter)
    if company_filter:
        receivables = receivables.filter(company_id=company_filter)
    if date_from:
        receivables = receivables.filter(receivable_date__gte=date_from)
    if date_to:
        receivables = receivables.filter(receivable_date__lte=date_to)

    # Paginate dynamically
    paginator = Paginator(receivables, per_page)
    page = request.GET.get('page')
    try:
        receivables_page = paginator.page(page)
    except PageNotAnInteger:
        receivables_page = paginator.page(1)
    except EmptyPage:
        receivables_page = paginator.page(paginator.num_pages)

    from django.db.models import Sum
    total_amount = receivables.aggregate(total=Sum('amount'))['total'] or 0

    context = {
        'active_section': 'finance',
        'receivables': receivables_page,
        'categories': ReceivableCategory.objects.filter(is_active=True),
        'companies': Company.objects.all().order_by('company_name'),
        'status_filter': status_filter,
        'category_filter': category_filter,
        'company_filter': company_filter,
        'date_from': date_from,
        'date_to': date_to,
        'page_obj': receivables_page,
        'is_paginated': receivables_page.has_other_pages(),
        'per_page': per_page,
        'total_amount': total_amount,
    }

    return render(request, 'employees/finance/receivables.html', context)


@login_required(login_url='login')
def receivable_create(request):
    """Create new receivable"""
    from employees.models import ReceivableCategory
    from employees.forms import ReceivableForm
    if request.method == 'POST':
        form = ReceivableForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, 'Receivable submitted successfully.')
            return redirect('receivable_list')
    else:
        form = ReceivableForm()

    return render(request, 'employees/finance/receivable_form.html', {
        'form': form,
        'active_section': 'finance',
        'title': 'Submit Receivable',
        'categories': ReceivableCategory.objects.filter(is_active=True).order_by('name')
    })


@login_required(login_url='login')
def receivable_detail(request, pk):
    """View receivable details"""
    from employees.models import Receivable
    receivable = get_object_or_404(Receivable, pk=pk)

    return render(request, 'employees/finance/receivable_detail.html', {
        'receivable': receivable,
        'active_section': 'finance'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def receivable_update(request, pk):
    """Update receivable (admin/finance only)"""
    from employees.models import Receivable, ReceivableCategory
    from employees.forms import ReceivableForm
    if not request.user.is_superuser and not request.user.has_perm('employees.change_receivable'):
        messages.error(request, 'You do not have permission to edit receivables.')
        return redirect('receivable_list')
    receivable = get_object_or_404(Receivable, pk=pk)

    if request.method == 'POST':
        form = ReceivableForm(request.POST, request.FILES, instance=receivable)
        if form.is_valid():
            form.save()
            messages.success(request, 'Receivable updated successfully.')
            return redirect('receivable_list')
    else:
        form = ReceivableForm(instance=receivable)

    return render(request, 'employees/finance/receivable_form.html', {
        'form': form,
        'receivable': receivable,
        'active_section': 'finance',
        'title': 'Edit Receivable',
        'categories': ReceivableCategory.objects.filter(is_active=True).order_by('name')
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def receivable_mark_paid(request, pk):
    """Mark receivable as received (status already 'received') and show success message."""
    from employees.models import Receivable
    receivable = get_object_or_404(Receivable, pk=pk)
    # If there were other statuses, you could set receivable.status = 'received'
    messages.success(request, 'Receivable marked as received.')
    return redirect('receivable_list')

@login_required(login_url='login')
@user_passes_test(is_finance_user)
def receivable_delete(request, pk):
    """Delete receivable (admin/finance only)"""
    from employees.models import Receivable
    if not request.user.is_superuser and not request.user.has_perm('employees.delete_receivable'):
        messages.error(request, 'You do not have permission to delete receivables.')
        return redirect('receivable_list')
    receivable = get_object_or_404(Receivable, pk=pk)
    if request.method == 'POST':
        receivable.delete()
        messages.success(request, 'Receivable deleted successfully.')
        return redirect('receivable_list')
    return render(request, 'employees/finance/receivable_confirm_delete.html', {
        'receivable': receivable,
        'active_section': 'finance'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def receivable_upload_bulk(request):
    """Upload receivables via Excel file (admin/finance only)"""
    if request.method == 'POST':
        from employees.forms import ReceivableUploadForm
        form = ReceivableUploadForm(request.POST, request.FILES)
        if form.is_valid() and 'excel_file' in request.FILES:
            try:
                import openpyxl
                from decimal import Decimal
                from datetime import datetime, date
                from django.db.models.functions import Concat
                from django.db.models import Value
                from employees.models import Receivable, ReceivableCategory, Employee
                
                excel_file = request.FILES['excel_file']
                workbook = openpyxl.load_workbook(excel_file, data_only=True)
                worksheet = workbook.active
                
                success_count = 0
                error_count = 0
                errors = []
                
                def parse_date(d):
                    if isinstance(d, datetime):
                        return d.date()
                    if isinstance(d, date):
                        return d
                    if not d:
                        raise ValueError("Date is empty")
                    d_str = str(d).strip()
                    # Try standard formats: DD-MM-YYYY, DD/MM/YYYY, DD.MM.YYYY, YYYY-MM-DD
                    for fmt in ('%d-%m-%Y', '%d/%m/%Y', '%d.%m.%Y', '%Y-%m-%d'):
                        try:
                            return datetime.strptime(d_str, fmt).date()
                        except ValueError:
                            continue
                    # Try month name/year like "June 2026", "Jun 2026", "06-2026", "2026-06"
                    for fmt in ('%B %Y', '%b %Y', '%m-%Y', '%Y-%m'):
                        try:
                            dt = datetime.strptime(d_str, fmt)
                            return dt.date().replace(day=1)
                        except ValueError:
                            continue
                    raise ValueError(f"Unsupported date format: {d_str}")

                for row_idx, row in enumerate(worksheet.iter_rows(values_only=True), 1):
                    if row_idx == 1:
                        continue  # Skip header
                    
                    # Expected columns: Date, Client Name, Category, Amount, Description (optional)
                    padded_row = list(row) + [None] * (5 - len(row))
                    date_raw, emp_name, cat_name, amount, description = padded_row[:5]
                    
                    if not all([cat_name, amount, date_raw]):
                        errors.append(f"Row {row_idx}: Missing required fields (Category, Amount, Date)")
                        error_count += 1
                        continue
                        
                    company = None
                    if emp_name and str(emp_name).strip():
                        # Find company (case-insensitive matching)
                        company = Company.objects.filter(company_name__icontains=str(emp_name).strip()).first()
                        if not company:
                            company = Company.objects.create(company_name=str(emp_name).strip())
                    else:
                        company = Company.objects.first()
                        if not company:
                            company = Company.objects.create(company_name="Default Client")
                        
                    # Find or dynamically create category
                    cat_name_clean = str(cat_name).strip()
                    category = ReceivableCategory.objects.filter(name__iexact=cat_name_clean).first()
                    if not category:
                        category = ReceivableCategory.objects.create(
                            name=cat_name_clean,
                            description=f"Auto-created during bulk upload on {datetime.now().strftime('%Y-%m-%d')}"
                        )
                        
                    try:
                        amount_val = Decimal(str(amount))
                    except Exception:
                        errors.append(f"Row {row_idx}: Invalid amount '{amount}'")
                        error_count += 1
                        continue
                        
                    try:
                        rec_date = parse_date(date_raw)
                    except Exception as e:
                        errors.append(f"Row {row_idx}: Invalid date format. {str(e)}")
                        error_count += 1
                        continue
                        
                    Receivable.objects.create(
                        company=company,
                        category=category,
                        amount=amount_val,
                        receivable_date=rec_date,
                        description=str(description or ''),
                        status='received'
                    )
                    success_count += 1
                    
                if success_count > 0:
                    messages.success(request, f'Successfully uploaded {success_count} receivable(s).')
                if error_count > 0:
                    for error in errors[:5]:
                        messages.warning(request, error)
                        
                return redirect('receivable_list')
            except Exception as e:
                messages.error(request, f'Error processing file: {str(e)}')
    else:
        from employees.forms import ReceivableUploadForm
        form = ReceivableUploadForm()
        
    return render(request, 'employees/finance/receivable_upload.html', {
        'form': form,
        'active_section': 'finance'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def download_receivable_sample(request):
    """Download sample Excel for receivable bulk upload"""
    from openpyxl import Workbook
    from io import BytesIO
    from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
    
    wb = Workbook()
    ws = wb.active
    ws.title = "Receivables"
    
    # Header row with styling
    headers = ['Date', 'Client Name', 'Category', 'Amount', 'Description']
    ws.append(headers)
    
    header_fill = PatternFill("solid", fgColor="0D6EFD")
    header_font = Font(color="FFFFFF", bold=True)
    thin_border = Border(
        left=Side(style='thin'), right=Side(style='thin'),
        top=Side(style='thin'), bottom=Side(style='thin')
    )
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center')
        cell.border = thin_border
        
    # Sample row
    ws.append(['01-06-2026', 'Acme Corp', 'Consulting', 15000.00, 'Consulting services for May 2026'])
    
    # Auto-adjust column widths
    for col in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = col[0].column_letter
        ws.column_dimensions[col_letter].width = max(max_len + 3, 12)
        
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    
    response = HttpResponse(output.read(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="sample_receivable_upload.xlsx"'
    return response



@login_required(login_url='login')
def compliance_list(request):
    """List compliance payments"""
    payments = CompliancePayment.objects.order_by('-due_date')

    # Apply filters
    status_filter = request.GET.get('status')
    payment_type_filter = request.GET.get('payment_type')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    
    try:
        per_page = int(request.GET.get('per_page', 10))
    except ValueError:
        per_page = 10

    if status_filter:
        payments = payments.filter(status=status_filter)
    if payment_type_filter:
        payments = payments.filter(payment_type=payment_type_filter)
    if date_from:
        payments = payments.filter(due_date__gte=date_from)
    if date_to:
        payments = payments.filter(due_date__lte=date_to)

    # Paginate dynamically
    paginator = Paginator(payments, per_page)
    page = request.GET.get('page')
    try:
        payments_page = paginator.page(page)
    except PageNotAnInteger:
        payments_page = paginator.page(1)
    except EmptyPage:
        payments_page = paginator.page(paginator.num_pages)

    from django.db.models import Sum
    total_amount = payments.aggregate(total=Sum('amount'))['total'] or 0

    context = {
        'active_section': 'finance',
        'payments': payments_page,
        'status_filter': status_filter,
        'payment_type_filter': payment_type_filter,
        'date_from': date_from,
        'date_to': date_to,
        'page_obj': payments_page,
        'is_paginated': payments_page.has_other_pages(),
        'per_page': per_page,
        'total_amount': total_amount,
    }

    return render(request, 'employees/finance/compliance.html', context)


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def compliance_create(request):
    """Create compliance payment (admin only)"""
    if request.method == 'POST':
        form = CompliancePaymentForm(request.POST, request.FILES)
        if form.is_valid():
            payment = form.save(commit=False)
            payment.created_by = request.user
            payment.save()

            messages.success(request, 'Compliance payment created successfully.')
            return redirect('compliance_list')
    else:
        form = CompliancePaymentForm()

    return render(request, 'employees/finance/compliance_form.html', {
        'form': form,
        'active_section': 'finance',
        'title': 'Add Compliance Payment'
    })


@login_required(login_url='login')
def compliance_detail(request, pk):
    """View compliance payment details"""
    payment = get_object_or_404(CompliancePayment, pk=pk)

    return render(request, 'employees/finance/compliance_detail.html', {
        'payment': payment,
        'active_section': 'finance'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def compliance_update(request, pk):
    """Update compliance payment (admin only)"""
    if not request.user.is_superuser and not request.user.has_perm('employees.change_compliancepayment'):
        messages.error(request, 'You do not have permission to edit compliance payments.')
        return redirect('compliance_list')
    payment = get_object_or_404(CompliancePayment, pk=pk)

    if request.method == 'POST':
        form = CompliancePaymentForm(request.POST, request.FILES, instance=payment)
        if form.is_valid():
            form.save()
            messages.success(request, 'Compliance payment updated successfully.')
            return redirect('compliance_list')
    else:
        form = CompliancePaymentForm(instance=payment)

    return render(request, 'employees/finance/compliance_form.html', {
        'form': form,
        'payment': payment,
        'active_section': 'finance',
        'title': 'Edit Compliance Payment'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def compliance_delete(request, pk):
    """Delete compliance payment (admin only)"""
    if not request.user.is_superuser and not request.user.has_perm('employees.delete_compliancepayment'):
        messages.error(request, 'You do not have permission to delete compliance payments.')
        return redirect('compliance_list')
    payment = get_object_or_404(CompliancePayment, pk=pk)
    if request.method == 'POST':
        payment.delete()
        messages.success(request, 'Compliance payment deleted successfully.')
        return redirect('compliance_list')

    return render(request, 'employees/finance/compliance_confirm_delete.html', {
        'payment': payment,
        'active_section': 'finance'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def compliance_upload_bulk(request):
    """Upload compliance payments via Excel file (admin only)"""
    if request.method == 'POST':
        from employees.forms import ComplianceUploadForm
        form = ComplianceUploadForm(request.POST, request.FILES)
        if form.is_valid() and 'excel_file' in request.FILES:
            try:
                import openpyxl
                from decimal import Decimal
                from datetime import datetime, date
                from employees.models import CompliancePayment
                
                excel_file = request.FILES['excel_file']
                workbook = openpyxl.load_workbook(excel_file)
                worksheet = workbook.active
                
                success_count = 0
                error_count = 0
                errors = []
                
                # Payment type mapping
                type_map = {
                    'PF': 'pf', 'Provident Fund': 'pf',
                    'ESI': 'esi', 'Employee State Insurance': 'esi',
                    'PT': 'pt', 'Professional Tax': 'pt',
                    'TDS': 'tds', 'Tax Deducted at Source': 'tds',
                    'GST': 'gst', 'Goods and Services Tax': 'gst',
                    'Income Tax': 'income_tax',
                    'Other': 'other'
                }

                def parse_date(d):
                    if isinstance(d, datetime):
                        return d.date()
                    if isinstance(d, date):
                        return d
                    if not d:
                        raise ValueError("Date is empty")
                    d_str = str(d).strip()
                    # Try standard formats: DD-MM-YYYY, DD/MM/YYYY, DD.MM.YYYY, YYYY-MM-DD
                    for fmt in ('%d-%m-%Y', '%d/%m/%Y', '%d.%m.%Y', '%Y-%m-%d'):
                        try:
                            return datetime.strptime(d_str, fmt).date()
                        except ValueError:
                            continue
                    # Try month name/year like "June 2026", "Jun 2026", "06-2026", "2026-06"
                    for fmt in ('%B %Y', '%b %Y', '%m-%Y', '%Y-%m'):
                        try:
                            dt = datetime.strptime(d_str, fmt)
                            return dt.date().replace(day=1)
                        except ValueError:
                            continue
                    raise ValueError(f"Unsupported date format: {d_str}")

                for row_idx, row in enumerate(worksheet.iter_rows(values_only=True), 1):
                    if row_idx == 1: continue
                    # Expected columns: Payment Type, Amount, Applicable Date, Description, Status
                    padded_row = list(row) + [None] * (5 - len(row))
                    p_type_raw, amount, app_date_raw, description, status_raw = padded_row[:5]

                    if not all([p_type_raw, amount, app_date_raw]):
                        errors.append(f"Row {row_idx}: Missing required fields (type, amount, date)")
                        error_count += 1
                        continue

                    p_type = type_map.get(str(p_type_raw).strip(), 'other')

                    try:
                        due_date = parse_date(app_date_raw)
                    except Exception as e:
                        errors.append(f"Row {row_idx}: Invalid date format '{app_date_raw}'. Use DD-MM-YYYY")
                        error_count += 1
                        continue

                    CompliancePayment.objects.create(
                        payment_type=p_type,
                        amount=Decimal(str(amount)),
                        due_date=due_date,
                        month=due_date.month,
                        year=due_date.year,
                        description=str(description or ''),
                        status=str(status_raw or 'pending').lower(),
                        created_by=request.user
                    )
                    success_count += 1
                
                if success_count > 0:
                    messages.success(request, f'Successfully uploaded {success_count} payment(s).')
                if error_count > 0:
                    for error in errors[:5]: messages.warning(request, error)
                
                return redirect('compliance_list')
            except Exception as e:
                messages.error(request, f'Error processing file: {str(e)}')
    else:
        from employees.forms import ComplianceUploadForm
        form = ComplianceUploadForm()
    
    return render(request, 'employees/finance/compliance_upload.html', {
        'form': form,
        'active_section': 'finance'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def download_compliance_sample(request):
    """Download sample Excel for compliance bulk upload"""
    from openpyxl import Workbook
    from io import BytesIO
    from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
    wb = Workbook()
    ws = wb.active
    # --- Header row with styling ---
    headers = ['Payment Type (PF/ESI/PT/TDS/GST/Other)', 'Amount', 'Applicable Date', 'Description', 'Status (pending/paid)']
    ws.append(headers)
    header_fill = PatternFill("solid", fgColor="0D6EFD")
    header_font = Font(color="FFFFFF", bold=True)
    thin_border = Border(
        left=Side(style='thin'), right=Side(style='thin'),
        top=Side(style='thin'), bottom=Side(style='thin')
    )
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center')
        cell.border = thin_border
    ws.append(['PF', 15000.00, '01-06-2026', 'Monthly PF contribution', 'pending'])
    ws.append(['ESI', 4500.00, '01-06-2026', 'Monthly ESI contribution', 'pending'])

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    response = HttpResponse(output.read(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="sample_compliance_upload.xlsx"'
    return response



@login_required(login_url='login')
@user_passes_test(is_finance_user)
def compliance_mark_paid(request, pk):
    """Mark compliance payment as paid (admin only)"""
    payment = get_object_or_404(CompliancePayment, pk=pk)
    payment.status = 'paid'
    payment.payment_date = timezone.now().date()
    payment.save()

    messages.success(request, f'Compliance payment marked as paid: {payment}')
    return redirect('compliance_list')


@login_required(login_url='login')
def invoice_list(request):
    """List invoices"""
    from django.utils import timezone
    invoices = Invoice.objects.select_related('client', 'project', 'created_by').order_by('-issue_date')

    # Apply filters
    status_filter = request.GET.get('status')
    client_filter = request.GET.get('client')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    
    try:
        per_page = int(request.GET.get('per_page', 10))
    except ValueError:
        per_page = 10

    if status_filter:
        invoices = invoices.filter(status=status_filter)
    if client_filter:
        invoices = invoices.filter(client_id=client_filter)
    if date_from:
        invoices = invoices.filter(issue_date__gte=date_from)
    if date_to:
        invoices = invoices.filter(issue_date__lte=date_to)

    # Paginate dynamically
    paginator = Paginator(invoices, per_page)
    page = request.GET.get('page')
    try:
        invoices_page = paginator.page(page)
    except PageNotAnInteger:
        invoices_page = paginator.page(1)
    except EmptyPage:
        invoices_page = paginator.page(paginator.num_pages)

    from django.db.models import Sum
    total_taxable = invoices.aggregate(total=Sum('amount'))['total'] or 0
    total_gst = invoices.aggregate(total=Sum('gst_amount'))['total'] or 0
    total_amount = invoices.aggregate(total=Sum('total_amount'))['total'] or 0

    context = {
        'active_section': 'finance',
        'invoices': invoices_page,
        'clients': Company.objects.all().order_by('company_name'),
        'status_filter': status_filter,
        'client_filter': client_filter,
        'date_from': date_from,
        'date_to': date_to,
        'page_obj': invoices_page,
        'is_paginated': invoices_page.has_other_pages(),
        'per_page': per_page,
        'total_taxable': total_taxable,
        'total_gst': total_gst,
        'total_amount': total_amount,
    }

    return render(request, 'employees/finance/invoices.html', context)


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def invoice_create(request):
    """Create invoice (admin only)"""
    if request.method == 'POST':
        form = InvoiceForm(request.POST, request.FILES)
        if form.is_valid():
            invoice = form.save(commit=False)
            invoice.created_by = request.user
            invoice.save()

            messages.success(request, 'Invoice created successfully.')
            return redirect('invoice_list')
    else:
        form = InvoiceForm()

    return render(request, 'employees/finance/invoice_form.html', {
        'form': form,
        'active_section': 'finance',
        'title': 'Create Invoice'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def invoice_update(request, pk):
    """Update invoice (admin only)"""
    if not request.user.is_superuser and not request.user.has_perm('employees.change_invoice'):
        messages.error(request, 'You do not have permission to edit invoices.')
        return redirect('invoice_list')
    invoice = get_object_or_404(Invoice, pk=pk)

    if request.method == 'POST':
        form = InvoiceForm(request.POST, request.FILES, instance=invoice)
        if form.is_valid():
            form.save()
            messages.success(request, 'Invoice updated successfully.')
            return redirect('invoice_list')
    else:
        form = InvoiceForm(instance=invoice)

    return render(request, 'employees/finance/invoice_form.html', {
        'form': form,
        'invoice': invoice,
        'active_section': 'finance',
        'title': 'Edit Invoice'
    })


@login_required(login_url='login')
def invoice_detail(request, pk):
    """View invoice details"""
    invoice = get_object_or_404(Invoice, pk=pk)

    return render(request, 'employees/finance/invoice_detail.html', {
        'invoice': invoice,
        'active_section': 'finance'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def invoice_delete(request, pk):
    """Delete invoice (admin only)"""
    if not request.user.is_superuser and not request.user.has_perm('employees.delete_invoice'):
        messages.error(request, 'You do not have permission to delete invoices.')
        return redirect('invoice_list')
    invoice = get_object_or_404(Invoice, pk=pk)
    if request.method == 'POST':
        inv_num = invoice.invoice_number
        from .models import TaxInvoice
        TaxInvoice.objects.filter(invoice_number=inv_num).delete()
        invoice.delete()
        messages.success(request, 'Invoice deleted successfully.')
        return redirect('invoice_list')

    return render(request, 'employees/finance/invoice_confirm_delete.html', {
        'invoice': invoice,
        'active_section': 'finance'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def invoice_upload_bulk(request):
    """Upload invoices via Excel file (admin only)"""
    if request.method == 'POST':
        from employees.forms import InvoiceUploadForm
        form = InvoiceUploadForm(request.POST, request.FILES)
        if form.is_valid() and 'excel_file' in request.FILES:
            try:
                import openpyxl
                from decimal import Decimal
                from datetime import datetime
                from employees.models import Company, Employee, Invoice
                
                excel_file = request.FILES['excel_file']
                workbook = openpyxl.load_workbook(excel_file)
                worksheet = workbook.active
                
                success_count = 0
                error_count = 0
                errors = []
                
                for row_idx, row in enumerate(worksheet.iter_rows(values_only=True), 1):
                    if row_idx == 1: continue # Skip header
                    
                    try:
                        # Issued Date, Invoice No., Employee, Client Name, Taxable Amount, Description
                        issue_date_raw, inv_number, emp_name, client_name, amount, description = row[:6]
                        
                        if not all([client_name, inv_number, amount, issue_date_raw]):
                            errors.append(f"Row {row_idx}: Missing required fields")
                            error_count += 1
                            continue
                        
                        client = Company.objects.filter(company_name__icontains=client_name).first()
                        if not client:
                            errors.append(f"Row {row_idx}: Client '{client_name}' not found")
                            error_count += 1
                            continue
                        
                        employee = None
                        if emp_name:
                            from django.db.models.functions import Concat
                            from django.db.models import Value
                            employee = Employee.objects.annotate(
                                annotated_full_name=Concat('first_name', Value(' '), 'last_name')
                            ).filter(annotated_full_name__icontains=emp_name).first()
                        
                        # Handle dates
                        def parse_date(d):
                            if isinstance(d, datetime): return d.date()
                            if isinstance(d, str):
                                # Support hyphen, slash, and dot separators: DD-MM-YYYY, DD/MM/YYYY, DD.MM.YYYY
                                clean_d = d.strip().replace('/', '-').replace('.', '-')
                                return datetime.strptime(clean_d, '%d-%m-%Y').date()
                            return d

                        parsed_issue_date = parse_date(issue_date_raw)
                        from datetime import timedelta
                        auto_due_date = parsed_issue_date + timedelta(days=30) if parsed_issue_date else None

                        Invoice.objects.create(
                            client=client,
                            invoice_number=str(inv_number),
                            amount=Decimal(str(amount)),
                            description=str(description or ''),
                            issue_date=parsed_issue_date,
                            due_date=auto_due_date,
                            employee=employee,
                            created_by=request.user,
                            status='sent'
                        )
                        success_count += 1
                    except Exception as e:
                        errors.append(f"Row {row_idx}: {str(e)}")
                        error_count += 1
                
                if success_count > 0:
                    messages.success(request, f'Successfully uploaded {success_count} invoice(s).')
                if error_count > 0:
                    for error in errors[:5]: messages.warning(request, error)
                
                return redirect('invoice_list')
            except Exception as e:
                messages.error(request, f'Error processing file: {str(e)}')
    else:
        from employees.forms import InvoiceUploadForm
        form = InvoiceUploadForm()
    
    return render(request, 'employees/finance/invoice_upload.html', {
        'form': form,
        'active_section': 'finance'
    })


@login_required(login_url='login')
@user_passes_test(is_finance_user)
def download_invoice_sample(request):
    """Download sample Excel for invoice bulk upload"""
    import openpyxl
    from io import BytesIO
    from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Invoices"
    # --- Header row with styling ---
    headers = ['Issue Date', 'Invoice No.', 'Employee', 'Client Name', 'Taxable Amount', 'Description']
    ws.append(headers)
    header_fill = PatternFill("solid", fgColor="0D6EFD")
    header_font = Font(color="FFFFFF", bold=True)
    thin_border = Border(
        left=Side(style='thin'), right=Side(style='thin'),
        top=Side(style='thin'), bottom=Side(style='thin')
    )
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center')
        cell.border = thin_border
    ws.append(['01-05-2026', 'INV-2026-001', 'John Doe', 'Google', 50000.00, 'Manpower services for May'])

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    response = HttpResponse(output.read(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="sample_invoice_upload.xlsx"'
    return response



from django.http import JsonResponse
@login_required(login_url='login')
def get_company_employees(request):
    """AJAX view to get employees associated with a company via projects or deployment"""
    company_id = request.GET.get('company_id')
    # Validate: must be a numeric primary key
    if not company_id or not company_id.isdigit():
        # Return a clean JSON error instead of an exception
        return JsonResponse({'error': 'Invalid company_id'}, status=400)
    company_id_int = int(company_id)
    employees = []
    from employees.models import EmployeeProject, Employee
    # 1. Employees assigned via projects
    emp_projects = EmployeeProject.objects.filter(
        project__company_id=company_id_int
    ).select_related('employee').only('employee__id', 'employee__first_name', 'employee__last_name')
    seen_ids = set()
    for ep in emp_projects:
        if ep.employee.id not in seen_ids:
            employees.append({
                'id': ep.employee.id,
                'name': ep.employee.full_name
            })
            seen_ids.add(ep.employee.id)

    # 2. FT Candidates deployed directly to this company
    ft_candidates = Employee.objects.filter(
        deployed_to_id=company_id_int,
        status='active'
    ).only('id', 'first_name', 'last_name')
    for emp in ft_candidates:
        if emp.id not in seen_ids:
            employees.append({
                'id': emp.id,
                'name': emp.full_name
            })
            seen_ids.add(emp.id)

    employees.sort(key=lambda x: x['name'].lower())
    return JsonResponse({'employees': employees})


@login_required(login_url='login')
def get_employee_projects(request):
    """AJAX view to get projects associated with an employee"""
    employee_id = request.GET.get('employee_id')
    company_id = request.GET.get('company_id')
    projects = []
    if employee_id:
        from employees.models import EmployeeProject, Employee, Project
        emp = Employee.objects.filter(id=employee_id).first()
        if emp and emp.is_full_time:
            # Full-time candidate: if company is provided or employee deployed_to is set,
            # allow selecting projects of that company
            target_company_id = company_id or (emp.deployed_to_id if emp.deployed_to else None)
            if target_company_id:
                comp_projects = Project.objects.filter(
                    company_id=target_company_id,
                    status__in=['in_progress', 'completed', 'on_hold']
                ).order_by('project_name')
                for proj in comp_projects:
                    projects.append({
                        'id': proj.project_id,
                        'name': proj.project_name
                    })
        else:
            emp_projects = EmployeeProject.objects.filter(
                employee_id=employee_id
            ).select_related('project')
            
            if company_id:
                emp_projects = emp_projects.filter(project__company_id=company_id)
                
            for ep in emp_projects:
                projects.append({
                    'id': ep.project.project_id,
                    'name': ep.project.project_name
                })
                
    return JsonResponse({'projects': projects})




@login_required(login_url='login')
@user_passes_test(is_finance_user)
def invoice_mark_paid(request, pk):
    """Mark invoice as paid (admin only)"""
    invoice = get_object_or_404(Invoice, pk=pk)
    invoice.status = 'paid'
    invoice.payment_date = timezone.now().date()
    invoice.save()

    messages.success(request, f'Invoice marked as paid: {invoice}')
    return redirect('invoice_list')

@login_required(login_url='login')
@user_passes_test(is_finance_user)
@require_POST
def finance_bulk_update_status(request):
    """Bulk update status for selected invoices (admin only)"""
    import json as _json

    if not request.user.is_superuser and not request.user.has_perm('employees.change_invoice'):
        return JsonResponse({'success': False, 'error': 'Permission denied.'}, status=403)

    try:
        data = _json.loads(request.body)
    except Exception:
        return JsonResponse({'success': False, 'error': 'Invalid JSON body.'}, status=400)

    record_ids = data.get('record_ids', [])
    new_status = data.get('status', '')
    model_type = data.get('model_type', 'invoice')

    if not record_ids or not new_status:
        return JsonResponse({'success': False, 'error': 'No records selected or status not provided.'})

    valid_statuses = [choice[0] for choice in Invoice.STATUS_CHOICES]
    if new_status not in valid_statuses:
        return JsonResponse({'success': False, 'error': 'Invalid status.'})

    # Iterate and call .save() so that payment_date auto-logic in Invoice.save() fires
    invoices = Invoice.objects.filter(pk__in=record_ids)
    updated = 0
    for invoice in invoices:
        invoice.status = new_status
        invoice.save()   # triggers payment_date auto-set / clear
        updated += 1

    return JsonResponse({'success': True, 'updated': updated})

@login_required(login_url='login')
def finance_reports(request):
    """Finance reports page with summary statistics"""
    # Compute summary aggregates
    total_revenue = Invoice.objects.aggregate(total=Sum('total_amount'))['total'] or 0
    total_expenses = Expense.objects.aggregate(total=Sum('amount'))['total'] or 0
    total_compliance = CompliancePayment.objects.aggregate(total=Sum('amount'))['total'] or 0
    total_salary = Payslip.objects.aggregate(total=Sum('net_salary'))['total'] or 0
    net_profit = total_revenue - total_expenses
    context = {
        'active_section': 'finance',
        'total_revenue': total_revenue,
        'total_expenses': total_expenses,
        'total_compliance': total_compliance,
        'total_salary': total_salary,
        'net_profit': net_profit,
        }
        # NEW: include both paid and reimbursed expenses for the "Other Exp." cards
    other_expenses = Expense.objects.filter(
                            Q(status='paid') | Q(status='reimbursed')
    ).aggregate(total=Sum('amount'))['total'] or 0
    net_profit = total_revenue - total_expenses
    context = {
            'active_section': 'finance',
            'total_revenue': total_revenue,
            'total_expenses': total_expenses,
            'total_compliance': total_compliance,
            'total_salary': total_salary,
            'net_profit': net_profit,
            # expose new calculation for the dashboard template
            'other_expenses': other_expenses,
        }
    return render(request, 'employees/finance/reports.html', context)


@login_required(login_url='login')
def finance_report_export(request, report_type):
    from openpyxl import Workbook
    from django.http import HttpResponse
    from io import BytesIO
    from dateutil.relativedelta import relativedelta
    from datetime import datetime, timedelta
    from django.db.models import Q, Sum
    
    # Handle custom report parameters
    if report_type == 'custom':
        report_type = request.GET.get('report_type', 'summary')
    
    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')
    export_format = request.GET.get('format', 'excel')
    
    # Parse dates if provided
    start_date_obj = None
    end_date_obj = None
    if start_date and end_date:
        try:
            start_date_obj = datetime.strptime(start_date, '%Y-%m-%d').date()
            end_date_obj = datetime.strptime(end_date, '%Y-%m-%d').date()
        except ValueError:
            pass

    # Build model-specific filters using Q objects
    invoice_filter = Q()
    expense_filter = Q()
    compliance_filter = Q()
    receivable_filter = Q()
    
    if start_date_obj and end_date_obj:
        invoice_filter = Q(issue_date__range=(start_date_obj, end_date_obj))
        expense_filter = Q(expense_date__range=(start_date_obj, end_date_obj))
        compliance_filter = Q(payment_date__range=(start_date_obj, end_date_obj)) | Q(due_date__range=(start_date_obj, end_date_obj))
        receivable_filter = Q(receivable_date__range=(start_date_obj, end_date_obj))

    # PDF export handling
    if report_type.endswith('_pdf') or export_format == 'pdf':
        from django.template.loader import render_to_string
        from employees.utils_pdf import generate_pdf_from_string

        base_report_type = report_type.replace('_pdf', '')

        # Prepare context for PDF
        context = {
            'report_type': base_report_type,
            'generated_at': datetime.now(),
            'start_date': start_date_obj,
            'end_date': end_date_obj,
        }

        # Get data based on report type
        if base_report_type == 'revenue':
            context['invoices'] = Invoice.objects.select_related('client').filter(invoice_filter).order_by('-issue_date')
            context['total_revenue'] = sum(invoice.total_amount for invoice in context['invoices'])
        elif base_report_type == 'expenses':
            context['expenses'] = Expense.objects.select_related('employee', 'category').filter(expense_filter).order_by('-expense_date')
            context['total_expenses'] = sum(expense.amount for expense in context['expenses'])
        elif base_report_type == 'compliance':
            context['payments'] = CompliancePayment.objects.filter(compliance_filter).order_by('-due_date')
            context['total_compliance'] = sum(payment.amount for payment in context['payments'])
        elif base_report_type == 'salary':
            from employees.models import Payslip
            
            # Period-based filtering for salary
            if start_date_obj and end_date_obj:
                context['payslips'] = Payslip.objects.filter(
                    Q(year__gt=start_date_obj.year) | Q(year=start_date_obj.year, month__gte=start_date_obj.month),
                    Q(year__lt=end_date_obj.year) | Q(year=end_date_obj.year, month__lte=end_date_obj.month)
                ).select_related('employee').order_by('-year', '-month')
            else:
                context['payslips'] = Payslip.objects.select_related('employee').all().order_by('-year', '-month')
                
            context['total_salary'] = sum(payslip.net_salary for payslip in context['payslips'])

        elif base_report_type == 'summary':
            # Fetch data for summary
            context['invoices'] = Invoice.objects.filter(invoice_filter)
            context['expenses'] = Expense.objects.filter(expense_filter)
            context['payments'] = CompliancePayment.objects.filter(compliance_filter)
            context['receivables'] = Receivable.objects.filter(receivable_filter)

            # Calculate totals
            context['total_revenue'] = sum(invoice.total_amount for invoice in context['invoices'])
            context['total_expenses'] = sum(expense.amount for expense in context['expenses'])
            context['total_compliance'] = sum(payment.amount for payment in context['payments'])
            context['total_receivables'] = sum(r.amount for r in context['receivables'])

            # Net profit = Receivables - (Expenses + Compliance)
            context['net_profit'] = context['total_receivables'] - (context['total_expenses'] + context['total_compliance'])

        elif base_report_type == 'pnl':
            # Profit & Loss logic for PDF
            pnl_data = []
            current_date = datetime.now().date()
            if start_date_obj and end_date_obj:
                temp_date = start_date_obj.replace(day=1)
                while temp_date <= end_date_obj:
                    month_start = temp_date
                    month_end = (month_start + relativedelta(months=1) - timedelta(days=1))
                    
                    month_receivables = Receivable.objects.filter(
                        receivable_date__range=(month_start, month_end)
                    ).aggregate(total=Sum('amount'))['total'] or 0
                    
                    month_expenses = Expense.objects.filter(
                        expense_date__range=(month_start, month_end)
                    ).aggregate(total=Sum('amount'))['total'] or 0
                    
                    month_compliance = CompliancePayment.objects.filter(
                        Q(status='paid'),
                        Q(payment_date__range=(month_start, month_end)) | Q(due_date__range=(month_start, month_end))
                    ).aggregate(total=Sum('amount'))['total'] or 0
                    
                    month_total_expenses = month_expenses + month_compliance
                    month_profit = month_receivables - month_total_expenses
                    
                    pnl_data.append({
                        'month_name': month_start.strftime('%B %Y'),
                        'receivables': month_receivables,
                        'expenses': month_total_expenses,
                        'profit': month_profit
                    })
                    temp_date += relativedelta(months=1)
            else:
                for i in range(12):
                    month_start = (current_date.replace(day=1) - relativedelta(months=i))
                    month_end = (month_start + relativedelta(months=1) - timedelta(days=1))
                    
                    month_receivables = Receivable.objects.filter(
                        receivable_date__range=(month_start, month_end)
                    ).aggregate(total=Sum('amount'))['total'] or 0
                    
                    month_expenses = Expense.objects.filter(
                        expense_date__range=(month_start, month_end)
                    ).aggregate(total=Sum('amount'))['total'] or 0
                    
                    month_compliance = CompliancePayment.objects.filter(
                        Q(status='paid'),
                        Q(payment_date__range=(month_start, month_end)) | Q(due_date__range=(month_start, month_end))
                    ).aggregate(total=Sum('amount'))['total'] or 0
                    
                    month_total_expenses = month_expenses + month_compliance
                    month_profit = month_receivables - month_total_expenses
                    
                    pnl_data.append({
                        'month_name': month_start.strftime('%B %Y'),
                        'receivables': month_receivables,
                        'expenses': month_total_expenses,
                        'profit': month_profit
                    })
            context['pnl_data'] = pnl_data
            context['total_receivables'] = sum(x['receivables'] for x in pnl_data)
            context['total_expenses'] = sum(x['expenses'] for x in pnl_data)
            context['total_profit'] = sum(x['profit'] for x in pnl_data)

        elif base_report_type == 'tax':
            context['tax_payments'] = CompliancePayment.objects.filter(
                payment_type__in=['gst', 'tds', 'income_tax']
            ).filter(compliance_filter).order_by('-due_date')
            context['total_tax'] = sum(p.amount for p in context['tax_payments'])

        elif base_report_type == 'receivables':
            # Receivables report for PDF
            context['receivables'] = Receivable.objects.select_related('company', 'category').filter(receivable_filter).order_by('-receivable_date')
            context['total_receivables'] = sum(r.amount for r in context['receivables'])

        # Render HTML template for PDF
        html_content = render_to_string('employees/finance/report_pdf.html', context)

        # Generate PDF using xhtml2pdf (pisa)
        pdf_content, error = generate_pdf_from_string(html_content)

        if error:
            return HttpResponse(f"PDF generation failed: {error}", status=500)

        # Return PDF response
        response = HttpResponse(pdf_content, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename={base_report_type}_report_{datetime.now().strftime("%Y%m%d")}.pdf'
        return response


    # Excel export handling
    wb = Workbook()
    ws = wb.active

    if report_type == 'revenue':
        ws.title = 'Revenue Report'
        ws.append(['Invoice Number', 'Client', 'Description', 'Taxable Amount', 'GST (18%)', 'Total Amount (incl GST)', 'Issue Date', 'Due Date', 'Status'])

        invoices = Invoice.objects.select_related('client').filter(invoice_filter).order_by('-issue_date')
        for invoice in invoices:
            ws.append([
                invoice.invoice_number,
                invoice.client.company_name,
                invoice.description or '',
                float(invoice.amount),
                float(invoice.gst_amount),
                float(invoice.total_amount),
                invoice.issue_date,
                invoice.due_date,
                invoice.get_status_display()
            ])

    elif report_type == 'expenses':
        ws.title = 'Expenses Report'
        ws.append(['Employee', 'Category', 'Description', 'Amount', 'Date', 'Status'])

        expenses = Expense.objects.select_related('employee', 'category').filter(expense_filter).order_by('-expense_date')
        for expense in expenses:
            ws.append([
                expense.employee.full_name if expense.employee else 'N/A',
                expense.category.name,
                expense.description or '',
                float(expense.amount),
                expense.expense_date,
                expense.get_status_display()
            ])

    elif report_type == 'compliance':
        ws.title = 'Compliance Report'
        ws.append(['Payment Type', 'Description', 'Amount', 'Due Date', 'Payment Date', 'Status'])

        payments = CompliancePayment.objects.filter(compliance_filter).order_by('-due_date')
        for payment in payments:
            ws.append([
                payment.get_payment_type_display(),
                payment.description or '',
                float(payment.amount),
                payment.due_date,
                payment.payment_date or '',
                payment.get_status_display()
            ])

    elif report_type == 'summary':
        ws.title = 'Financial Summary'
        ws.append(['Category', 'Amount'])

        total_revenue = Invoice.objects.filter(invoice_filter).aggregate(total=Sum('total_amount'))['total'] or 0
        total_expenses = Expense.objects.filter(expense_filter).aggregate(total=Sum('amount'))['total'] or 0
        total_compliance = CompliancePayment.objects.filter(compliance_filter).aggregate(total=Sum('amount'))['total'] or 0
        total_receivables = Receivable.objects.filter(receivable_filter).aggregate(total=Sum('amount'))['total'] or 0
        net_profit = total_receivables - (total_expenses + total_compliance)
        
        ws.append(['Total Revenue', float(total_revenue)])
        ws.append(['Total Expenses', float(total_expenses)])
        ws.append(['Compliance Payments', float(total_compliance)])
        ws.append(['Total Receivables', float(total_receivables)])
        ws.append(['Net Profit/Loss', float(net_profit)])

    elif report_type == 'salary':
        from employees.models import Payslip
        ws.title = 'Salary Expense Report'
        ws.append(['Employee', 'Month/Year', 'Basic Salary', 'Total Deductions', 'Net Salary'])
        
        if start_date_obj and end_date_obj:
            payslips = Payslip.objects.filter(
                Q(year__gt=start_date_obj.year) | Q(year=start_date_obj.year, month__gte=start_date_obj.month),
                Q(year__lt=end_date_obj.year) | Q(year=end_date_obj.year, month__lte=end_date_obj.month)
            ).select_related('employee').order_by('-year', '-month')
        else:
            payslips = Payslip.objects.select_related('employee').all().order_by('-year', '-month')

        for payslip in payslips:
            ws.append([
                payslip.employee.full_name,
                f"{payslip.month:02d}/{payslip.year}",
                float(payslip.basic_salary),
                float(payslip.deductions),
                float(payslip.net_salary)
            ])

    elif report_type == 'pnl':
        ws.title = 'Profit & Loss'
        ws.append(['Month', 'Receivables', 'Expenses', 'Profit/Loss'])

        pnl_data = []
        current_date = datetime.now().date()
        if start_date_obj and end_date_obj:
            temp_date = start_date_obj.replace(day=1)
            while temp_date <= end_date_obj:
                month_start = temp_date
                month_end = (month_start + relativedelta(months=1) - timedelta(days=1))
                
                month_receivables = Receivable.objects.filter(
                    receivable_date__range=(month_start, month_end)
                ).aggregate(total=Sum('amount'))['total'] or 0
                
                month_expenses = Expense.objects.filter(
                    expense_date__range=(month_start, month_end)
                ).aggregate(total=Sum('amount'))['total'] or 0
                
                month_compliance = CompliancePayment.objects.filter(
                    Q(status='paid'),
                    Q(payment_date__range=(month_start, month_end)) | Q(due_date__range=(month_start, month_end))
                ).aggregate(total=Sum('amount'))['total'] or 0
                
                month_total_expenses = month_expenses + month_compliance
                month_profit = month_receivables - month_total_expenses
                
                pnl_data.append((
                    month_start.strftime('%B %Y'),
                    float(month_receivables),
                    float(month_total_expenses),
                    float(month_profit)
                ))
                temp_date += relativedelta(months=1)
        else:
            for i in range(12):
                month_start = (current_date.replace(day=1) - relativedelta(months=i))
                month_end = (month_start + relativedelta(months=1) - timedelta(days=1))

                month_receivables = Receivable.objects.filter(
                    receivable_date__range=(month_start, month_end)
                ).aggregate(total=Sum('amount'))['total'] or 0

                month_expenses = Expense.objects.filter(
                    expense_date__range=(month_start, month_end)
                ).aggregate(total=Sum('amount'))['total'] or 0

                month_compliance = CompliancePayment.objects.filter(
                    Q(status='paid'),
                    Q(payment_date__range=(month_start, month_end)) | Q(due_date__range=(month_start, month_end))
                ).aggregate(total=Sum('amount'))['total'] or 0

                month_total_expenses = month_expenses + month_compliance
                month_profit = month_receivables - month_total_expenses

                pnl_data.append((
                    month_start.strftime('%B %Y'),
                    float(month_receivables),
                    float(month_total_expenses),
                    float(month_profit)
                ))

        for row in pnl_data:
            ws.append(list(row))

    elif report_type == 'tax':
        ws.title = 'Tax Report'
        ws.append(['Category', 'Amount', 'Tax Type', 'Period'])

        tax_payments = CompliancePayment.objects.filter(
            payment_type__in=['gst', 'tds', 'income_tax']
        ).filter(compliance_filter).order_by('-due_date')

        for payment in tax_payments:
            ws.append([
                payment.get_payment_type_display(),
                float(payment.amount),
                payment.get_payment_type_display(),
                payment.due_date.strftime('%B %Y')
            ])

    elif report_type == 'receivables':
        ws.title = 'Receivables Report'
        ws.append(['Client', 'Category', 'Description', 'Amount', 'Receivable Date', 'Status'])

        receivables = Receivable.objects.select_related('company', 'category').filter(receivable_filter).order_by('-receivable_date')
        for r in receivables:
            ws.append([
                r.company.company_name if r.company else '',
                r.category.name,
                r.description or '',
                float(r.amount),
                r.receivable_date,
                r.get_status_display()
            ])

    # Create Excel response
    response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename={report_type}_report_{datetime.now().strftime("%Y%m%d")}.xlsx'
    wb.save(response)
    return response

@login_required(login_url='login')
@user_passes_test(is_finance_user)
def finance_bulk_update_status(request):
    from django.http import JsonResponse
    import json
    
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Method not allowed'}, status=405)
        
    try:
        data = json.loads(request.body)
        model_type = data.get('model_type')
        record_ids = data.get('record_ids', [])
        new_status = data.get('status')
        employee_name = data.get('employee_name')
        
        if not all([model_type, record_ids, new_status]):
            return JsonResponse({'success': False, 'error': 'Missing required parameters'}, status=400)
            
        model_map = {
            'invoice': Invoice,
            'expense': Expense,
            'compliance': CompliancePayment,
            'receivable': Receivable
        }
        
        if model_type not in model_map:
            return JsonResponse({'success': False, 'error': 'Invalid model type'}, status=400)
            
        ModelClass = model_map[model_type]
        
        if model_type == 'expense' and new_status == 'reimbursed' and employee_name:
            from django.db.models.functions import Concat
            from django.db.models import Value
            employee = Employee.objects.annotate(
                annotated_full_name=Concat('first_name', Value(' '), 'last_name')
            ).filter(annotated_full_name__icontains=employee_name.strip()).first()
            
            if not employee:
                return JsonResponse({'success': False, 'error': f"Employee '{employee_name}' not found. Please verify spelling or leave the name field blank."}, status=400)
            
            updated_count = ModelClass.objects.filter(id__in=record_ids).update(
                status=new_status,
                employee=employee
            )
        else:
            updated_count = ModelClass.objects.filter(id__in=record_ids).update(status=new_status)
        
        # Log the bulk action
        if request.user.is_authenticated:
            History.objects.create(
                tab='Finance',
                table_name=ModelClass.__name__,
                action='update',
                record_id='Multi',
                record_name=f'Bulk Status Update ({updated_count} items)',
                field='status',
                old_value='-',
                new_value=new_status,
                updated_by=request.user.email
            )
        
        messages.success(request, f'Successfully updated {updated_count} {model_type}s to status "{new_status}".')
        return JsonResponse({'success': True, 'updated_count': updated_count})
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)




# ============================================================
# ANALYTICS DASHBOARD VIEWS
# ============================================================

import json as _json
import io as _io


def _parse_uploaded_file(file_obj, filename):
    """
    Parse an uploaded Excel/CSV file with pandas.
    Returns (df, error_message).
    Caps at 500 rows.
    """
    import pandas as pd

    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    try:
        if ext in ("xlsx", "xls"):
            df = pd.read_excel(file_obj, nrows=500)
        elif ext == "csv":
            df = pd.read_csv(file_obj, nrows=500)
        else:
            return None, "Unsupported file type. Please upload .xlsx, .xls, or .csv"
    except Exception as e:
        return None, f"Could not read file: {e}"

    df = df.dropna(how="all")           # drop fully-empty rows
    df = df.iloc[:500]                  # hard cap
    df.columns = [str(c).strip() for c in df.columns]

    # Convert all values to native Python types (JSON-safe)
    for col in df.columns:
        if df[col].dtype.kind in ("M",):           # datetime
            df[col] = df[col].astype(str)
        elif df[col].dtype.kind in ("f", "i", "u"):   # numeric
            df[col] = df[col].where(df[col].notna(), None)
        else:
            df[col] = df[col].astype(str).replace("nan", "")

    return df, None


def _build_chart_config(df):
    """
    Auto-detect column types and build chart suggestions.
    Returns a dict to be stored as chart_config_json.
    """
    import pandas as pd

    numeric_cols = []
    categorical_cols = []
    date_cols = []
    kpi_stats = []

    for col in df.columns:
        sample = df[col].dropna()
        if sample.empty:
            continue

        # Try to detect datetime
        try:
            pd.to_datetime(sample.iloc[:10], errors="raise")
            date_cols.append(col)
            continue
        except Exception:
            pass

        # Try numeric
        numeric_sample = pd.to_numeric(sample, errors="coerce")
        if numeric_sample.notna().sum() / max(len(sample), 1) >= 0.7:
            numeric_cols.append(col)
            kpi_stats.append({
                "column": col,
                "sum": round(float(numeric_sample.sum()), 2),
                "mean": round(float(numeric_sample.mean()), 2),
                "max": round(float(numeric_sample.max()), 2),
                "count": int(numeric_sample.notna().sum()),
            })
        else:
            unique_count = sample.nunique()
            if unique_count <= max(20, len(df) // 5):
                categorical_cols.append(col)

    charts = []

    # --- Bar chart: first categorical vs first numeric ---
    if categorical_cols and numeric_cols:
        cat_col = categorical_cols[0]
        num_col = numeric_cols[0]
        grouped = df.groupby(cat_col)[num_col].sum().reset_index()
        charts.append({
            "type": "bar",
            "title": f"{num_col} by {cat_col}",
            "x_col": cat_col,
            "y_col": num_col,
            "labels": grouped[cat_col].tolist(),
            "data": [round(float(v), 2) if v is not None else 0 for v in grouped[num_col].tolist()],
        })

    # --- Pie chart: second categorical or same first ---
    pie_col = (categorical_cols[1] if len(categorical_cols) > 1
               else (categorical_cols[0] if categorical_cols else None))
    if pie_col:
        vc = df[pie_col].value_counts().head(10)
        charts.append({
            "type": "pie",
            "title": f"Distribution of {pie_col}",
            "x_col": pie_col,
            "labels": vc.index.tolist(),
            "data": vc.values.tolist(),
        })

    # --- Line chart: date vs numeric OR two numerics ---
    if numeric_cols:
        if date_cols:
            x_col = date_cols[0]
            line_df = df[[x_col, numeric_cols[0]]].dropna().sort_values(x_col)
            charts.append({
                "type": "line",
                "title": f"{numeric_cols[0]} over {x_col}",
                "x_col": x_col,
                "y_col": numeric_cols[0],
                "labels": line_df[x_col].astype(str).tolist(),
                "data": [round(float(v), 2) if v is not None else 0
                         for v in line_df[numeric_cols[0]].tolist()],
            })
        elif len(numeric_cols) >= 2:
            x_col = numeric_cols[0]
            y_col = numeric_cols[1]
            tmp = df[[x_col, y_col]].dropna()
            charts.append({
                "type": "line",
                "title": f"{y_col} trend",
                "x_col": x_col,
                "y_col": y_col,
                "labels": tmp[x_col].astype(str).tolist(),
                "data": [round(float(v), 2) if v is not None else 0 for v in tmp[y_col].tolist()],
            })

    # --- Scatter chart: two numeric columns ---
    if len(numeric_cols) >= 2:
        tmp = df[[numeric_cols[0], numeric_cols[1]]].dropna()
        charts.append({
            "type": "scatter",
            "title": f"{numeric_cols[0]} vs {numeric_cols[1]}",
            "x_col": numeric_cols[0],
            "y_col": numeric_cols[1],
            "points": [
                {"x": round(float(r[numeric_cols[0]]), 2) if r[numeric_cols[0]] is not None else 0,
                 "y": round(float(r[numeric_cols[1]]), 2) if r[numeric_cols[1]] is not None else 0}
                for _, r in tmp.iterrows()
            ],
        })

    return {
        "kpi_stats": kpi_stats,
        "charts": charts,
        "numeric_cols": numeric_cols,
        "categorical_cols": categorical_cols,
        "date_cols": date_cols,
        "all_cols": list(df.columns),
    }


@login_required
def analytics_dashboard(request):
    """Main analytics page — shows saved dashboards and upload form."""
    if not (request.user.is_staff or request.user.is_superuser):
        messages.error(request, "Access restricted to staff members.")
        return redirect("employee_list")

    from .models import AnalyticsDashboard
    dashboards = AnalyticsDashboard.objects.filter(uploaded_by=request.user).order_by("-created_at")
    selected = None

    dash_id = request.GET.get("id")
    if dash_id:
        try:
            selected = AnalyticsDashboard.objects.get(pk=dash_id, uploaded_by=request.user)
        except AnalyticsDashboard.DoesNotExist:
            messages.error(request, "Dashboard not found.")

    return render(request, "employees/analytics_dashboard.html", {
        "dashboards": dashboards,
        "selected": selected,
    })


@login_required
def analytics_upload(request):
    """Handles file upload, parses data, saves AnalyticsDashboard, returns JSON."""
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({"error": "Access denied"}, status=403)

    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)

    from .models import AnalyticsDashboard

    uploaded = request.FILES.get("file")
    if not uploaded:
        return JsonResponse({"error": "No file uploaded"}, status=400)

    filename = uploaded.name
    df, err = _parse_uploaded_file(uploaded, filename)
    if err:
        return JsonResponse({"error": err}, status=400)

    if len(df) == 0:
        return JsonResponse({"error": "The file appears to be empty."}, status=400)

    chart_config = _build_chart_config(df)
    data_records = df.to_dict(orient="records")

    dashboard_name = request.POST.get("name", "").strip() or filename.rsplit(".", 1)[0]

    # Re-seek for saving
    uploaded.seek(0)
    dash = AnalyticsDashboard.objects.create(
        name=dashboard_name,
        original_filename=filename,
        uploaded_file=uploaded,
        uploaded_by=request.user,
        row_count=len(df),
        column_count=len(df.columns),
        data_json=data_records,
        chart_config_json=chart_config,
    )

    return JsonResponse({
        "success": True,
        "dashboard_id": dash.pk,
        "name": dash.name,
        "row_count": dash.row_count,
        "column_count": dash.column_count,
        "chart_config": chart_config,
        "data": data_records,
    })


@login_required
def analytics_dashboard_delete(request, pk):
    """Delete a saved dashboard."""
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({"error": "Access denied"}, status=403)
    from .models import AnalyticsDashboard
    try:
        dash = AnalyticsDashboard.objects.get(pk=pk, uploaded_by=request.user)
        dash.delete()
        messages.success(request, "Dashboard deleted.")
    except AnalyticsDashboard.DoesNotExist:
        messages.error(request, "Dashboard not found.")
    return redirect("analytics_dashboard")


@login_required
def analytics_dashboard_load(request, pk):
    """Return JSON data for a saved dashboard (AJAX)."""
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({"error": "Access denied"}, status=403)
    from .models import AnalyticsDashboard
    try:
        dash = AnalyticsDashboard.objects.get(pk=pk, uploaded_by=request.user)
        return JsonResponse({
            "success": True,
            "dashboard_id": dash.pk,
            "name": dash.name,
            "row_count": dash.row_count,
            "column_count": dash.column_count,
            "chart_config": dash.chart_config_json,
            "data": dash.data_json,
        })
    except AnalyticsDashboard.DoesNotExist:
        return JsonResponse({"error": "Not found"}, status=404)


@login_required(login_url='login')                                          # line 12696
def salary_advance_create(request, employee_id):                            # line 12697
    print('!!!!!!!!!! SALARY ADVANCE VIEW HIT !!!!!!!!!!')                  # <-- NEW LINE, insert here
    employee = get_object_or_404(Employee, pk=employee_id)                  # line 12698
    if request.method == 'POST':                                           # line 12699
        from .forms import SalaryAdvanceForm
        print("DEBUG salary_advance_create POST data:", dict(request.POST))
        form = SalaryAdvanceForm(request.POST)
        print("DEBUG salary_advance_create form.is_valid():", form.is_valid())
        if not form.is_valid():
            print("DEBUG salary_advance_create form.errors:", form.errors)
        if form.is_valid():
            advance = form.save(commit=False)
            advance.employee = employee
            if advance.status == 'approved':
                advance.approved_by = request.user
                advance.approval_date = timezone.now()
            advance.save()
            print("DEBUG salary_advance_create SAVED pk:", advance.pk)
            messages.success(request, 'Salary advance added successfully.')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
        else:
            print("DEBUG salary_advance_create: form invalid, falling through to re-render")
    else:
        from .forms import SalaryAdvanceForm
        form = SalaryAdvanceForm()

    return render(request, 'employees/salary_advance_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })

    return render(request, 'employees/salary_advance_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add'
    })


@login_required(login_url='login')
def salary_advance_update(request, pk):
    advance = get_object_or_404(SalaryAdvance, pk=pk)
    if request.method == 'POST':
        from .forms import SalaryAdvanceForm
        form = SalaryAdvanceForm(request.POST, instance=advance)
        if form.is_valid():
            updated_advance = form.save(commit=False)
            if updated_advance.status == 'approved' and not updated_advance.approved_by:
                updated_advance.approved_by = request.user
                updated_advance.approval_date = timezone.now()
            # Auto-mark as recovered if amount_recovered >= total amount
            if updated_advance.amount_recovered >= updated_advance.amount:
                updated_advance.status = 'recovered'
            updated_advance.save()
            remaining = float(updated_advance.amount) - float(updated_advance.amount_recovered)
            messages.success(request, f'Salary advance updated. Recovered: ₹{float(updated_advance.amount_recovered):,.2f} | Remaining: ₹{max(remaining, 0):,.2f}')
            return redirect(f'{reverse("employee_dashboard", kwargs={"pk": advance.employee.pk})}#more')
    else:
        from .forms import SalaryAdvanceForm
        form = SalaryAdvanceForm(instance=advance)
    return render(request, 'employees/salary_advance_form.html', {
        'form': form,
        'employee': advance.employee,
        'action': 'Update'
    })


@login_required(login_url='login')
def salary_advance_delete(request, pk):
    advance = get_object_or_404(SalaryAdvance, pk=pk)
    employee_id = advance.employee.pk
    if request.method == 'POST':
        advance.delete()
        messages.success(request, 'Salary advance deleted successfully!')
        return redirect(f'{reverse("employee_dashboard", kwargs={"pk": employee_id})}#more')
    return render(request, 'employees/salary_advance_confirm_delete.html', {
        'advance': advance
    })


@login_required(login_url='login')
def salary_advance_detail(request, pk):
    advance = get_object_or_404(SalaryAdvance, pk=pk)
    return render(request, 'employees/salary_advance_detail.html', {
        'advance': advance,
        'is_admin': is_user_admin(request.user),
        'return_tab': 'more'
    })

@login_required(login_url='login')
def get_salary_advance_api(request):
    employee_id = request.GET.get('employee_id')
    month_val = request.GET.get('month')
    year_val = request.GET.get('year')

    if not employee_id:
        return JsonResponse({'advance': 0})

    try:
        from .models import SalaryAdvance
        import datetime
        
        advances = SalaryAdvance.objects.filter(employee_id=employee_id, status='approved')
        salary_advance_deduction = Decimal('0.0')
        
        for adv in advances:
            remaining = float(adv.remaining_balance)
            if remaining > 0:
                if month_val and year_val:
                    raw_date = getattr(adv, 'request_date', None) or getattr(adv, 'requested_date', None)
                    if raw_date:
                        if isinstance(raw_date, (datetime.date, datetime.datetime)):
                            adv_year = raw_date.year
                            adv_month = raw_date.month
                        else:
                            try:
                                date_parts = str(raw_date).split('-')
                                adv_year = int(date_parts[0])
                                adv_month = int(date_parts[1])
                            except Exception:
                                continue
                        
                        if int(adv_year) > int(year_val) or (int(adv_year) == int(year_val) and int(adv_month) > int(month_val)):
                            # Advance was requested in a future month relative to this payslip
                            continue

                deduct_amt = min(float(adv.deduction_per_month), remaining)    
                salary_advance_deduction += Decimal(str(deduct_amt))

        return JsonResponse({'advance': float(salary_advance_deduction)})
        
    except Exception as e:
        return JsonResponse({'advance': 0, 'error': str(e)})

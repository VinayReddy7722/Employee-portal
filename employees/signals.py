
from django.db.models.signals import post_save, post_delete, pre_save
from django.dispatch import receiver
from django.db import models
from django.forms.models import model_to_dict
from .models import (
    Employee, Company, Project, Payslip, Timesheet, 
    EmployeeEducation, EmployeeExperience, EmployeeImmigration, 
    EmployeeSkills, EmployeeFamily, EmployeeEmergency, 
    ProjectDocument, EmployeeDocument, Document, CompanyDocument, 
    Note, Performance, W4, History, TimesheetDocument,
    EmployeePay, EmploymentDetails, ProjectContact, 
    CompanyContact, EmployeeBankDetails, InsurancePremium, EmployeeProject,
    LeaveApplication, LeaveBalance
)
from .middleware import get_current_user

# List of models to track
TRACKED_MODELS = [
    Employee, Company, Project, Payslip,
    EmployeeEducation, EmployeeExperience, EmployeeImmigration, 
    EmployeeSkills, EmployeeFamily, EmployeeEmergency, 
    ProjectDocument, EmployeeDocument, Document, CompanyDocument, 
    Note, Performance, W4,
    EmployeePay, EmploymentDetails, ProjectContact, 
    CompanyContact, EmployeeBankDetails, InsurancePremium, EmployeeProject,
    LeaveApplication, LeaveBalance
]

def get_record_name(instance):
    """Helper to get a readable name for the record."""
    from .models import (
        EmployeeFamily, EmployeeEmergency, EmployeeEducation, EmployeeExperience,
        EmployeeSkills, EmployeeImmigration, EmployeePay, EmployeeBankDetails,
        EmploymentDetails, Payslip, Timesheet, W4, Note, InsurancePremium,
        EmployeeDocument, Document, ProjectDocument, CompanyDocument, EmployeeProject,
        LeaveApplication, LeaveBalance
    )
    
    if isinstance(instance, LeaveApplication):
        emp = instance.employee
        return f"{emp.employee_id} - {emp.full_name} - {instance.start_date} to {instance.end_date} ({instance.leave_type})"
        
    if isinstance(instance, LeaveBalance):
        emp = instance.employee
        return f"{emp.employee_id} - {emp.full_name} - {instance.year} Leave Balance"
    
    # For EmployeeFamily, include employee info
    if isinstance(instance, EmployeeFamily):
        emp = instance.employee
        return f"{emp.employee_id} - {emp.full_name} - {instance.member_name} ({instance.relationship})"
    
    # For EmployeeEmergency, include employee info
    if isinstance(instance, EmployeeEmergency):
        emp = instance.employee
        return f"{emp.employee_id} - {emp.full_name} - {instance.contact_name} ({instance.relationship})"
    
    # For EmployeeEducation, include employee info
    if isinstance(instance, EmployeeEducation):
        emp = instance.employee
        degree_info = f"{instance.degree}" if hasattr(instance, 'degree') and instance.degree else "Education"
        return f"{emp.employee_id} - {emp.full_name} - {degree_info}"
    
    # For EmployeeExperience, include employee info
    if isinstance(instance, EmployeeExperience):
        emp = instance.employee
        return f"{emp.employee_id} - {emp.full_name} - {instance.company_name}"
    
    # For EmployeeSkills, include employee info
    if isinstance(instance, EmployeeSkills):
        emp = instance.employee
        skill_name = instance.skill_name if hasattr(instance, 'skill_name') and instance.skill_name else "Skill"
        return f"{emp.employee_id} - {emp.full_name} - {skill_name}"
    
    # For EmployeeImmigration, include employee info
    if isinstance(instance, EmployeeImmigration):
        emp = instance.employee
        visa_type = instance.visa_type if hasattr(instance, 'visa_type') and instance.visa_type else "Immigration"
        return f"{emp.employee_id} - {emp.full_name} - {visa_type}"
    
    # For EmployeePay, include employee info
    if isinstance(instance, EmployeePay):
        emp = instance.employee
        return f"{emp.employee_id} - {emp.full_name} - Pay Information"
    
    # For EmployeeBankDetails, include employee info
    if isinstance(instance, EmployeeBankDetails):
        emp = instance.employee
        bank_name = instance.bank_name if hasattr(instance, 'bank_name') and instance.bank_name else "Bank Details"
        return f"{emp.employee_id} - {emp.full_name} - {bank_name}"
    
    # For EmploymentDetails, include employee info
    if isinstance(instance, EmploymentDetails):
        emp = instance.employee
        company = instance.previous_company if hasattr(instance, 'previous_company') and instance.previous_company else "Employment"
        return f"{emp.employee_id} - {emp.full_name} - {company}"
    
    # For Payslip, include employee info
    if isinstance(instance, Payslip):
        emp = instance.employee
        month_name = ""
        if hasattr(instance, 'month') and instance.month:
            import calendar
            month_name = calendar.month_name[int(instance.month)]
        year = instance.year if hasattr(instance, 'year') and instance.year else ""
        return f"{emp.employee_id} - {emp.first_name} {emp.last_name} - {month_name} {year} Payslip"
    
    # For Timesheet, include employee info
    if isinstance(instance, Timesheet):
        emp = instance.employee
        date_str = instance.date.strftime('%Y-%m-%d') if hasattr(instance, 'date') and instance.date else "Timesheet"
        return f"{emp.employee_id} - {emp.full_name} - {date_str}"
    
    # For W4, include employee info
    if isinstance(instance, W4):
        emp = instance.employee
        return f"{emp.employee_id} - {emp.full_name} - W-4 Form"
    
    # For Note, include employee info
    if isinstance(instance, Note):
        emp = instance.employee
        subject = instance.subject[:30] if hasattr(instance, 'subject') and instance.subject else "Note"
        return f"{emp.employee_id} - {emp.full_name} - {subject}"
    
    # For InsurancePremium, include employee info
    if isinstance(instance, InsurancePremium):
        emp = instance.employee
        return f"{emp.employee_id} - {emp.full_name} - Insurance Premium"
    
    # For EmployeeProject, include employee and project info
    if isinstance(instance, EmployeeProject):
        emp = instance.employee
        project_name = instance.project.project_name if hasattr(instance, 'project') and instance.project else "Project"
        role = instance.role if hasattr(instance, 'role') and instance.role else ""
        return f"{emp.employee_id} - {emp.full_name} - {project_name} ({role})"
    
    # For EmployeeDocument, include employee info
    if isinstance(instance, (EmployeeDocument, Document)):
        emp = instance.employee
        doc_type = instance.document_type if hasattr(instance, 'document_type') and instance.document_type else "Document"
        return f"{emp.employee_id} - {emp.full_name} - {doc_type}"
    
    # For ProjectDocument, include project info
    if isinstance(instance, ProjectDocument):
        project = instance.project
        doc_type = instance.document_type if hasattr(instance, 'document_type') and instance.document_type else "Document"
        project_name = project.project_name if hasattr(project, 'project_name') else "Project"
        return f"{project_name} - {doc_type}"
    
    # For CompanyDocument, include company info
    if isinstance(instance, CompanyDocument):
        company = instance.company
        doc_type = instance.document_type if hasattr(instance, 'document_type') and instance.document_type else "Document"
        company_name = company.company_name if hasattr(company, 'company_name') else "Company"
        return f"{company_name} - {doc_type}"
    
    # For other models with employee relationship
    if hasattr(instance, 'employee') and instance.employee:
        emp = instance.employee
        return f"{emp.employee_id} - {emp.full_name} - {str(instance)}"[:255]
    
    return str(instance)[:255]

def get_current_user_email():
    user = get_current_user()
    if user and user.is_authenticated:
        # Return email if available, otherwise username
        return user.email if user.email else user.username
    return 'System/Unknown'

@receiver(pre_save)
def track_old_state(sender, instance, **kwargs):
    """Store the old state of the object before saving."""
    if sender in TRACKED_MODELS:
        if instance.pk:
            try:
                # Fetch the existing object from the database
                old_instance = sender.objects.get(pk=instance.pk)
                # Store a dictionary of field values
                instance._old_state = model_to_dict(old_instance)
            except sender.DoesNotExist:
                instance._old_state = {}
        else:
            instance._old_state = {}

@receiver(post_save)
def log_save_history(sender, instance, created, **kwargs):
    """Log create and update actions."""
    # Debug print
    # print(f"DEBUG: Signal fired for {sender.__name__}, created={created}") 
    
    if sender in TRACKED_MODELS:
        # Avoid recursion if we were tracking History itself, but we aren't.
        
        user_email = get_current_user_email()
        tab_name = sender._meta.verbose_name.title()
        table_name = sender.__name__
        record_id = str(instance.pk)
        record_name = get_record_name(instance)

        if created:
            History.objects.create(
                tab=tab_name,
                table_name=table_name,
                action='create',
                record_id=record_id,
                record_name=record_name,
                field='All',
                old_value=None,
                new_value='Record Created',
                updated_by=user_email
            )
        else:
            # Check for changes
            if hasattr(instance, '_old_state'):
                new_state = model_to_dict(instance)
                
                for field, new_val in new_state.items():
                    old_val = instance._old_state.get(field)
                    
                    # Convert to string for comparison and storage
                    str_old = str(old_val) if old_val is not None else ''
                    str_new = str(new_val) if new_val is not None else ''
                    
                    if str_old != str_new:
                        # Filter out fields usually not interesting for history or binary data
                        if field in ['update_date_time', 'password', 'last_login', 'pdf_file', 'file', 'document', 'file_path']:
                            continue
                            
                        History.objects.create(
                            tab=tab_name,
                            table_name=table_name,
                            action='update',
                            record_id=record_id,
                            record_name=record_name,
                            field=field,
                            old_value=str_old,
                            new_value=str_new,
                            updated_by=user_email
                        )

@receiver(post_delete)
def log_delete_history(sender, instance, **kwargs):
    """Log delete actions."""
    if sender in TRACKED_MODELS:
        user_email = get_current_user_email()
        tab_name = sender._meta.verbose_name.title()
        
        History.objects.create(
            tab=tab_name,
            table_name=sender.__name__,
            action='delete',
            record_id=str(instance.pk),
            record_name=get_record_name(instance),
            field='All',
            old_value=get_record_name(instance),
            new_value='Record Deleted',
            updated_by=user_email
        )

@receiver(post_save, sender=LeaveApplication)
@receiver(post_delete, sender=LeaveApplication)
def update_leave_balance(sender, instance, **kwargs):
    """Recalculate LeaveBalance when a LeaveApplication is created, modified or deleted."""
    employee = instance.employee
    if not employee:
        return
        
    if instance.start_date:
        year = instance.start_date.year
    else:
        from django.utils import timezone
        year = timezone.now().year
        
    from datetime import date
    current_date = date.today()
    from .leave_utils import calculate_accrued_leaves
    if year < current_date.year:
        accrued = 12.0
    elif year > current_date.year:
        accrued = 0.0
    else:
        accrued = calculate_accrued_leaves(employee, current_date)
    
    # Get or create the leave balance for this employee and year
    from .models import LeaveBalance
    balance, created = LeaveBalance.objects.get_or_create(
        employee=employee,
        year=year,
        defaults={'total_leaves': accrued, 'leaves_taken': 0.0}
    )
    
    # Sum only paid_days for non-cancelled, non-pending leaves for this year
    non_cancelled_leaves = LeaveApplication.objects.filter(
        employee=employee,
        start_date__year=year
    ).exclude(status__in=['cancelled', 'pending'])
    
    if year == current_date.year:
        # Sum paid_days for leaves on or before the current month
        leaves_taken = sum(
            (app.paid_days or 0.0)
            for app in non_cancelled_leaves
            if app.start_date.month <= current_date.month
        )
    else:
        leaves_taken = sum((app.paid_days or 0.0) for app in non_cancelled_leaves)
    
    if balance.leaves_taken != leaves_taken or balance.total_leaves != accrued:
        balance.leaves_taken = leaves_taken
        balance.total_leaves = accrued
        balance.save()
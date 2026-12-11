from .models import LeaveApplication, Employee, Project, Company
from django.db.models import Count, Q

def leave_notifications(request):
    if not request.user.is_authenticated:
        return {
            'pending_leaves_count': 0,
            'has_finance_access': False
        }

    user = request.user
    is_admin = user.is_staff or user.is_superuser or \
               user.has_perm('employees.change_leaveapplication')

    has_finance = is_admin or \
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

    has_payroll = is_admin or \
                  user.groups.filter(name__icontains='Payroll').exists() or \
                  user.has_perm('employees.view_payslip')
    is_lead = user.led_teams.exists()

    has_company = is_admin or user.has_perm('employees.view_company')
    has_project = is_admin or user.has_perm('employees.view_project')
    has_employee = is_admin or user.has_perm('employees.view_employee')
    has_leave = is_admin or user.has_perm('employees.view_leaveapplication')

    if is_admin:
        pending_leaves_count = LeaveApplication.objects.filter(
            status__in=['pending', 'cancel_requested']
        ).count()
        
        total_employees = Employee.objects.count()
        total_projects = Project.objects.count()
        total_companies = Company.objects.count()
        
        project_stats = list(Project.objects.values('status').annotate(count=Count('status')))
        employee_stats = list(Employee.objects.values('status').annotate(count=Count('status')))

        return {
            'pending_leaves_count': pending_leaves_count,
            'total_employees': total_employees,
            'total_projects': total_projects,
            'total_companies': total_companies,
            'project_stats_json': project_stats,
            'employee_stats_json': employee_stats,
            'is_team_lead': is_lead,
            'is_admin': is_admin,
            'has_finance_access': has_finance,
            'has_payroll_access': has_payroll,
            'has_company_access': has_company,
            'has_project_access': has_project,
            'has_employee_access': has_employee,
            'has_leave_access': has_leave
        }
    
    return {
        'pending_leaves_count': 0,
        'is_team_lead': is_lead,
        'is_admin': False,
        'has_finance_access': has_finance,
        'has_payroll_access': has_payroll,
        'has_company_access': has_company,
        'has_project_access': has_project,
        'has_employee_access': has_employee,
        'has_leave_access': has_leave
    }

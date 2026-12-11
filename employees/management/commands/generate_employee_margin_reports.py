from datetime import date

from django.core.management.base import BaseCommand

from employees.models import (
    Employee, EmployeeMonthlyMarginReport, EmployeeProject, Payslip, Timesheet,
)
from employees.salary_utils import get_payroll_cycle_bounds
from employees.views import generate_employee_monthly_margin_report


class Command(BaseCommand):
    help = 'Generate employee monthly margin reports for closed months.'

    def add_arguments(self, parser):
        parser.add_argument('--employee-id', type=int, help='Generate only for a single employee id')
        parser.add_argument('--force', action='store_true', help='Regenerate reports even if they already exist')

    def _is_bindz_employee(self, employee):
        """Check if the employee's active project belongs to BINDZ Consulting."""
        emp_project = EmployeeProject.objects.filter(
            employee=employee, status='active'
        ).select_related('project__company').first()
        if emp_project and emp_project.project and emp_project.project.company:
            return emp_project.project.company.company_name == 'BINDZ Consulting Private Limited'
        return False

    def handle(self, *args, **options):
        today = date.today()
        _current_cycle_start, current_cycle_end = get_payroll_cycle_bounds(today.year, today.month)

        employees = Employee.objects.all().order_by('pk')
        if options.get('employee_id'):
            employees = employees.filter(pk=options['employee_id'])

        generated_count = 0
        skipped_count = 0

        for employee in employees:
            is_bindz = self._is_bindz_employee(employee)
            cycle_end_pairs = set()

            if is_bindz:
                # BINDZ employees don't use timesheets; use Payslip periods instead
                for payslip in Payslip.objects.filter(employee=employee):
                    _cycle_start, cycle_end = get_payroll_cycle_bounds(payslip.year, payslip.month)
                    if cycle_end < current_cycle_end:
                        cycle_end_pairs.add((cycle_end.year, cycle_end.month))
            else:
                # Standard employees: use Timesheet periods
                for ts in Timesheet.objects.filter(employee=employee):
                    _cycle_start, cycle_end = get_payroll_cycle_bounds(ts.date.year, ts.date.month)
                    if cycle_end < current_cycle_end:
                        cycle_end_pairs.add((cycle_end.year, cycle_end.month))

            month_pairs = sorted(cycle_end_pairs)

            for year, month in month_pairs:
                if not options['force'] and EmployeeMonthlyMarginReport.objects.filter(employee=employee, year=year, month=month).exists():
                    skipped_count += 1
                    continue

                report = generate_employee_monthly_margin_report(employee, year, month, source='auto')
                if report:
                    generated_count += 1
                    self.stdout.write(self.style.SUCCESS(
                        f'Generated margin report for employee {employee.pk} - {month:02d}/{year}'
                    ))
                else:
                    skipped_count += 1

        self.stdout.write(self.style.SUCCESS(
            f'Employee margin report generation complete. Generated={generated_count}, Skipped={skipped_count}'
        ))
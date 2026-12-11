from django.core.management.base import BaseCommand
from employees.models import Payslip, Employee
from decimal import Decimal


class Command(BaseCommand):
    help = 'Update PF and PT to 0 for all CONS- employees'

    def handle(self, *args, **options):
        # Find all employees with CONS- prefix
        cons_employees = list(Employee.objects.filter(employee_id__startswith='CONS-'))
        self.stdout.write(f"Found {len(cons_employees)} employees with CONS- prefix:")
        for emp in cons_employees:
            self.stdout.write(f"  - {emp.employee_id}")

        if not cons_employees:
            self.stdout.write(self.style.WARNING("\nNo CONS- employees found."))
            return

        self.stdout.write(f"\nUpdating payslips...")
        updated_count = 0
        for employee in cons_employees:
            payslips = Payslip.objects.filter(employee=employee)
            self.stdout.write(f"\n{employee.employee_id} has {payslips.count()} payslips")
            
            for payslip in payslips:
                if payslip.pf != Decimal('0') or payslip.pt != Decimal('0'):
                    old_pf = payslip.pf
                    old_pt = payslip.pt
                    old_net = payslip.net_salary
                    
                    # Set PF and PT to 0
                    payslip.pf = Decimal('0')
                    payslip.pt = Decimal('0')
                    
                    # Recalculate net salary using the model's method
                    payslip.net_salary = payslip.calculate_net_salary()
                    payslip.save()
                    
                    self.stdout.write(self.style.SUCCESS(
                        f"  ✓ {payslip.month}/{payslip.year}: PF {old_pf}→0, PT {old_pt}→0, Net {old_net}→{payslip.net_salary}"
                    ))
                    updated_count += 1
        
        self.stdout.write(self.style.SUCCESS(f"\n✓ Total payslips updated: {updated_count}"))

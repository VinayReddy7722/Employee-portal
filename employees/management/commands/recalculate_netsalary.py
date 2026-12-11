from django.core.management.base import BaseCommand
from employees.models import Payslip

class Command(BaseCommand):
    help = 'Recalculate net_salary for all Payslip records'

    def handle(self, *args, **options):
        count = 0
        for payslip in Payslip.objects.all():
            payslip.net_salary = payslip.calculate_net_salary()
            payslip.save(update_fields=['net_salary'])
            count += 1
        self.stdout.write(self.style.SUCCESS(f'Recalculated net_salary for {count} payslips.'))

from django.core.management.base import BaseCommand
from employees.models import LeaveApplication, LeaveBalance
from employees.models_leave_tables import PaidLeave, LopLeave

class Command(BaseCommand):
    help = 'Clears all leave-related data from the database.'

    def handle(self, *args, **options):
        LeaveApplication.objects.all().delete()
        LeaveBalance.objects.all().delete()
        # Try to clear PaidLeave and LopLeave, but skip if table does not exist
        from django.db import connection
        existing_tables = connection.introspection.table_names()
        if 'employees_paidleave' in existing_tables:
            PaidLeave.objects.all().delete()
        else:
            self.stdout.write(self.style.WARNING('Table employees_paidleave does not exist.'))
        if 'employees_lopleave' in existing_tables:
            LopLeave.objects.all().delete()
        else:
            self.stdout.write(self.style.WARNING('Table employees_lopleave does not exist.'))
        self.stdout.write(self.style.SUCCESS('All leave-related data has been cleared (where tables exist).'))

from django.core.management.base import BaseCommand
from employees.models import LeaveApplication

class Command(BaseCommand):
    help = 'Fixes lop_days for all approved LOP leaves (sets to total_days if 0)'

    def handle(self, *args, **options):
        count = 0
        for leave in LeaveApplication.objects.filter(status='approved', paid_days=0):
            if leave.lop_days == 0:
                leave.lop_days = leave.total_days
                leave.save()
                count += 1
        self.stdout.write(self.style.SUCCESS(f'Updated {count} LOP leave records.'))

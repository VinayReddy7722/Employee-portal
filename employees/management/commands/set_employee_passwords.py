from django.core.management.base import BaseCommand
from employees.models import Employee

class Command(BaseCommand):
    help = 'Set default passwords for employees'

    def handle(self, *args, **kwargs):
        employees = Employee.objects.all()
        default_password = 'Vinay@123'
        count = 0
        
        for employee in employees:
            employee.set_password(default_password)
            employee.save()
            count += 1
            self.stdout.write(f'Set password for {employee.email} to {default_password}')
        
        self.stdout.write(self.style.SUCCESS(f'Successfully updated {count} employee passwords')) 
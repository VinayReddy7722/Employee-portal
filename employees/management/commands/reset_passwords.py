from django.core.management.base import BaseCommand
from employees.models import Employee

class Command(BaseCommand):
    help = 'Reset all employee passwords to Vinay@123'

    def handle(self, *args, **kwargs):
        default_password = 'Vinay@123'
        count = 0
        
        for employee in Employee.objects.all():
            employee.set_password(default_password)
            employee.save()
            count += 1
            self.stdout.write(f'Reset password for {employee.email} to {default_password}')
        
        self.stdout.write(self.style.SUCCESS(f'Successfully reset {count} passwords to {default_password}')) 
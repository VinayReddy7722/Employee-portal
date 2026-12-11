import os
import sys
import django

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from employees.models import Timesheet, Employee

total_count = Timesheet.objects.count()
print(f"Total timesheets in DB: {total_count}")

recent = Timesheet.objects.all().order_by('-insert_date_time')[:10]
for ts in recent:
    print(f"ID: {ts.pk}, Employee: {ts.employee}, Date: {ts.date}, Status: {ts.status}")

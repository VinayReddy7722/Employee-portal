import os
import sys
import django

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from employees.models import Timesheet

# Move ALL timesheets back to 'pending'
count = Timesheet.objects.all().update(status='pending')

print(f"Successfully moved ALL {count} timesheet entries back to 'Pending' status.")

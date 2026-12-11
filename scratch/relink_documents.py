import os
import sys
import django
from datetime import datetime

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from employees.models import Timesheet, TimesheetDocument, Employee

MEDIA_ROOT = r'd:\Vinay\0405_erms\media'
DOCS_DIR = os.path.join(MEDIA_ROOT, 'timesheet_documents')

if not os.path.exists(DOCS_DIR):
    print(f"Directory not found: {DOCS_DIR}")
    sys.exit(1)

print("Starting relinking process...")

relinked_count = 0
skipped_count = 0

# Walk through the employee directories
for emp_folder in os.listdir(DOCS_DIR):
    emp_path = os.path.join(DOCS_DIR, emp_folder)
    if not os.path.isdir(emp_path):
        continue
    
    # Try to extract employee ID (e.g., MLOPS-18091)
    emp_id = emp_folder.split('_')[0]
    try:
        employee = Employee.objects.get(employee_id=emp_id)
    except Employee.DoesNotExist:
        print(f"Skipping: Employee {emp_id} not found in DB.")
        skipped_count += 1
        continue

    # Walk through month folders
    for month_folder in os.listdir(emp_path):
        month_path = os.path.join(emp_path, month_folder)
        if not os.path.isdir(month_path):
            continue
            
        # Parse month/year (e.g., March_2026)
        try:
            dt = datetime.strptime(month_folder, '%B_%Y')
            month = dt.month
            year = dt.year
        except ValueError:
            print(f"Skipping invalid month folder: {month_folder}")
            continue

        # Files in this month
        for filename in os.listdir(month_path):
            file_path = os.path.join(month_path, filename)
            if not os.path.isfile(file_path):
                continue
                
            # Relative path for the FileField
            rel_path = os.path.relpath(file_path, MEDIA_ROOT).replace('\\', '/')
            
            # Check if this document is already in the DB
            if TimesheetDocument.objects.filter(file=rel_path).exists():
                continue
                
            # Find a timesheet to link it to
            # We link it to the first timesheet of that month for that employee
            # as a fallback if we can't determine the exact day.
            target_ts = Timesheet.objects.filter(
                employee=employee,
                date__year=year,
                date__month=month
            ).order_by('date').first()
            
            if target_ts:
                TimesheetDocument.objects.create(
                    timesheet=target_ts,
                    file=rel_path,
                    description=f"Restored from disk: {filename}"
                )
                print(f"Linked {filename} to {employee.full_name} for {month_folder}")
                relinked_count += 1
            else:
                print(f"No timesheet found for {employee.full_name} in {month_folder} to link {filename}")
                skipped_count += 1

print(f"\nRelinking complete!")
print(f"Total files relinked: {relinked_count}")
print(f"Total files skipped: {skipped_count}")

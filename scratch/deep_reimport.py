import os
import sys
import django
from datetime import datetime
from django.core.files import File

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from employees.models import Timesheet, TimesheetDocument, Employee
from employees.services import process_timesheet_file

MEDIA_ROOT = r'd:\Vinay\0405_erms\media'
DOCS_DIR = os.path.join(MEDIA_ROOT, 'timesheet_documents')

if not os.path.exists(DOCS_DIR):
    print(f"Directory not found: {DOCS_DIR}")
    sys.exit(1)

print("Starting Deep Re-Import process...")

created_ts_count = 0
relinked_doc_count = 0

# Walk through the employee directories
for emp_folder in os.listdir(DOCS_DIR):
    emp_path = os.path.join(DOCS_DIR, emp_folder)
    if not os.path.isdir(emp_path):
        continue
    
    emp_id = emp_folder.split('_')[0]
    try:
        employee = Employee.objects.get(employee_id=emp_id)
    except Employee.DoesNotExist:
        continue

    for month_folder in os.listdir(emp_path):
        month_path = os.path.join(emp_path, month_folder)
        if not os.path.isdir(month_path):
            continue

        for filename in os.listdir(month_path):
            file_path = os.path.join(month_path, filename)
            if not os.path.isfile(file_path):
                continue
                
            print(f"Processing {filename} for {employee.full_name}...")
            
            with open(file_path, 'rb') as f:
                django_file = File(f, name=filename)
                
                # 1. Parse the file and create/update timesheets
                # This will create the missing TS records
                summary = process_timesheet_file(django_file, employee)
                
                created_ts_count += summary.get('created', 0)
                
                # 2. Link the document to the first processed date
                if summary.get('dates_processed'):
                    first_date = summary['dates_processed'][0]
                    first_ts = Timesheet.objects.filter(employee=employee, date=first_date).first()
                    
                    if first_ts:
                        # Path relative to MEDIA_ROOT
                        rel_path = os.path.relpath(file_path, MEDIA_ROOT).replace('\\', '/')
                        
                        # Only create if doesn't exist
                        if not TimesheetDocument.objects.filter(timesheet=first_ts, file=rel_path).exists():
                            TimesheetDocument.objects.create(
                                timesheet=first_ts,
                                file=rel_path,
                                description=f"Restored via Deep Re-Import: {filename}"
                            )
                            relinked_doc_count += 1
                            
                            # Link to other dates in the same batch
                            for d in summary['dates_processed'][1:]:
                                other_ts = Timesheet.objects.filter(employee=employee, date=d).first()
                                if other_ts and not TimesheetDocument.objects.filter(timesheet=other_ts, file=rel_path).exists():
                                    TimesheetDocument.objects.create(
                                        timesheet=other_ts,
                                        file=rel_path,
                                        description=f"Restored via Deep Re-Import: {filename}"
                                    )

print(f"\nDeep Re-Import complete!")
print(f"Total Timesheets Created: {created_ts_count}")
print(f"Total Documents Relinked: {relinked_doc_count}")

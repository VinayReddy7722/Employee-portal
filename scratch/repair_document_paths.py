import os
import sys
import django

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from employees.models import TimesheetDocument

MEDIA_ROOT = r'd:\Vinay\0405_erms\media'
DOCS_DIR = os.path.join(MEDIA_ROOT, 'timesheet_documents')

print("Starting Path Repair process...")

repaired_count = 0
not_found_count = 0

# Get all documents that are currently 'missing' according to their DB path
all_docs = TimesheetDocument.objects.all()

for doc in all_docs:
    if os.path.exists(doc.file.path):
        continue
        
    # File is missing at current path, let's try to find it
    filename = os.path.basename(doc.file.name)
    employee = doc.timesheet.employee
    
    # Standard employee folder name
    emp_folder_prefix = f"{employee.employee_id}"
    
    found = False
    # Search in all subfolders of timesheet_documents
    for root, dirs, files in os.walk(DOCS_DIR):
        if filename in files:
            # Check if this folder belongs to the right employee
            if emp_folder_prefix in root:
                # Found it!
                new_rel_path = os.path.relpath(os.path.join(root, filename), MEDIA_ROOT).replace('\\', '/')
                doc.file.name = new_rel_path
                doc.save()
                repaired_count += 1
                found = True
                break
    
    if not found:
        # print(f"Could not find file on disk: {filename} for {employee.full_name}")
        not_found_count += 1

print(f"\nPath Repair complete!")
print(f"Total paths repaired: {repaired_count}")
print(f"Files still missing on disk: {not_found_count}")

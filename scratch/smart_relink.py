import os
import sys
import django
import re
from io import BytesIO
from django.core.files import File

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from employees.models import Timesheet, TimesheetDocument, Employee
from employees.services import process_timesheet_file
import pdfplumber

MEDIA_ROOT = r'd:\Vinay\0405_erms\media'
DOCS_DIR = os.path.join(MEDIA_ROOT, 'timesheet_documents')

print("Starting Smart Relink process (Parsing PDFs for names/dates)...")

def find_employee_in_text(text):
    employees = Employee.objects.all()
    for emp in employees:
        full_name = f"{emp.first_name} {emp.last_name}".lower().strip()
        if full_name and full_name in text.lower():
            return emp
    return None

fixed_count = 0

# Walk through all documents
for root, dirs, files in os.walk(DOCS_DIR):
    for filename in files:
        if not filename.lower().endswith('.pdf'): continue
        
        file_path = os.path.join(root, filename)
        rel_path = os.path.relpath(file_path, MEDIA_ROOT).replace('\\', '/')
        
        try:
            with pdfplumber.open(file_path) as pdf:
                text = ""
                for page in pdf.pages:
                    text += page.extract_text() + "\n"
                
                # 1. Identify correct employee from PDF content
                correct_emp = find_employee_in_text(text)
                if not correct_emp:
                    continue
                
                # 2. Identify correct dates from PDF content
                # We use the existing service to get the dates
                with open(file_path, 'rb') as f:
                    summary = process_timesheet_file(File(f, name=filename), correct_emp)
                
                if summary.get('dates_processed'):
                    first_date = summary['dates_processed'][0]
                    target_ts = Timesheet.objects.filter(employee=correct_emp, date=first_date).first()
                    
                    if target_ts:
                        # Check if it's already linked correctly
                        existing = TimesheetDocument.objects.filter(file=rel_path).first()
                        
                        if not existing or existing.timesheet != target_ts or existing.timesheet.employee != correct_emp:
                            # Re-link it!
                            if existing:
                                existing.delete()
                            
                            TimesheetDocument.objects.create(
                                timesheet=target_ts,
                                file=rel_path,
                                description=f"Smart Relinked: {filename}"
                            )
                            print(f"FIXED: {filename} -> {correct_emp.full_name} ({first_date})")
                            fixed_count += 1
        except Exception as e:
            print(f"Error processing {filename}: {e}")

print(f"\nSmart Relink complete!")
print(f"Total files corrected: {fixed_count}")

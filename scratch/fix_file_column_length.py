import os
import sys
import django
from django.db import connection

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

with connection.cursor() as cursor:
    # Check current column length
    cursor.execute("DESCRIBE employees_timesheetdocument")
    columns = cursor.fetchall()
    for col in columns:
        if col[0] == 'file':
            print(f"Current 'file' column: {col}")
    
    # Alter column to be longer
    print("Altering 'file' column to VARCHAR(255)...")
    cursor.execute("ALTER TABLE employees_timesheetdocument MODIFY file VARCHAR(255)")
    
    print("Done.")

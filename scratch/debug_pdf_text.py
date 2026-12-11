import os
import sys
import django
from io import BytesIO

# Add the project directory to sys.path
sys.path.append(r'd:\Vinay\0405_erms')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

import pdfplumber

file_path = r'd:\Vinay\0405_erms\media\timesheet_documents\MLOPS-18091_Syed_Naveed_Ahmed\March_2026\15th_to_21st_March_-_KavyaNayini_CibRINI.pdf'

print(f"Extracting text from: {file_path}")

try:
    with pdfplumber.open(file_path) as pdf:
        for i, page in enumerate(pdf.pages):
            print(f"--- Page {i+1} ---")
            print(page.extract_text())
except Exception as e:
    print(f"Error: {e}")

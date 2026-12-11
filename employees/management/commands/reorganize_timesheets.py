import os
from django.core.management.base import BaseCommand
from django.conf import settings
from employees.models import TimesheetDocument
import shutil

class Command(BaseCommand):
    help = 'Reorganize existing timesheet documents into month/year folders'

    def handle(self, *args, **options):
        documents = TimesheetDocument.objects.all()
        moved_count = 0
        error_count = 0
        skipped_count = 0

        self.stdout.write(f"Starting reorganization of {documents.count()} documents...")

        for doc in documents:
            if not doc.file:
                skipped_count += 1
                continue

            old_path = doc.file.name
            
            # Calculate new path using the same logic as in models.py
            employee = doc.timesheet.employee
            if not employee:
                self.stdout.write(self.style.WARNING(f"Document {doc.document_id} has no employee associated with its timesheet."))
                skipped_count += 1
                continue
                
            employee_id = employee.employee_id if employee and employee.employee_id else employee.id
            employee_name = f"{employee.first_name}_{employee.last_name}".replace(' ', '_')
            month_year = doc.timesheet.date.strftime('%B_%Y')
            filename = os.path.basename(old_path)
            
            new_path = f'timesheet_documents/{employee_id}_{employee_name}/{month_year}/{filename}'
            
            if old_path == new_path:
                skipped_count += 1
                continue

            # Full physical paths
            old_full_path = os.path.join(settings.MEDIA_ROOT, old_path)
            new_full_path = os.path.join(settings.MEDIA_ROOT, new_path)

            if not os.path.exists(old_full_path):
                self.stdout.write(self.style.WARNING(f"File not found on disk: {old_full_path}"))
                # Still update DB if it's already moved or needs to be consistent? 
                # Better to skip to avoid database corruption of paths that don't exist.
                skipped_count += 1
                continue

            # Create new directory
            os.makedirs(os.path.dirname(new_full_path), exist_ok=True)

            try:
                # Move file
                # If target already exists, we might need to handle name collision
                if os.path.exists(new_full_path) and old_full_path != new_full_path:
                    self.stdout.write(self.style.WARNING(f"Target already exists: {new_path}. Skipping to avoid overwrite."))
                    skipped_count += 1
                    continue

                shutil.move(old_full_path, new_full_path)
                
                # Update DB
                doc.file.name = new_path
                doc.save(update_fields=['file'])
                
                moved_count += 1
                self.stdout.write(self.style.SUCCESS(f"Moved: {old_path} -> {new_path}"))
                
                # Try to clean up empty old directory
                try:
                    old_dir = os.path.dirname(old_full_path)
                    if os.path.exists(old_dir) and not os.listdir(old_dir):
                        os.rmdir(old_dir)
                except:
                    pass
            except Exception as e:
                error_count += 1
                self.stdout.write(self.style.ERROR(f"Error moving {old_path}: {str(e)}"))

        self.stdout.write(self.style.SUCCESS(f"Reorganization complete."))
        self.stdout.write(f"Moved: {moved_count}")
        self.stdout.write(f"Skipped/Already Correct: {skipped_count}")
        self.stdout.write(f"Errors: {error_count}")

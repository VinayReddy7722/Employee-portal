from django.core.management.base import BaseCommand
from employees.models import Project

class Command(BaseCommand):
    help = 'Remove duplicate projects (case-sensitive, trimmed) and keep only the first occurrence.'

    def handle(self, *args, **options):
        names_seen = set()
        deleted_count = 0
        for project in Project.objects.order_by('id'):
            norm = project.project_name.strip()
            if norm in names_seen:
                self.stdout.write(self.style.WARNING(f'Deleting duplicate: "{project.project_name}" (ID: {project.id})'))
                project.delete()
                deleted_count += 1
            else:
                if project.project_name != norm:
                    self.stdout.write(self.style.NOTICE(f'Trimming name: "{project.project_name}" -> "{norm}" (ID: {project.id})'))
                    project.project_name = norm
                    project.save()
                names_seen.add(norm)
        self.stdout.write(self.style.SUCCESS(f'Cleanup complete. Deleted {deleted_count} duplicate projects.')) 
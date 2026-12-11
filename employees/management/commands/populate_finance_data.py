from django.core.management.base import BaseCommand
from employees.models import ExpenseCategory, Company
from django.utils import timezone

class Command(BaseCommand):
    help = 'Populate initial finance data for Finance MIS module'

    def handle(self, *args, **options):
        self.stdout.write('Creating expense categories...')

        # Create expense categories
        categories = [
            {'name': 'Office Supplies', 'description': 'Stationery, printer ink, office equipment', 'is_active': True},
            {'name': 'Travel & Conveyance', 'description': 'Travel expenses, fuel, transportation', 'is_active': True},
            {'name': 'Meals & Entertainment', 'description': 'Client meetings, team lunches', 'is_active': True},
            {'name': 'Software & Tools', 'description': 'Software licenses, development tools', 'is_active': True},
            {'name': 'Marketing & Advertising', 'description': 'Marketing campaigns, business promotion', 'is_active': True},
            {'name': 'Professional Services', 'description': 'Consulting, legal, accounting services', 'is_active': True},
            {'name': 'Utilities', 'description': 'Internet, electricity, phone bills', 'is_active': True},
            {'name': 'Training & Development', 'description': 'Courses, workshops, certifications', 'is_active': True},
            {'name': 'Hardware & Equipment', 'description': 'Computers, furniture, machinery', 'is_active': True},
            {'name': 'Miscellaneous', 'description': 'Other business expenses', 'is_active': True},
        ]

        for category_data in categories:
            category, created = ExpenseCategory.objects.get_or_create(
                name=category_data['name'],
                defaults=category_data
            )
            if created:
                self.stdout.write(f'  Created: {category.name}')
            else:
                self.stdout.write(f'  Exists: {category.name}')

        # Check if we have any companies to use as clients
        companies_count = Company.objects.count()
        if companies_count > 0:
            self.stdout.write(f'Found {companies_count} companies that can be used as clients.')
        else:
            self.stdout.write('No companies found. You may want to create some companies first.')

        self.stdout.write(self.style.SUCCESS('Finance data population completed!'))
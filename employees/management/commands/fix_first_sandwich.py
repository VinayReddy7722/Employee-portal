from django.core.management.base import BaseCommand
from employees.models import LeaveApplication
from employees.leave_utils import get_holiday_dates
from datetime import timedelta

class Command(BaseCommand):
    help = 'Fixes paid_days/lop_days for first sandwich leaves to only count working days.'

    def handle(self, *args, **options):
        updated = 0
        for leave in LeaveApplication.objects.filter(is_sandwich_applied=True, status='approved'):
            # Find all sandwich leaves in the period
            year = leave.start_date.year
            holidays = get_holiday_dates(year)
            period_name = "Jan-Jun" if leave.start_date.month <= 6 else "Jul-Dec"
            period_start = leave.start_date.replace(month=1, day=1) if period_name == "Jan-Jun" else leave.start_date.replace(month=7, day=1)
            period_end = leave.start_date.replace(month=6, day=30) if period_name == "Jan-Jun" else leave.start_date.replace(month=12, day=31)
            period_leaves = LeaveApplication.objects.filter(
                employee=leave.employee,
                start_date__lte=period_end,
                end_date__gte=period_start,
                status='approved',
                is_sandwich_applied=True
            ).order_by('start_date')
            sandwich_position = 1
            for idx, l in enumerate(period_leaves):
                if l.pk == leave.pk:
                    sandwich_position = idx + 1
                    break
            if sandwich_position == 1:
                # Only working days count for first sandwich leave
                curr = leave.start_date
                working_days = 0
                while curr <= leave.end_date:
                    if curr.weekday() < 5 and curr not in holidays:
                        working_days += 1
                    curr += timedelta(days=1)
                if leave.paid_days > 0:
                    leave.paid_days = working_days
                    leave.lop_days = 0
                else:
                    leave.lop_days = working_days
                    leave.paid_days = 0
                leave.save()
                updated += 1
        self.stdout.write(self.style.SUCCESS(f'Updated {updated} first sandwich leave records.'))

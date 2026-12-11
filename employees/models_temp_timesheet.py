from django.db import models

class Timesheet(models.Model):
    timesheet_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    project = models.ForeignKey('Project', on_delete=models.CASCADE, null=True, blank=True)
    date = models.DateField()
    hours_worked = models.DecimalField(
        max_digits=5,
        decimal_places=1,
        verbose_name='Hours Worked per Week'
    )
    STATUS_CHOICES = [
        ('present', 'Present'),
        ('leave', 'Leave'),
        ('half_day', 'Half Day'),
        ('holiday', 'Holiday'),
        ('day_off', 'Day Off'),
        ('wfh', 'Work From Home'),
    ]
    attendance_status = models.CharField(
        max_length=20, 
        choices=STATUS_CHOICES, 
        default='present',
        verbose_name='Attendance Status'
    )
    task_description = models.TextField()
    worked_for = models.CharField(max_length=100)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.hours_worked < 0:
            raise ValidationError("Hours worked must be non-negative") # Changed from <= 0 to allow 0 for leaves
        # Removed 168 hours check as this is now daily

    def __str__(self):
        return f"{self.employee} - {self.date} ({self.attendance_status})"

    @property
    def available_projects(self):
        from .models import Project
        return Project.objects.filter(
            employeeproject__employee=self.employee,
            employeeproject__status='in_progress'
        ).distinct()

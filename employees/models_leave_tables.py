from django.db import models
from employees.models import Employee

class PaidLeave(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='paid_leaves')
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.FloatField()
    leave_type = models.CharField(max_length=50)
    reason = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, default='approved')
    created_at = models.DateTimeField(auto_now_add=True)

class LopLeave(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='lop_leaves')
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.FloatField()
    leave_type = models.CharField(max_length=50)
    reason = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, default='approved')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'employees'

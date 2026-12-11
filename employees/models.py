
import uuid
# Management command to recalculate net_salary for all payslips
from django.core.management.base import BaseCommand
class Command(BaseCommand):
    help = 'Recalculate net_salary for all Payslip records'

    def handle(self, *args, **options):
        from employees.models import Payslip
        count = 0
        for payslip in Payslip.objects.all():
            payslip.net_salary = payslip.calculate_net_salary()
            payslip.save(update_fields=['net_salary'])
            count += 1
        self.stdout.write(self.style.SUCCESS(f'Recalculated net_salary for {count} payslips.'))
from django.db import models
from django.core.exceptions import ValidationError, ObjectDoesNotExist
from django.core.validators import MinLengthValidator, MaxLengthValidator, RegexValidator, MinValueValidator, MaxValueValidator
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.utils import timezone
import os

from dateutil.relativedelta import relativedelta
from django.contrib.auth.hashers import make_password
import calendar

class EmployeeManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('The Email field must be set')
        email = self.normalize_email(email)
        
        # Remove username if it's in extra_fields
        extra_fields.pop('username', None)
        
        # Set default values for required fields if not provided
        extra_fields.setdefault('first_name', '')
        extra_fields.setdefault('last_name', '')
        extra_fields.setdefault('phone_number', '')
        
        # Explicitly set date_of_joining to today
        extra_fields['date_of_joining'] = timezone.now().date()
        
        user = self.model(email=email, **extra_fields)
        # Set default password if none provided
        user.set_password(password or 'Vinay@123')
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        # Set required superuser fields
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)
        extra_fields.setdefault('designation', 'Administrator')
        extra_fields.setdefault('status', 'active')
        
        # Explicitly set date_of_joining to today
        extra_fields['date_of_joining'] = timezone.now().date()
        
        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')
            
        return self.create_user(email, password, **extra_fields)

def profile_picture_upload_path(instance, filename):
    import os
    ext = filename.split('.')[-1] if '.' in filename else 'jpg'
    emp_id = instance.employee_id if instance.employee_id else 'New'
    first_name = instance.first_name.strip().replace(' ', '_') if instance.first_name else ''
    last_name = instance.last_name.strip().replace(' ', '_') if instance.last_name else ''
    
    full_name = f"{first_name}_{last_name}".strip('_')
    if not full_name:
        full_name = "User"
        
    new_filename = f"{emp_id}_{full_name}.{ext}"
    return os.path.join('profile_pics', new_filename)

class Team(models.Model):
    name = models.CharField(max_length=100)
    lead = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True, blank=True, related_name='led_teams')

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Team"
        verbose_name_plural = "Teams"

class Employee(AbstractUser):
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('inactive', 'Inactive')
    ]
    
    # Remove username field completely
    username = None
    
    # Make email the main identifier
    email = models.EmailField(unique=True)
    
    # Other fields
    phone_number = models.CharField(
        max_length=20,
        validators=[
            RegexValidator(
                regex=r'^\+?[0-9-() ]{8,}$',
                message='Phone number must contain at least 8 digits and can include +, -, (), and spaces.',
                code='invalid_phone'
            )
        ],
        help_text='Enter a valid phone number (minimum 8 digits)'
    )
    designation = models.CharField(max_length=100, null=True, blank=True)
    teams = models.ManyToManyField(Team, blank=True, related_name='members')
    pan_number = models.CharField("PAN Number", max_length=20, null=True, blank=True)
    aadhar_number = models.CharField("Aadhar Number", max_length=20, null=True, blank=True)
    uan_number = models.CharField("UAN Number (PF)", max_length=32, null=True, blank=True)
    esic = models.CharField("ESIC Number", max_length=32, null=True, blank=True)
    ip_number = models.CharField("IP Number (ESI)", max_length=32, null=True, blank=True)
    address = models.CharField(max_length=255, null=True, blank=True)
    city = models.CharField(max_length=100, null=True, blank=True)
    state = models.CharField(max_length=100, null=True, blank=True)
    permanent_address = models.CharField(max_length=255, null=True, blank=True)
    permanent_city = models.CharField(max_length=100, null=True, blank=True)  # Permanent city
    permanent_state = models.CharField(max_length=100, null=True, blank=True)  # Permanent state
    date_of_birth = models.DateField(null=True, blank=True)
    date_of_joining = models.DateField()
    probation_period_months = models.PositiveIntegerField(
        "Probation Period (Months)",
        default=3,
        help_text="Probation duration in months (e.g. 3, 6, or 0 if no probation)"
    )
    probation_end_date = models.DateField(
        "Probation End Date",
        null=True,
        blank=True,
        help_text="Custom probation end date. Overrides months calculation if specified."
    )
    relieving_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='active')
    is_internal = models.BooleanField(default=False, help_text='Check if this is an internal employee')
    requires_timesheet = models.BooleanField(default=False, help_text='Check if this employee is required to submit timesheets')
    is_full_time = models.BooleanField(default=False, help_text='Check if this is a full-time employee')
    deployed_to = models.ForeignKey('Company', on_delete=models.SET_NULL, null=True, blank=True, related_name='full_time_employees', verbose_name='Deployed To')
    deployed_location = models.ForeignKey('CompanyLocation', on_delete=models.SET_NULL, null=True, blank=True, related_name='full_time_employees', verbose_name='Location')
    ctc = models.DecimalField("CTC", max_digits=12, decimal_places=2, null=True, blank=True)
    employee_id = models.CharField(max_length=50, unique=True, null=True, blank=True)
    profile_picture = models.ImageField(upload_to=profile_picture_upload_path, null=True, blank=True)
    
    # Authentication fields
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['first_name', 'last_name']
    
    objects = EmployeeManager()

    def is_admin(self):
        return self.is_superuser

    @property
    def is_team_lead(self):
        """Check if this employee is a lead of any team"""
        return self.led_teams.exists()

    @property
    def effective_probation_end_date(self):
        """Get the effective probation end date"""
        if self.probation_end_date:
            return self.probation_end_date
        if self.date_of_joining and (self.probation_period_months or self.probation_period_months == 0):
            if self.probation_period_months == 0:
                return self.date_of_joining
            from dateutil.relativedelta import relativedelta
            return self.date_of_joining + relativedelta(months=self.probation_period_months)
        return None

    @property
    def is_probation_over(self):
        """Check if probation is completed"""
        if not self.date_of_joining or self.probation_period_months == 0:
            return True
        end_date = self.effective_probation_end_date
        if not end_date:
            return True
        from datetime import date
        return date.today() >= end_date

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        
        # Check if relieving date has passed and update status to inactive
        if self.relieving_date:
            from django.utils import timezone
            if self.relieving_date < timezone.now().date() and self.status == 'active':
                self.status = 'inactive'
        
        if is_new:
            # Generate employee ID if not set
            if not self.employee_id:
                # Get all employee IDs starting with MLOPS- (case-insensitive)
                all_ids = Employee.objects.filter(
                    employee_id__isnull=False,
                    employee_id__istartswith='MLOPS-'
                ).values_list('employee_id', flat=True)
                
                # Find the true maximum numeric suffix in Python
                max_number = 0
                for emp_id in all_ids:
                    parts = emp_id.strip().split('-')
                    if len(parts) >= 2:
                        try:
                            # Parse the numeric part (index 1)
                            num = int(parts[1])
                            if num > max_number:
                                max_number = num
                        except ValueError:
                            # Ignore IDs that don't have a valid number in the second position
                            continue
                
                new_number = max_number + 1
                # Format the new employee ID with leading zeros
                self.employee_id = f"MLOPS-{new_number:05d}"
            
            # Set is_active True by default
            self.is_active = True
        
        # Always ensure password is hashed
        if self.password and not self.password.startswith('pbkdf2_sha256'):
            self.password = make_password(self.password)
        
        # For superusers, ensure required permissions are set
        if self.is_superuser:
            self.is_staff = True
            self.is_active = True
            self.status = 'active'
        
        # Save without signals if this is a login update
        if len(args) > 0 and isinstance(args[0], dict) and args[0].get('update_fields') == ['last_login']:
            kwargs['update_fields'] = ['last_login']
            super(AbstractUser, self).save(*args, **kwargs)
        else:
            super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.employee_id} - {self.full_name}"

    # Add this method to ensure email is used for authentication
    def get_username(self):
        return self.email

    def clean(self):
        super().clean()
        self.username = self.email  # Ensure username is always synced with email

    class Meta:
        verbose_name = "Employee Detail"
        verbose_name_plural = "Employee Details"
        permissions = [
            ("can_view_upcoming_events", "Can view upcoming birthdays, anniversaries, and holidays"),
        ]
class PaidLeave(models.Model):
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE, related_name='paid_leaves')
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.FloatField()
    leave_type = models.CharField(max_length=50)
    reason = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, default='approved')
    created_at = models.DateTimeField(auto_now_add=True)

class LopLeave(models.Model):
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE, related_name='lop_leaves')
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.FloatField()
    leave_type = models.CharField(max_length=50)
    reason = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, default='approved')
    created_at = models.DateTimeField(auto_now_add=True)




class EmployeeImmigration(models.Model):
    AUTHORIZATION_STATUS = [
        ('authorized', 'Authorized'),
        ('not_authorized', 'Not Authorized'),
        ('pending', 'Pending')
    ]
    
    immigration_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    visa_type = models.CharField(max_length=100)
    visa_number = models.CharField(max_length=100)
    visa_expiration = models.DateField()
    passport_number = models.CharField(max_length=100)
    passport_expiration = models.DateField()
    work_authorization_status = models.CharField(
        max_length=100,
        choices=AUTHORIZATION_STATUS,
        default='not_authorized'
    )
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.employee.first_name} {self.employee.last_name} - Immigration Details"

class EmployeeEducation(models.Model):
    education_id = models.AutoField(primary_key=True)
    INSTITUTION_TYPES = [
        ('university', 'University'),
        ('college', 'College'),
        ('technical', 'Technical School'),
        ('other', 'Other')
    ]
    
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    institution = models.CharField(max_length=100, null=True, blank=True)
    institution_location = models.CharField(max_length=100, blank=True, null=True)
    institution_type = models.CharField(max_length=20, choices=INSTITUTION_TYPES, default='university')
    degree = models.CharField(max_length=100)
    degree_type = models.CharField(max_length=50, blank=True, null=True)
    major = models.CharField(max_length=100, blank=True, null=True)
    minor = models.CharField(max_length=100, blank=True, null=True)
    specialization = models.CharField(max_length=100, blank=True, null=True)
    start_date = models.DateField(null=True, blank=True)
    graduation_date = models.DateField()
    gpa = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True)
    honors = models.TextField(blank=True, null=True)
    thesis_title = models.CharField(max_length=200, blank=True, null=True)
    activities = models.TextField(blank=True, null=True)
    certifications = models.TextField(blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.employee} - {self.degree} in {self.major or 'N/A'}"

class EmployeeSkills(models.Model):
    PROFICIENCY_CHOICES = [
        ('beginner', 'Beginner'),
        ('intermediate', 'Intermediate'),
        ('advanced', 'Advanced')
    ]
    
    skill_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE)
    skill_name = models.CharField(max_length=100)
    proficiency_level = models.CharField(max_length=20, choices=PROFICIENCY_CHOICES)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def clean(self):
        if not self.pk and self.employee_id:  # Only check for new records
            existing = EmployeeSkills.objects.filter(
                employee_id=self.employee_id,
                skill_name__iexact=self.skill_name
            ).exists()
            if existing:
                raise ValidationError({
                    'skill_name': 'This skill already exists for this employee.'
                })

    class Meta:
        unique_together = ('employee', 'skill_name')
        verbose_name_plural = 'Employee Skills'

    def __str__(self):
        return f"{self.employee.first_name} - {self.skill_name}"

class EmployeeExperience(models.Model):
    experience_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    company_name = models.CharField(max_length=100)
    job_title = models.CharField(max_length=100)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    description = models.TextField()
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        is_new = self.pk is None  # Check if this is a new record
        
        if is_new:
            # Only create company record for new experiences with required fields
            Company.objects.create(
                employee=self.employee,
                company_name=self.company_name,
                location=''  # Default empty location
            )
        
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.employee} - {self.company_name}"

class EmployeePay(models.Model):
    PAY_FREQUENCY_CHOICES = [
        ('weekly', 'Weekly'),
        ('bi-weekly', 'Bi-Weekly'),
        ('monthly', 'Monthly'),
        ('annually', 'Annually')
    ]
    
    pay_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    salary = models.DecimalField(max_digits=10, decimal_places=2)
    pay_frequency = models.CharField(max_length=10, choices=PAY_FREQUENCY_CHOICES)
    bonus = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=10, default='INR')
    rate_card = models.CharField(max_length=100, blank=True, null=True, verbose_name='Rate Card')
    pf_number = models.CharField(max_length=32, blank=True, null=True, verbose_name='PF Number')
    uan = models.CharField(max_length=32, blank=True, null=True, verbose_name='UAN')
    esic = models.CharField(max_length=32, blank=True, null=True, verbose_name='ESIC')
    includes_employer_pf = models.BooleanField(default=False, help_text="If checked, PF and Health Insurance will be calculated 2 times (doubles the deduction to include employer contribution). Also sets ESIC rate to 4%.")
    pay_code = models.CharField(max_length=20, unique=True, blank=True, null=True)
    effective_date = models.DateField(null=True, blank=True, help_text="The date from which this pay information is effective")
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-effective_date', '-insert_date_time']

    def __str__(self):
        return f"{self.employee} - {self.currency} {self.salary} ({self.get_pay_frequency_display()})" 

    @classmethod
    def get_active_pay(cls, employee, date=None):
        """
        Returns the EmployeePay record active for the given employee on the given date.
        It finds the record with the latest effective_date that is <= the given date.
        """
        if not date:
            from django.utils import timezone
            date = timezone.now().date()
        
        # Try to find the latest record that became effective before or on the given date
        active_pay = cls.objects.filter(
            employee=employee,
            effective_date__lte=date
        ).order_by('-effective_date', '-insert_date_time').first()
        
        # Fallback: if no record found for that date (e.g. date is before first effective date),
        # return the earliest available record.
        if not active_pay:
            active_pay = cls.objects.filter(employee=employee).order_by('effective_date', 'insert_date_time').first()
            
        return active_pay

    @classmethod
    def get_salary_for_month(cls, employee, year, month):
        """
        Calculate effective monthly salary and annual CTC for the given employee in a specific month/year.
        Handles:
        1. Standard single pay record (no hike in this month, or hike on the 1st of the month).
        2. Mid-month salary hike: pro-rates previous salary for days before the hike (1 to effective_date - 1),
           and current hike salary for days from the hike onwards (effective_date to month end).
        """
        from decimal import Decimal, ROUND_HALF_UP
        from datetime import date as dt_date
        import calendar

        try:
            y = int(year)
            m = int(month)
            days_in_month = calendar.monthrange(y, m)[1]
            month_start = dt_date(y, m, 1)
            month_end = dt_date(y, m, days_in_month)
        except (ValueError, TypeError):
            return {
                'active_pay': None,
                'salary': Decimal('0.00'),
                'annual_ctc': Decimal('0.00'),
                'monthly_salary': Decimal('0.00'),
                'is_mid_month_hike': False,
                'includes_employer_pf': False,
            }

        active_pay = cls.get_active_pay(employee, month_end)
        if not active_pay:
            return {
                'active_pay': None,
                'salary': Decimal('0.00'),
                'annual_ctc': Decimal('0.00'),
                'monthly_salary': Decimal('0.00'),
                'is_mid_month_hike': False,
                'includes_employer_pf': False,
            }

        # Check if a hike took effect MID-MONTH in this specific month (effective_date.day > 1)
        hike_pay = cls.objects.filter(
            employee=employee,
            effective_date__year=y,
            effective_date__month=m,
            effective_date__gt=month_start
        ).order_by('-effective_date', '-insert_date_time').first()

        prev_pay = None
        if hike_pay:
            prev_pay = cls.objects.filter(
                employee=employee,
                effective_date__lt=hike_pay.effective_date
            ).order_by('-effective_date', '-insert_date_time').first()

        if hike_pay and prev_pay:
            hike_day = hike_pay.effective_date.day
            days_before = hike_day - 1
            days_after = days_in_month - hike_day + 1

            prev_salary = Decimal(str(prev_pay.salary or 0))
            hike_salary = Decimal(str(hike_pay.salary or 0))

            # In ERMS, EmployeePay.salary is Annual CTC
            prev_annual = prev_salary
            hike_annual = hike_salary
            prev_monthly = (prev_annual / Decimal('12')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            hike_monthly = (hike_annual / Decimal('12')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

            blended_monthly = (
                (prev_monthly * Decimal(str(days_before)) / Decimal(str(days_in_month))) +
                (hike_monthly * Decimal(str(days_after)) / Decimal(str(days_in_month)))
            ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

            blended_annual = (blended_monthly * Decimal('12')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

            return {
                'active_pay': hike_pay,
                'salary': blended_annual,
                'annual_ctc': blended_annual,
                'monthly_salary': blended_monthly,
                'is_mid_month_hike': True,
                'hike_pay': hike_pay,
                'prev_pay': prev_pay,
                'hike_effective_date': hike_pay.effective_date,
                'days_before': days_before,
                'days_after': days_after,
                'days_in_month': days_in_month,
                'prev_salary': prev_salary,
                'hike_salary': hike_salary,
                'prev_annual': prev_annual.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
                'hike_annual': hike_annual.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
                'prev_monthly': prev_monthly,
                'hike_monthly': hike_monthly,
                'includes_employer_pf': bool(getattr(hike_pay, 'includes_employer_pf', False)),
            }

        # Normal month (no mid-month hike)
        curr_salary = Decimal(str(active_pay.salary or 0))
        curr_annual = curr_salary
        curr_monthly = (curr_salary / Decimal('12')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        return {
            'active_pay': active_pay,
            'salary': curr_salary,
            'annual_ctc': curr_annual,
            'monthly_salary': curr_monthly,
            'is_mid_month_hike': False,
            'hike_pay': None,
            'prev_pay': None,
            'hike_effective_date': None,
            'days_before': 0,
            'days_after': days_in_month,
            'days_in_month': days_in_month,
            'prev_salary': curr_salary,
            'hike_salary': curr_salary,
            'prev_annual': curr_annual,
            'hike_annual': curr_annual,
            'prev_monthly': curr_monthly,
            'hike_monthly': curr_monthly,
            'includes_employer_pf': bool(getattr(active_pay, 'includes_employer_pf', False)),
        }


    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.pay_code:
            import hashlib
            unique_str = f"PAYSTRUCT-{self.pk}-{self.insert_date_time}"
            hash_object = hashlib.sha1(unique_str.encode())
            hex_dig = hash_object.hexdigest().upper()
            self.pay_code = f"{hex_dig[:4]}-{hex_dig[4:8]}-{hex_dig[8:12]}"
            super().save(update_fields=['pay_code']) 

class Project(models.Model):
    STATUS_CHOICES = [
        ('not_started', 'Not Started'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('on_hold', 'On Hold'),
        ('cancelled', 'Cancelled')
    ]
    
    project_id = models.AutoField(primary_key=True)
    project_name = models.CharField(max_length=100)
    description = models.TextField(blank=True, null=True)
    technology = models.CharField(max_length=100, blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='in_progress')
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    company = models.ForeignKey('Company', on_delete=models.PROTECT, related_name='projects')
    point_of_contact = models.CharField(max_length=100, blank=True, null=True)
    added_by = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True)
    location = models.CharField(max_length=100, blank=True, null=True)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def __str__(self):
        name = self.project_name or f"Project {self.pk}"
        try:
            if self.company:
                return f"{name} ({self.company.company_name})"
        except ObjectDoesNotExist:
            pass
        return name

    class Meta:
        verbose_name = 'Project'
        verbose_name_plural = 'Projects'

    def get_company_details(self):
        try:
            if self.company:
                return {
                    'id': self.company.id,
                    'name': self.company.company_name,
                    'location': self.company.location
                }
        except ObjectDoesNotExist:
            pass
        return None

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

def project_document_path(instance, filename):
    # Create folder structure: project_documents/projectname/filename (ID removed)
    project_name = instance.project.project_name.replace(' ', '_') if instance.project.project_name else 'unknown_project'
    return f'project_documents/{project_name}/{filename}'

class ProjectDocument(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='documents')
    document = models.FileField(upload_to=project_document_path)
    document_name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True)

    def __str__(self):
        return f"{self.document_name} - {self.project.project_name}"

    class Meta:
        ordering = ['-uploaded_at']

class EmployeeProject(models.Model):
    assignment_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE)
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    role = models.CharField(max_length=100)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    worked_for = models.CharField(max_length=100, blank=True)
    location = models.ForeignKey('CompanyLocation', on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=20, choices=[
        ('active', 'Active'),
        ('completed', 'Completed'),
        ('on_hold', 'On Hold'),
        ('terminated', 'Terminated')
    ], default='active')
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('employee', 'project')

    def __str__(self):
        return f"{self.employee} - {self.project} ({self.role})"

    def clean(self):
        if not self.project:
            raise ValidationError('Project is required.')
        if not self.role:
            raise ValidationError('Role is required.')
        
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError('End date cannot be earlier than start date.')

    def save(self, *args, **kwargs):
        if self.project and self.project.company:
            self.worked_for = self.project.company.company_name
        super().save(*args, **kwargs)

    @property
    def available_projects(self):
        """Get list of in-progress projects for this employee"""
        return Project.objects.filter(
            employeeproject__employee=self.employee,
            employeeproject__status='in_progress'
        ).distinct()

class Timesheet(models.Model):
    timesheet_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    project = models.ForeignKey('Project', on_delete=models.CASCADE, null=True, blank=True)
    date = models.DateField()
    hours_worked = models.DecimalField(
        max_digits=5,
        decimal_places=1,
        verbose_name='Hours Worked'
    )
    STATUS_CHOICES = [
        ('present', 'Present'),
        ('leave', 'Leave'),
        ('half_day', 'Half Day'),
        ('holiday', 'Holiday'),
        ('day_off', 'Day Off'),
        ('wfh', 'Work From Home'),
        ('weekly', 'Weekly'),
    ]
    attendance_status = models.CharField(
        max_length=20, 
        choices=STATUS_CHOICES, 
        default='present',
        verbose_name='Attendance Status'
    )
    task_description = models.TextField()
    worked_for = models.CharField(max_length=100)
    status = models.CharField(
        max_length=20, 
        choices=[
            ('pending', 'Pending'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected')
        ],
        default='pending'
    )
    approved_by = models.ForeignKey(
        'Employee', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='approved_timesheets'
    )
    approval_date = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(null=True, blank=True)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def clean(self):
        if self.hours_worked is None:
            return
        if self.hours_worked < 0:
            raise ValidationError("Hours worked must be non-negative")
        attendance = (self.attendance_status or '').strip()
        if attendance == 'weekly':
            if self.hours_worked > 168:
                raise ValidationError("Weekly total hours cannot exceed 168")
        else:
            if self.hours_worked > 24:
                raise ValidationError("Hours worked cannot exceed 24 hours per day")

    @property
    def get_weekly_document(self):
        from .models import TimesheetDocument
        from datetime import timedelta
        # Find the start of the week (Sunday)
        # In Python, weekday() is 0 for Monday, 6 for Sunday.
        # To make Sunday=0, we use (weekday + 1) % 7
        days_since_sunday = (self.date.weekday() + 1) % 7
        start_of_week = self.date - timedelta(days=days_since_sunday)
        end_of_week = start_of_week + timedelta(days=6)
        
        # Look for any document linked to a day in this same week, picking the newest one
        return TimesheetDocument.objects.filter(
            timesheet__employee=self.employee,
            timesheet__date__range=[start_of_week, end_of_week]
        ).order_by('-uploaded_at').first()

    def __str__(self):
        import calendar
        month_name = calendar.month_name[self.date.month]
        year = self.date.year
        employee_id = self.employee.employee_id if self.employee and self.employee.employee_id else "N/A"
        employee_email = self.employee.email if self.employee and self.employee.email else "N/A"
        return f"{employee_id} - {employee_email} - {month_name} {year}"

    @property
    def available_projects(self):
        """Get list of in-progress projects for this employee"""
        return Project.objects.filter(
            employeeproject__employee=self.employee,
            employeeproject__status='in_progress'
        ).distinct()

def timesheet_document_path(instance, filename):
    # Create folder structure: timesheet_documents/employeeid_employeename/Month_Year/filename
    employee = instance.timesheet.employee
    employee_id = employee.employee_id if employee and employee.employee_id else employee.id
    employee_name = f"{employee.first_name}_{employee.last_name}".replace(' ', '_')
    
    # Get month and year from timesheet date
    month_year = instance.timesheet.date.strftime('%B_%Y')
    
    # Use the provided filename or generate one based on the timesheet week
    final_filename = filename
    if filename.startswith('temp_') or 'timesheet' in filename.lower():
        # Optional: you can force a naming convention here if you want
        pass

    return f'timesheet_documents/{employee_id}_{employee_name}/{month_year}/{final_filename}'

class TimesheetDocument(models.Model):
    document_id = models.AutoField(primary_key=True)
    timesheet = models.ForeignKey('Timesheet', on_delete=models.CASCADE, related_name='documents')
    file = models.FileField(upload_to=timesheet_document_path)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    description = models.CharField(max_length=255, blank=True)

    def __str__(self):
        return f"Document for {self.timesheet.employee}'s timesheet on {self.timesheet.date}"

    def filename(self):
        return os.path.basename(self.file.name)

    class Meta:
        ordering = ['-uploaded_at']

class DocumentType(models.Model):
    document_type_id = models.AutoField(primary_key=True, default=1)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE, null=True)
    type_name = models.CharField(max_length=50, default='')
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.employee} - {self.type_name}" 

    class Meta:
        verbose_name = 'Document Type'
        verbose_name_plural = 'Document Types'

def employee_document_path(instance, filename):
    # Use the business Employee ID, not the DB PK
    employee = instance.employee
    employee_id = employee.employee_id  # or whatever your field is called
    employee_name = f"{employee.first_name}_{employee.last_name}".replace(' ', '_')
    return f'employee_documents/{employee_id}_{employee_name}/{filename}'

class Document(models.Model):
    document_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE, related_name='documents', null=True, blank=True)
    document_type = models.CharField(max_length=100)
    file_path = models.FileField(upload_to=employee_document_path, max_length=500)
    description = models.TextField(blank=True, null=True)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.employee} - {self.document_type}" if self.employee else f"Document {self.document_id}"

    class Meta:
        ordering = ['-insert_date_time']

class EmployeeDocument(models.Model):
    document_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE, related_name='employee_documents')
    document_type = models.CharField(max_length=100)
    file_path = models.FileField(upload_to=employee_document_path, max_length=500)
    description = models.TextField(blank=True, null=True)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.employee} - {self.document_type}"

    class Meta:
        ordering = ['-insert_date_time']

class Note(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='note_set')
    content = models.CharField(max_length=500, help_text='Note content')
    communication_type = models.CharField(
        max_length=20,
        choices=[
            ('oral', 'Oral'),
            ('email', 'Email'),
            ('social_media', 'Social Media')
        ]
    )
    created_by = models.CharField(max_length=100)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def clean(self):
        if not self.employee_id:
            return None
            
        existing_note = Note.objects.filter(
            employee=self.employee,
            content=self.content,
            communication_type=self.communication_type
        ).exclude(pk=self.pk).first()
        
        if existing_note:
            return "details already exists"
        return None

    def save(self, *args, **kwargs):
        result = self.clean()
        if result:
            return result
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.get_communication_type_display()} - {self.content[:50]}"

class Performance(models.Model):
    performance_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    review_date = models.DateField()
    rating = models.DecimalField(max_digits=3, decimal_places=2)
    feedback = models.TextField()
    reviewer = models.CharField(max_length=100)
    improvement_plan = models.TextField()
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.employee} - {self.review_date} (Rating: {self.rating})" 

class EmployeeFamily(models.Model):
    family_id = models.AutoField(primary_key=True)  # Add explicit primary key
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    member_name = models.CharField(max_length=100)
    relationship = models.CharField(max_length=50)
    contact = models.CharField(max_length=20, blank=True, null=True)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.member_name} ({self.relationship})"

    def clean(self):
        if hasattr(self, 'employee') and self.employee_id:
            existing = EmployeeFamily.objects.filter(
                employee=self.employee,
                member_name__iexact=self.member_name,
                relationship__iexact=self.relationship
            ).exclude(pk=self.family_id)  # Use family_id instead of pk
            
            if existing.exists():
                raise ValidationError(f"Family member '{self.member_name}' with relationship '{self.relationship}' already exists.")

class EmployeeEmergency(models.Model):
    emergency_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    contact_name = models.CharField(max_length=100)
    relationship = models.CharField(max_length=50)
    contact_number = models.CharField(
        max_length=10,
        validators=[
            RegexValidator(
                regex=r'^\d{10}$',
                message='Contact number must be exactly 10 digits',
                code='invalid_phone'
            )
        ]
    )
    email = models.EmailField(blank=True, null=True)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def clean(self):
        if self.contact_number:
            # Remove any spaces or special characters
            cleaned_number = ''.join(filter(str.isdigit, self.contact_number))
            if not cleaned_number.isdigit():
                raise ValidationError({'contact_number': 'Contact number must contain only digits'})
            if len(cleaned_number) != 10:
                raise ValidationError({'contact_number': 'Contact number must be exactly 10 digits'})
            self.contact_number = cleaned_number

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.contact_name} ({self.relationship})"

class EmployeeBankDetails(models.Model):
    COUNTRY_CHOICES = [
        ('IN', 'India'),
        ('US', 'United States'),
        ('UK', 'United Kingdom'),
        ('CA', 'Canada'),
        ('AU', 'Australia'),
        ('DE', 'Germany'),
        ('FR', 'France'),
        ('IT', 'Italy'),
        ('ES', 'Spain'),
        ('SG', 'Singapore'),
        ('AE', 'United Arab Emirates'),
        ('ZA', 'South Africa'),
        ('BR', 'Brazil'),
        ('JP', 'Japan'),
        ('CN', 'China'),
        ('RU', 'Russia'),
        ('MX', 'Mexico'),
        ('NL', 'Netherlands'),
        ('SE', 'Sweden'),
        ('CH', 'Switzerland'),
        ('IE', 'Ireland'),
        ('NZ', 'New Zealand'),
        ('BE', 'Belgium'),
        ('NO', 'Norway'),
        ('FI', 'Finland'),
        ('DK', 'Denmark'),
        ('AT', 'Austria'),
        ('PL', 'Poland'),
        ('PT', 'Portugal'),
        ('MY', 'Malaysia'),
        ('TH', 'Thailand'),
        ('ID', 'Indonesia'),
        ('PH', 'Philippines'),
        ('SA', 'Saudi Arabia'),
        ('TR', 'Turkey'),
        ('KR', 'South Korea'),
        ('HK', 'Hong Kong'),
        ('AR', 'Argentina'),
        ('CL', 'Chile'),
        ('CO', 'Colombia'),
        ('EG', 'Egypt'),
        ('NG', 'Nigeria'),
        ('KE', 'Kenya'),
        ('GH', 'Ghana'),
        ('PK', 'Pakistan'),
        ('BD', 'Bangladesh'),
        ('LK', 'Sri Lanka'),
        ('VN', 'Vietnam'),
        ('UA', 'Ukraine'),
        ('CZ', 'Czech Republic'),
        ('HU', 'Hungary'),
        ('RO', 'Romania'),
        ('GR', 'Greece'),
        ('IL', 'Israel'),
        ('QA', 'Qatar'),
        ('KW', 'Kuwait'),
        ('OM', 'Oman'),
        ('BH', 'Bahrain'),
        ('LU', 'Luxembourg'),
        ('SK', 'Slovakia'),
        ('SI', 'Slovenia'),
        ('HR', 'Croatia'),
        ('BG', 'Bulgaria'),
        ('EE', 'Estonia'),
        ('LT', 'Lithuania'),
        ('LV', 'Latvia'),
        ('CY', 'Cyprus'),
        ('IS', 'Iceland'),
        ('MT', 'Malta'),
        ('MC', 'Monaco'),
        ('LI', 'Liechtenstein'),
        ('SM', 'San Marino'),
        ('VA', 'Vatican City'),
    ]
    
    ACCOUNT_TYPE_CHOICES = [
        ('savings', 'Savings'),
        ('checking', 'Checking'),
        ('current', 'Current'),
    ]
    
    bank_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    account_holder_name = models.TextField(blank=True, null=True, help_text='Name of the account holder')
    country = models.CharField(max_length=2, choices=COUNTRY_CHOICES, default='IN')
    bank_name = models.CharField(max_length=100)
    account_type = models.CharField(max_length=10, choices=ACCOUNT_TYPE_CHOICES)
    account_number = models.CharField(max_length=50)
    
    branch_address = models.TextField(blank=True, null=True, help_text='Branch address of the bank')
    
    # Country-specific fields
    ifsc_code = models.CharField(max_length=50, blank=True, null=True, 
        help_text='Required for Indian bank accounts'
    )
    routing_number = models.CharField(max_length=50, blank=True, null=True,
        help_text='Required for US bank accounts'
    )
    iban = models.CharField(max_length=50, blank=True, null=True,
        help_text='Required for UK/European bank accounts'
    )
    swift_code = models.CharField(max_length=50, blank=True, null=True,
        help_text='Optional SWIFT/BIC code'
    )
    
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def clean(self):
        super().clean()
        
        # Validate country-specific required fields
        if self.country == 'IN' and not self.ifsc_code:
            raise ValidationError({'ifsc_code': 'IFSC code is required for Indian bank accounts'})
        elif self.country == 'US' and not self.routing_number:
            raise ValidationError({'routing_number': 'Routing number is required for US bank accounts'})
        elif self.country in ['UK'] and not self.iban:
            raise ValidationError({'iban': 'IBAN is required for UK/European bank accounts'})

    def __str__(self):
        return f"{self.employee.full_name} - {self.bank_name} ({self.country})"

    class Meta:
        verbose_name = 'Bank Detail'
        verbose_name_plural = 'Bank Details'

class InsurancePremium(models.Model):
    """
    Model to store employee insurance premium details
    """
    insurance_id = models.AutoField(primary_key=True)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    health_card_id = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        help_text='Health Card ID or Policy Number'
    )
    premium_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
        help_text='Premium Amount per Year'
    )
    premium_start_date = models.DateField(
        blank=True,
        null=True,
        help_text='Start date of the insurance premium'
    )
    premium_end_date = models.DateField(
        blank=True,
        null=True,
        help_text='End date of the insurance premium'
    )
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def clean(self):
        super().clean()
        # Validate that end date is after start date
        if self.premium_start_date and self.premium_end_date:
            if self.premium_end_date <= self.premium_start_date:
                raise ValidationError({
                    'premium_end_date': 'Premium end date must be after the start date.'
                })

    def __str__(self):
        return f"{self.employee.first_name} {self.employee.last_name} - {self.health_card_id}"

    class Meta:
        verbose_name = 'Insurance Premium'
        verbose_name_plural = 'Insurance Premiums'
        ordering = ['-premium_start_date']

class Company(models.Model):
    company_name = models.CharField(max_length=100)
    location = models.TextField(blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    linkedin_url = models.URLField(blank=True, null=True)  # LinkedIn URL field
    website_url = models.URLField(blank=True, null=True)  # Website URL field
    
    BILLING_TYPE_CHOICES = [
        ('percentage', 'Percentage'),
        ('rate_card', 'Rate Card')
    ]
    billing_type = models.CharField(max_length=20, choices=BILLING_TYPE_CHOICES, default='percentage')
    payroll_fee_percentage = models.DecimalField("Payroll Fee %", max_digits=5, decimal_places=2, default=9.00, null=True, blank=True)

    def save(self, *args, **kwargs):
        if self.payroll_fee_percentage is None:
            self.payroll_fee_percentage = Decimal('0.00')
        super().save(*args, **kwargs)
    
    is_internal_company = models.BooleanField(default=False, help_text="Check if this is our own organization")
    cin_number = models.CharField("CIN Number", max_length=50, blank=True, null=True)
    pan_number = models.CharField("PAN Number", max_length=20, blank=True, null=True)
    added_by = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True, related_name='companies_added')
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)
    doc_upload_for_leave = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = "Companies"

    def __str__(self):
        return self.company_name

class CompanyContact(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='contacts')
    contact_person = models.CharField(max_length=100)
    contact_email = models.EmailField()
    contact_phone = models.CharField(max_length=20)
    is_primary = models.BooleanField(default=False)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if self.is_primary:
            # Set all other contacts of this company to non-primary
            CompanyContact.objects.filter(company=self.company).update(is_primary=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.contact_person} - {self.company.company_name}" 

class ProjectContact(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    contact_person = models.CharField(max_length=100)
    contact_email = models.EmailField()
    contact_phone = models.CharField(max_length=20)
    is_primary = models.BooleanField(default=False)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Project Contact'
        verbose_name_plural = 'Project Contacts'

    def save(self, *args, **kwargs):
        if self.is_primary:
            # Set all other contacts of this project to non-primary
            ProjectContact.objects.filter(project=self.project).update(is_primary=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.contact_person} - {self.project.project_name}"

class W4(models.Model):
    FILING_STATUS_CHOICES = [
        ('single', 'Single'),
        ('married_filing_jointly', 'Married Filing Jointly'),
        ('married_filing_separately', 'Married Filing Separately'),
        ('head_of_household', 'Head of Household')
    ]

    employee = models.ForeignKey('Employee', on_delete=models.CASCADE)
    filing_status = models.CharField(max_length=25, choices=FILING_STATUS_CHOICES)
    multiple_jobs = models.BooleanField(default=False, verbose_name='Multiple Jobs or Spouse Works')
    dependents_count = models.IntegerField(default=0, verbose_name='Number of Dependents')
    other_income = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name='Other Income (not from jobs)')
    deductions = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name='Deductions')
    total_allowances = models.IntegerField(default=0, verbose_name='Total Allowances')
    additional_withholding = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name='Additional Withholding')
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"W4 for {self.employee.full_name}"

    class Meta:
        verbose_name = 'W4'
        verbose_name_plural = 'W4s' 

def company_document_path(instance, filename):
    # Create folder structure: company_documents/companyname/filename (ID removed)
    company_name = instance.company.company_name.replace(' ', '_') if instance.company.company_name else 'unknown_company'
    return f'company_documents/{company_name}/{filename}'

class CompanyDocument(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='documents')
    document = models.FileField(upload_to=company_document_path, blank=True, null=True, max_length=512)
    document_name = models.CharField(max_length=255, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True)

    def __str__(self):
        return f"{self.document_name or 'Unnamed Document'} - {self.company.company_name}"

    class Meta:
        ordering = ['-uploaded_at'] 


class CompanyLocation(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='locations')
    location_name = models.CharField(max_length=100, blank=True, default='', help_text="e.g. Hyderabad HQ, Bengaluru Office")
    address = models.TextField()
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    state_code = models.CharField(max_length=10, help_text="e.g. 36 for Telangana, 29 for Karnataka")
    gstin = models.CharField("GSTIN", max_length=20, blank=True, null=True)
    is_primary = models.BooleanField(default=False)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if self.is_primary:
            CompanyLocation.objects.filter(company=self.company).update(is_primary=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.company.company_name} - {self.location_name} ({self.state})"


class CompanyBankAccount(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='bank_accounts')
    bank_name = models.CharField(max_length=100, help_text="e.g. ICICI BANK LTD")
    account_number = models.CharField(max_length=50)
    ifsc_code = models.CharField("IFSC Code", max_length=20)
    branch_name = models.CharField(max_length=150)
    is_default = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        if self.is_default:
            CompanyBankAccount.objects.filter(company=self.company).update(is_default=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.bank_name} - {self.account_number} ({self.company.company_name})"


def company_signature_path(instance, filename):
    company_name = instance.company.company_name.replace(' ', '_') if instance.company else 'company'
    return f'company_signatures/{company_name}/{filename}'


class CompanySignatory(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='signatories')
    name = models.CharField(max_length=100, help_text="e.g. R N HARI BABU")
    designation = models.CharField(max_length=100, help_text="e.g. Manager - Operations")
    signature_image = models.ImageField(upload_to=company_signature_path, blank=True, null=True)
    is_default = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        if self.is_default:
            CompanySignatory.objects.filter(company=self.company).update(is_default=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.designation}) - {self.company.company_name}"


class ServiceCatalog(models.Model):
    service_name = models.CharField(max_length=150, help_text="e.g. Monthly Payroll Fee, Contract Staffing Services")
    sac_code = models.CharField("SAC Code", max_length=10, help_text="6-digit SAC Code, e.g. 998513")
    default_tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=18.00)
    description = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"{self.service_name} (SAC: {self.sac_code})"


class CompanyBillingService(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='billing_services')
    service = models.ForeignKey(ServiceCatalog, on_delete=models.CASCADE)
    billing_type = models.CharField(max_length=20, choices=Company.BILLING_TYPE_CHOICES, default='percentage')
    payroll_fee_percentage = models.DecimalField("Payroll Fee %", max_digits=5, decimal_places=2, default=9.00, null=True, blank=True)

    def save(self, *args, **kwargs):
        if self.payroll_fee_percentage is None:
            self.payroll_fee_percentage = Decimal('0.00')
        super().save(*args, **kwargs)
    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.company.company_name} - {self.service.service_name}"


class TaxInvoice(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('generated', 'Generated'),
        ('sent', 'Sent'),
        ('paid', 'Paid'),
        ('cancelled', 'Cancelled'),
    ]

    invoice_number = models.CharField(max_length=50, unique=True)
    period_of_invoice = models.CharField(max_length=50, blank=True, default='', help_text="e.g. August 2026")
    invoice_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)

    # Companies & Locations
    supplier_company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='tax_invoices_issued')
    supplier_location = models.ForeignKey(CompanyLocation, on_delete=models.CASCADE, related_name='tax_invoices_issued_from')
    recipient_company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='tax_invoices_received')
    recipient_location = models.ForeignKey(CompanyLocation, on_delete=models.CASCADE, related_name='tax_invoices_received_at')

    place_of_supply = models.CharField(max_length=100)
    bank_account = models.ForeignKey(CompanyBankAccount, on_delete=models.SET_NULL, null=True, blank=True)
    signatory = models.ForeignKey(CompanySignatory, on_delete=models.SET_NULL, null=True, blank=True)
    reverse_charge = models.BooleanField("Whether subject to reverse charge", default=False)

    # Totals
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    total_cgst = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    total_sgst = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    total_igst = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    amount_in_words = models.CharField(max_length=255, blank=True, null=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    pdf_file = models.FileField(upload_to='tax_invoices/', blank=True, null=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True, blank=True)

    insert_date_time = models.DateTimeField(auto_now_add=True)
    update_date_time = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-invoice_date', '-id']

    @property
    def is_sourcing_only(self):
        items = list(self.line_items.all())
        if not items:
            return False
        return all(item.is_sourcing for item in items)

    @property
    def round_off(self):
        from decimal import Decimal
        raw = (self.subtotal or Decimal('0')) + (self.total_cgst or Decimal('0')) + (self.total_sgst or Decimal('0')) + (self.total_igst or Decimal('0'))
        return (self.total_amount or Decimal('0')) - raw

    def __str__(self):
        return f"Tax Invoice {self.invoice_number} - {self.recipient_company.company_name}"


class TaxInvoiceLineItem(models.Model):
    invoice = models.ForeignKey(TaxInvoice, on_delete=models.CASCADE, related_name='line_items')
    service = models.ForeignKey(ServiceCatalog, on_delete=models.SET_NULL, null=True, blank=True)
    description = models.CharField(max_length=255)
    sac_code = models.CharField("SAC Code", max_length=10)

    candidate_name = models.CharField(max_length=100, blank=True, null=True)
    designation = models.CharField(max_length=100, blank=True, null=True)
    date_of_joining = models.DateField(null=True, blank=True)
    days_worked = models.IntegerField(default=31)
    
    # Billing fields
    billing_type = models.CharField(max_length=20, default='percentage')
    monthly_ctc = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    payroll_fee_rate = models.DecimalField("Payroll Fee %", max_digits=5, decimal_places=2, default=9.00)
    
    # Rate Card specific fields
    rate_per_hour = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    hours_worked = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)


    fee_amount = models.DecimalField("Taxable Value", max_digits=12, decimal_places=2, default=0.00)
    tax_rate = models.DecimalField("GST Rate %", max_digits=5, decimal_places=2, default=18.00)
    cgst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    sgst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    igst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)

    @property
    def is_sourcing(self):
        name = ""
        if self.service_id:
            name = getattr(self.service, "service_name", "") or ""
        name = (name or self.description or "").lower()
        designation = (self.designation or "").lower()
        return "sourcing" in name or "ft candidate" in designation

    def __str__(self):
        return f"{self.invoice.invoice_number} - {self.description} ({self.candidate_name or ''})" 

class History(models.Model):
    ACTION_CHOICES = [
        ('login', 'Login'),
        ('logout', 'Logout'),
        ('create', 'Create'),
        ('update', 'Update'),
        ('delete', 'Delete')
    ]
    
    date_time = models.DateTimeField(auto_now_add=True)
    tab = models.CharField(max_length=100)
    table_name = models.CharField(max_length=100, default='')  # Changed from table to table_name
    action = models.CharField(max_length=20, choices=ACTION_CHOICES, default='update')
    record_id = models.CharField(max_length=50)
    record_name = models.CharField(max_length=255, blank=True, null=True)
    field = models.CharField(max_length=100)
    old_value = models.TextField(null=True, blank=True)
    new_value = models.TextField(null=True, blank=True)
    updated_by = models.EmailField()

    class Meta:
        ordering = ['-date_time']
        verbose_name_plural = 'Histories'

    def __str__(self):
        return f"{self.date_time} - {self.action} - {self.table_name}"

    def save(self, *args, **kwargs):
        if not self.table_name:
            self.table_name = self.tab
        super().save(*args, **kwargs) 


# =====================
# Salary & Payslip Models
# =====================
from decimal import Decimal
from django.utils.translation import gettext_lazy as _

class Payslip(models.Model):
    """
    Stores a monthly payslip for an employee, with salary breakdown and PDF export support.
    """
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE, related_name='payslips')
    month = models.PositiveSmallIntegerField(choices=[(i, _(f"{i:02d}")) for i in range(1, 13)])
    year = models.PositiveSmallIntegerField()
    basic_salary = models.DecimalField(max_digits=12, decimal_places=2)
    payroll_days = models.FloatField(default=0.0, null=True, blank=True, verbose_name="Days worked")
    leaves = models.FloatField(default=0.0, null=True, blank=True, verbose_name="LWP")
    hra = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    travel_allowance = models.DecimalField(max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    medical = models.DecimalField(max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    other_allowances = models.DecimalField(max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    
    # Store full-month (standard CTC) components to ensure view remains frozen
    full_basic = models.DecimalField(max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    full_hra = models.DecimalField(max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    full_travel = models.DecimalField(max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    full_medical = models.DecimalField(max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    full_other = models.DecimalField(max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    
    allowances = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    esi = models.DecimalField("ESIC", max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    health_insurance = models.DecimalField("Health Insurance", max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    pf = models.DecimalField("Provident Fund", max_digits=12, decimal_places=2, default=0)
    pt = models.DecimalField("Professional Tax", max_digits=12, decimal_places=2, default=0)
    tds = models.DecimalField("TDS", max_digits=12, decimal_places=2, default=0)
    deductions = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    advance = models.DecimalField("Salary Advance", max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    additional_pay = models.DecimalField(max_digits=12, decimal_places=2, default=0, null=True, blank=True, db_column='additional_pay')
    relieving_date = models.DateField(null=True, blank=True, help_text="Employee's relieving date for this payslip period")
    net_salary = models.DecimalField(max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    pdf_file = models.FileField(upload_to='payslips/', blank=True, null=True)

    class Meta:
        unique_together = ('employee', 'month', 'year')
        ordering = ['-year', '-month']
        verbose_name = 'Payslip'
        verbose_name_plural = 'Payslips'

    def __str__(self):
        return f"{self.employee.first_name} {self.employee.last_name} - {self.month:02d}/{self.year}"

    slip_number = models.CharField(max_length=20, unique=True, blank=True, null=True)

    def __str__(self):
        return f"{self.employee.first_name} {self.employee.last_name} - {self.month:02d}/{self.year}"

    def calculate_net_salary(self):
        from decimal import Decimal
        gross_salary = (
            Decimal(str(self.basic_salary or 0))
            + Decimal(str(self.hra or 0))
            + Decimal(str(self.travel_allowance or 0))
            + Decimal(str(self.medical or 0))
            + Decimal(str(self.other_allowances or 0))
            + Decimal(str(self.additional_pay or 0))
        )
        total_deductions = (
            Decimal(str(self.pf or 0))
            + Decimal(str(self.pt or 0))
            + Decimal(str(self.esi or 0))
            + Decimal(str(self.health_insurance or 0))
            + Decimal(str(self.tds or 0))
            + Decimal(str(self.deductions or 0))
            + Decimal(str(self.advance or 0))
        )
        net_val = gross_salary - total_deductions
        
        # Round half up: if decimal part >= 0.50, round up to next integer (e.g., 121222.5 -> 121223). Else round down.
        from decimal import ROUND_HALF_UP
        return net_val.quantize(Decimal('1'), rounding=ROUND_HALF_UP)

    def save(self, *args, **kwargs):
        # Check if employee ID starts with CONS- and set PF, PT to 0 and TDS to 10%
        if self.employee and self.employee.employee_id.startswith('CONS-'):
            self.pf = Decimal('0')
            self.pt = Decimal('0')
            self.esi = Decimal('0')
            # 10% TDS from the monthly salary for consultants - only if not already set (respect manual override)
            if self.tds is None:
                monthly_gross = (
                    Decimal(str(self.basic_salary or 0))
                    + Decimal(str(self.hra or 0))
                    + Decimal(str(self.travel_allowance or 0))
                    + Decimal(str(self.medical or 0))
                    + Decimal(str(self.other_allowances or 0))
                )
                self.tds = ((monthly_gross - Decimal(str(self.deductions or 0))) * Decimal('0.10')).quantize(Decimal('0.01'))
        
        # Always calculate net salary to keep it in sync with components
        self.net_salary = self.calculate_net_salary()
            
        # First save to ensure we have a PK and created_at
        is_new = self.pk is None
        super().save(*args, **kwargs)
        
        # Generate slip_number if not present
        if not self.slip_number:
            import hashlib
            # Use primary key and creation time for uniqueness
            # Note: created_at might be None on first save if manual, but auto_now_add sets it on save
            # We fetch from self.created_at which should be populated after super().save()
            unique_str = f"PAYSLIP-{self.pk}-{self.created_at}"
            hash_object = hashlib.sha1(unique_str.encode())
            hex_dig = hash_object.hexdigest().upper()
            # Format: XXXX-XXXX-XXXX
            self.slip_number = f"{hex_dig[:4]}-{hex_dig[4:8]}-{hex_dig[8:12]}"
            # Save again, updating only the slip_number
            super().save(update_fields=['slip_number'])

class PayslipItem(models.Model):
    """
    Stores individual line items for a payslip (for extensibility: e.g., multiple allowances/deductions).
    """
    payslip = models.ForeignKey(Payslip, on_delete=models.CASCADE, related_name='items')
    ITEM_TYPE_CHOICES = [
        ('earning', 'Earning'),
        ('deduction', 'Deduction'),
    ]
    item_type = models.CharField(max_length=10, choices=ITEM_TYPE_CHOICES)
    name = models.CharField(max_length=100)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    salary_advance = models.ForeignKey('SalaryAdvance', on_delete=models.SET_NULL, null=True, blank=True, related_name='payslip_items')
    
    def __str__(self):
        return f"{self.payslip} - {self.name} ({self.item_type})"



class SalaryAdvance(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('recovered', 'Fully Recovered')
    ]

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='salary_advances')
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    request_date = models.DateField(default=timezone.now)
    reason = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    
    # Recovery Tracking
    deduction_per_month = models.DecimalField(max_digits=10, decimal_places=2, help_text="Amount to deduct per payslip")
    amount_recovered = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    
    approved_by = models.ForeignKey(Employee, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_advances')
    approval_date = models.DateTimeField(null=True, blank=True)

    @property
    def remaining_balance(self):
        return self.amount - self.amount_recovered

    def __str__(self):
        return f"{self.employee} - {self.amount} ({self.status})"

class EmploymentDetails(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='employment_details')
    previous_company = models.CharField(max_length=100)
    designation = models.CharField(max_length=150, blank=True, null=True)
    description = models.TextField(blank=True)
    start_month = models.CharField(max_length=7, help_text='Format: YYYY-MM', null=True, blank=True)
    end_month = models.CharField(max_length=7, help_text='Format: YYYY-MM', null=True, blank=True)

    def __str__(self):
        return f"{self.previous_company} ({self.designation})"

class Holiday(models.Model):
    date = models.DateField(unique=True)
    occasion = models.CharField(max_length=100)
    is_optional = models.BooleanField(default=False)
    
    def __str__(self):
        return f"{self.date} - {self.occasion}"
        
    @property
    def formatted_date(self):
        """Returns date in format: 01 Jan, 2026 (Thu)"""
        if not self.date:
            return ""
        
        # Robust handling: If date is already a string (common in some envs), try to parse it
        if isinstance(self.date, str):
            try:
                from datetime import datetime
                # Assuming format YYYY-MM-DD from database
                d = datetime.strptime(self.date, '%Y-%m-%d')
                return d.strftime('%d %b, %Y (%a)')
            except ValueError:
                # If format doesn't match, return as is (better than crashing)
                return self.date
                
        # If it's a legitimate date object
        return self.date.strftime('%d %b, %Y (%a)')

    @property
    def short_date(self):
        """Returns date in format: Mar 12"""
        if not self.date:
            return ""
        
        if isinstance(self.date, str):
            try:
                from datetime import datetime
                d = datetime.strptime(self.date, '%Y-%m-%d')
                # 'b' gives Mar, 'd' gives 12 (0-padded if < 10, wait, %d gives 01-31, but Django's |date:"M d" gives "Mar 12". Django does not zero pad single digit days in 'd' filter? Wait, Django 'd' zero-pads day: "12". It's fine.)
                # wait, let me use '%b %d' which zero-pads day.
                return d.strftime('%b %d')
            except ValueError:
                return self.date
                
        return self.date.strftime('%b %d')
    
    @property
    def is_past(self):
        """Returns True if the holiday date is in the past"""
        from datetime import date, datetime
        
        if not self.date:
            return False
            
        # Handle string dates
        if isinstance(self.date, str):
            try:
                d = datetime.strptime(self.date, '%Y-%m-%d').date()
                return d < date.today()
            except ValueError:
                return False
        
        # Handle date objects
        return self.date < date.today()
    
    class Meta:
        ordering = ['date']
        verbose_name_plural = 'Holidays'

class LeaveBalance(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='leave_balances')
    year = models.IntegerField()
    total_leaves = models.FloatField(default=12.0)
    leaves_taken = models.FloatField(default=0.0)
    
    class Meta:
        unique_together = ('employee', 'year')

    def __str__(self):
        return f"{self.employee.full_name} - {self.year}"
        
    @property
    def leaves_remaining(self):
        return self.total_leaves - self.leaves_taken

class CompOffBalance(models.Model):
    employee = models.OneToOneField(Employee, on_delete=models.CASCADE, related_name='comp_off_balance')
    total_earned = models.FloatField(default=0.0)
    used = models.FloatField(default=0.0)
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.employee.full_name} - Comp-Off"

    @property
    def remaining(self):
        return max(0.0, self.total_earned - self.used)

class LeaveApplication(models.Model):
    LEAVE_TYPE_CHOICES = [
        ('casual', 'Casual Leave'),
        ('sick', 'Sick Leave'),
        ('comp_off', 'Comp-Off'),
        ('other', 'Other'),
    ]
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('cancel_requested', 'Cancel Requested'),
        ('cancelled', 'Cancelled'),
    ]
    
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='leave_applications')
    start_date = models.DateField()
    end_date = models.DateField()
    leave_type = models.CharField(max_length=20, choices=LEAVE_TYPE_CHOICES)
    reason = models.TextField()
    cancellation_reason = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    admin_comment = models.TextField(blank=True, null=True)
    leave_category = models.CharField(
        max_length=20, 
        choices=[('paid', 'Paid Leave'), ('lop', 'LOP')], 
        blank=True, 
        null=True
    )
    paid_days = models.FloatField(default=0.0)
    lop_days = models.FloatField(default=0.0)
    comp_off_days_used = models.FloatField(default=0.0)  # Track comp-off days used in hybrid approval
    is_half_day = models.BooleanField(default=False)
    half_day_date = models.DateField(blank=True, null=True)
    medical_certificate = models.FileField(upload_to='leave_medical_certs/', blank=True, null=True)
    document = models.FileField(upload_to='leave_documents/', blank=True, null=True)
    is_sandwich_applied = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.employee.full_name} - {self.start_date} to {self.end_date}"

    @property
    def total_days(self):
        if not self.start_date or not self.end_date:
            return 0
        from .leave_utils import get_holiday_dates
        holidays = get_holiday_dates(self.start_date.year)
        if self.start_date.year != self.end_date.year:
            holidays.update(get_holiday_dates(self.end_date.year))

        half_day_target = None
        if self.is_half_day:
            half_day_target = self.half_day_date or self.start_date
        
        from datetime import timedelta
        days_count = 0
        curr = self.start_date
        while curr <= self.end_date:
            if self.is_sandwich_applied:
                # Sandwich rule applied: Count only working days (exclude weekends/holidays)
                if curr.weekday() < 5:  # Mon-Fri
                    if curr not in holidays:
                        days_count += 1
            else:
                # No sandwich rule: Count all calendar days
                days_count += 1
            curr += timedelta(days=1)

        if half_day_target and self.start_date <= half_day_target <= self.end_date:
            half_day_is_counted = True
            if self.is_sandwich_applied:
                half_day_is_counted = half_day_target.weekday() < 5 and half_day_target not in holidays
            if half_day_is_counted:
                days_count -= 0.5
                if days_count < 0:
                    days_count = 0
            
        return float(days_count)

    @property
    def charged_days(self):
        return float((self.paid_days or 0) + (self.lop_days or 0) + (self.comp_off_days_used or 0))

    @property
    def is_sandwich_leave(self):
        """
        Check if this leave application is a sandwich leave.
        Detects both:
        1. Internal sandwich: weekends/holidays between working days within THIS application
        2. Split sandwich: another leave on the other side of a weekend/holiday (separate applications)
        """
        if not self.start_date or not self.end_date:
            return False
            
        from .leave_utils import is_holiday_or_weekend, is_split_sandwich
        from datetime import timedelta
        
        # 1. Check internal sandwich (within this single application)
        has_gap = False
        has_before = False
        has_after = False
        
        curr = self.start_date
        while curr <= self.end_date:
            if is_holiday_or_weekend(curr):
                has_gap = True
                # Check before
                check = self.start_date
                while check < curr:
                    if not is_holiday_or_weekend(check):
                        has_before = True
                        break
                    check += timedelta(days=1)
                # Check after
                check = curr + timedelta(days=1)
                while check <= self.end_date:
                    if not is_holiday_or_weekend(check):
                        has_after = True
                        break
                    check += timedelta(days=1)
                break
            curr += timedelta(days=1)
        
        if has_gap and has_before and has_after:
            return True
        
        # 2. Check split sandwich (separate applications bridging a weekend/holiday)
        is_split, _, _, _ = is_split_sandwich(self.employee, self.start_date, self.end_date, current_leave=self)
        return is_split

    def get_date_breakdown(self):
        """
        Returns a string broken down by date showing which dates are Paid, LOP, or Comp-Off.
        Attributes days chronologically based on paid_days, lop_days, and comp_off_days_used.
        """
        from datetime import timedelta
        if not self.start_date or not self.end_date:
            return "N/A"
        
        # Pure Comp-Off leave type
        if self.leave_type == 'comp_off':
            return "Comp-Off"

        # If it's a simple case (not mixed), return the value
        if self.leave_category == 'lop':
            return "LOP"
        if self.leave_category != 'mixed' and self.leave_category:
            return self.leave_category.title()
        
        # Calculate working days
        from .leave_utils import get_holiday_dates
        holidays = get_holiday_dates(self.start_date.year)
        if self.start_date.year != self.end_date.year:
            holidays.update(get_holiday_dates(self.end_date.year))

        half_day_target = None
        if self.is_half_day:
            half_day_target = self.half_day_date or self.start_date

        working_days = []
        curr = self.start_date
        while curr <= self.end_date:
            if self.is_sandwich_applied:
                # Sandwich rule: only working days contribute to breakdown
                if curr.weekday() < 5 and curr not in holidays:
                    day_val = 0.5 if (self.is_half_day and curr == half_day_target) else 1.0
                    working_days.append((curr, day_val))
            else:
                # No sandwich rule: all calendar days contribute
                day_val = 0.5 if (self.is_half_day and curr == half_day_target) else 1.0
                working_days.append((curr, day_val))
            curr += timedelta(days=1)

        if not working_days:
            return (self.leave_category or '').title()

        comp_pool = float(self.comp_off_days_used or 0)
        paid_pool = float(self.paid_days or 0)
        lop_pool = float(self.lop_days or 0)
        
        breakdown_parts = []
        for d, val in working_days:
            day_label = ""
            if comp_pool >= val:
                day_label = "Comp-Off"
                comp_pool -= val
            elif paid_pool >= val:
                day_label = "Paid"
                paid_pool -= val
            elif lop_pool >= val:
                day_label = "LOP"
                lop_pool -= val
            else:
                if comp_pool > 0:
                    day_label = f"Comp/Paid ({comp_pool}/{val-comp_pool})"
                    comp_pool = 0
                elif paid_pool > 0:
                    day_label = f"Paid/LOP ({paid_pool}/{val-paid_pool})"
                    paid_pool = 0
                else:
                    day_label = "LOP"
            
            if val == 0.5:
                day_label += " (0.5)"
            breakdown_parts.append(f"{d.strftime('%b %d')}: {day_label}")

        return ", ".join(breakdown_parts)

    def excluded_days(self):
        """
        Returns a list of dates excluded from leave calculation (weekends/holidays) unless sandwich rule is applied.
        """
        if not self.start_date or not self.end_date:
            return []
        from .leave_utils import get_holiday_dates
        holidays = get_holiday_dates(self.start_date.year)
        if self.start_date.year != self.end_date.year:
            holidays.update(get_holiday_dates(self.end_date.year))
        from datetime import timedelta
        excluded = []
        curr = self.start_date
        while curr <= self.end_date:
            if self.is_sandwich_applied:
                # Sandwich rule applied: weekends/holidays are excluded from the count
                if curr.weekday() >= 5 or curr in holidays:  # Sat/Sun or holiday
                    excluded.append(curr)
            curr += timedelta(days=1)
        return excluded

    class Meta:
        permissions = [
            ("can_approve_leaves", "Can approve leave applications"),
        ]

# Utility function to process employee document folders
import os

def process_employee_document_folders(base_path):
    """
    Process folders in the given base_path, extracting employee ID and name.
    """
    for folder in os.listdir(base_path):
        folder_path = os.path.join(base_path, folder)
        if os.path.isdir(folder_path):
            parts = folder.split('_', 1)
            if len(parts) == 2:
                emp_id, emp_name = parts
                emp_name = emp_name.replace('_', ' ')
                print(f"Employee ID: {emp_id}, Name: {emp_name}")
            else:
                print(f"Skipping folder with unexpected format: {folder}")


class EmployeeMonthlyMarginReport(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='monthly_margin_reports')
    year = models.PositiveIntegerField()
    month = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(12)])
    start_date = models.DateField()
    end_date = models.DateField()
    report_data = models.JSONField(default=dict, blank=True)
    total_margin = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    saved_pdf_file = models.CharField(max_length=255, blank=True, default='')
    source = models.CharField(max_length=20, choices=[('auto', 'Auto'), ('manual', 'Manual')], default='auto')
    generated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('employee', 'year', 'month')
        ordering = ['-year', '-month', '-generated_at']

    def __str__(self):
        return f"{self.employee.full_name} - {self.month:02d}/{self.year}"

    @property
    def month_name(self):
        return calendar.month_name[self.month]


class CandidateOnboardingLink(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    candidate_name = models.CharField(max_length=255, blank=True, null=True)
    designation = models.CharField(max_length=255, blank=True, null=True)
    date_of_joining = models.DateField(blank=True, null=True)
    employee_id_prefix = models.CharField(max_length=50, blank=True, null=True, help_text='Prefix for auto-generated Employee ID (e.g. MLOPS, HR, DEV)')
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    
    # Progress tracking
    is_onboarding_completed = models.BooleanField(default=False)
    is_bg_consent_completed = models.BooleanField(default=False)
    is_nda_completed = models.BooleanField(default=False)
    
    # References
    employee = models.OneToOneField(Employee, on_delete=models.SET_NULL, null=True, blank=True)
    
    def __str__(self):
        return f"Unified Onboarding for {self.email}"

    @property
    def is_fully_completed(self):
        return self.is_onboarding_completed and self.is_bg_consent_completed and self.is_nda_completed


class CandidateDocument(models.Model):
    onboarding_link = models.ForeignKey(CandidateOnboardingLink, on_delete=models.CASCADE, related_name='candidate_documents')
    document_type = models.CharField(max_length=100)
    file_path = models.FileField(upload_to='candidate_documents/', max_length=500)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.document_type} for {self.onboarding_link.email}"


# =====================
# Finance MIS Models
# =====================

class ExpenseCategory(models.Model):
    """
    Categories for organizing expenses (Office Supplies, Travel, Utilities, etc.)
    """
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = 'Expense Category'
        verbose_name_plural = 'Expense Categories'


def expense_receipt_upload_path(instance, filename):
    """
    Upload path for expense receipts: finance/expenses/year/month/filename
    """
    import os
    from datetime import datetime
    now = datetime.now()
    return os.path.join('finance', 'expenses', str(now.year), f"{now.month:02d}", filename)


class Expense(models.Model):
    """
    Employee expense submissions for reimbursement
    """
    STATUS_CHOICES = [
        ('pending', 'Pending Approval'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('reimbursed', 'Reimbursed'),
        ('paid', 'Paid')
    ]

    employee = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True, blank=True, related_name='expenses')
    category = models.ForeignKey(ExpenseCategory, on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    description = models.TextField()
    expense_date = models.DateField()
    receipt = models.FileField(upload_to=expense_receipt_upload_path, blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    approved_by = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='approved_expenses')
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True, null=True)
    reimbursed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.employee.full_name} - {self.category.name} - ₹{self.amount}"

    class Meta:
        ordering = ['-expense_date', '-created_at']
        verbose_name = 'Expense'
        verbose_name_plural = 'Expenses'


class CompliancePayment(models.Model):
    """
    Government compliance payments (GST, TDS, PF, ESIC, PT, etc.)
    """
    PAYMENT_TYPE_CHOICES = [
        ('pf', 'Provident Fund'),
        ('esic', 'Employee State Insurance Corporation'),
        ('pt', 'Professional Tax'),
        ('tds', 'Tax Deducted at Source'),
        ('gst', 'Goods and Services Tax'),
        ('other', 'Other Compliance')
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        ('overdue', 'Overdue')
    ]

    payment_type = models.CharField(max_length=20, choices=PAYMENT_TYPE_CHOICES)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    due_date = models.DateField()
    month = models.PositiveSmallIntegerField(null=True, blank=True, choices=[(i, calendar.month_name[i]) for i in range(1, 13)], help_text="Applicable Month")
    year = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Applicable Year")
    payment_date = models.DateField(null=True, blank=True)
    reference_number = models.CharField(max_length=100, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    receipt = models.FileField(upload_to='finance/compliance/', blank=True, null=True)
    created_by = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.get_payment_type_display()} - ₹{self.amount} ({self.status})"

    class Meta:
        ordering = ['-due_date', '-created_at']
        verbose_name = 'Compliance Payment'
        verbose_name_plural = 'Compliance Payments'


def invoice_upload_path(instance, filename):
    """
    Upload path for invoices: finance/invoices/year/month/filename
    """
    import os
    from datetime import datetime
    now = datetime.now()
    return os.path.join('finance', 'invoices', str(now.year), f"{now.month:02d}", filename)


class Invoice(models.Model):
    """
    Client invoices for services rendered
    """
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('sent', 'Sent'),
        ('partially_paid', 'Partially Paid'),
        ('paid', 'Received'),
        ('overdue', 'Overdue'),
        ('cancelled', 'Cancelled')
    ]

    client = models.ForeignKey('Company', on_delete=models.CASCADE, related_name='invoices')
    invoice_number = models.CharField(max_length=50, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)], verbose_name="Taxable Amount")
    gst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name="GST (18%)")
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name="Total Amount (incl GST)")
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name="Paid Amount")
    description = models.TextField(blank=True, null=True)
    issue_date = models.DateField()
    due_date = models.DateField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    payment_date = models.DateField(null=True, blank=True)
    invoice_file = models.FileField(upload_to=invoice_upload_path, blank=True, null=True)
    project = models.ForeignKey('Project', on_delete=models.SET_NULL, null=True, blank=True)
    employee = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True, blank=True, related_name='manpower_invoices', help_text="Select employee if this is a manpower invoice")
    created_by = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True, related_name='created_invoices')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        try:
            client_name = self.client.company_name if self.client else "No Client"
        except ObjectDoesNotExist:
            client_name = "Unknown Client"
        return f"Invoice {self.invoice_number} - {client_name} - ₹{self.amount}"

    class Meta:
        ordering = ['-issue_date', '-created_at']
        verbose_name = 'Invoice'
        verbose_name_plural = 'Invoices'

    @property
    def is_overdue(self):
        """Check if invoice is overdue"""
        from datetime import date
        return self.status in ['sent', 'overdue'] and self.due_date < date.today()

    @property
    def balance_due(self):
        """Calculate outstanding balance"""
        from decimal import Decimal
        return Decimal(self.total_amount or 0) - Decimal(self.paid_amount or 0)

    @property
    def tax_invoice(self):
        """Lookup corresponding TaxInvoice if generated via the tax invoice system"""
        from .models import TaxInvoice
        return TaxInvoice.objects.filter(invoice_number=self.invoice_number).first()

    def save(self, *args, **kwargs):
        if self.amount is not None:
            from decimal import Decimal
            if self.total_amount is None or self.total_amount == 0:
                self.gst_amount = (self.amount * Decimal('0.18')).quantize(Decimal('0.01'))
                self.total_amount = self.amount + self.gst_amount
            elif self.gst_amount is None:
                self.gst_amount = (self.amount * Decimal('0.18')).quantize(Decimal('0.01'))
        
        if self.status == 'paid':
            if self.paid_amount is None or self.paid_amount == 0:
                self.paid_amount = self.total_amount
            if not self.payment_date:
                from django.utils import timezone
                self.payment_date = timezone.now().date()
        elif self.status == 'partially_paid':
            if not self.payment_date:
                from django.utils import timezone
                self.payment_date = timezone.now().date()
        else:
            self.payment_date = None
            self.paid_amount = 0
            
        super().save(*args, **kwargs)


class ReceivableCategory(models.Model):
    """
    Categories for organizing receivables (e.g. Sales, Service, Consulting, etc.)
    """
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = 'Receivable Category'
        verbose_name_plural = 'Receivable Categories'


def receivable_receipt_upload_path(instance, filename):
    """
    Upload path for receivable receipts: finance/receivables/year/month/filename
    """
    import os
    from datetime import datetime
    now = datetime.now()
    return os.path.join('finance', 'receivables', str(now.year), f"{now.month:02d}", filename)


class Receivable(models.Model):
    """
    Receivables record
    """
    STATUS_CHOICES = [
        ('received', 'Received')
    ]

    company = models.ForeignKey('Company', on_delete=models.CASCADE, related_name='receivables', null=True, blank=True)
    category = models.ForeignKey(ReceivableCategory, on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    description = models.TextField(blank=True, null=True)
    receivable_date = models.DateField()
    receipt = models.FileField(upload_to=receivable_receipt_upload_path, blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='received')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        comp_name = self.company.company_name if self.company else "Unknown Client"
        return f"{comp_name} - {self.category.name} - ₹{self.amount}"

    class Meta:
        ordering = ['-receivable_date', '-created_at']
        verbose_name = 'Receivable'
        verbose_name_plural = 'Receivables'


class EmployeeExitLink(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee = models.ForeignKey('Employee', on_delete=models.CASCADE, related_name='exit_links')
    last_working_day = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_exit_completed = models.BooleanField(default=False)
    exit_data = models.JSONField(default=dict, blank=True)
    signed_document = models.ForeignKey(
        'Document',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='exit_links'
    )

    def __str__(self):
        return f"Exit Link for {self.employee.email}"
from django.db.models.signals import post_delete
from django.dispatch import receiver
@receiver(post_delete, sender=PayslipItem)
def restore_salary_advance_on_delete(sender, instance, **kwargs):
    """
    Automatically restores the remaining balance on a Salary Advance 
    if its corresponding Payslip Item is deleted or the payslip is removed.
    """
    # Check if this deleted item was a salary advance recovery line
    if instance.name == 'Salary Advance Recovery' and hasattr(instance, 'salary_advance') and instance.salary_advance:
        advance = instance.salary_advance
        
        # 1. Convert values safely to float to match your field types
        recovered_amt = float(instance.amount or 0)
        current_recovered = float(advance.amount_recovered or 0)
            
        # 2. Subtract the deleted amount from recovered log
        new_recovered = max(0.0, current_recovered - recovered_amt)
        advance.amount_recovered = new_recovered
            
        # 3. If it was fully recovered, reopen the status back to approved
        if advance.status == 'recovered' and new_recovered < float(advance.amount):
            advance.status = 'approved'
            
        advance.save()



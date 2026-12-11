from django import forms
from decimal import Decimal
from django.core.exceptions import ValidationError
from .models import Employee, EmployeeImmigration, EmployeeEducation, EmployeeSkills, EmployeeExperience, EmployeePay, Project, EmployeeProject, Timesheet, DocumentType, Document, Note, Performance, EmployeeFamily, EmployeeEmergency, EmployeeBankDetails, Company, CompanyContact, ProjectContact, W4, CompanyDocument, ProjectDocument, EmploymentDetails, InsurancePremium, LeaveApplication, SalaryAdvance, CompanyLocation, CompanyBillingService
import re
from django.utils import timezone
from django.db import models
from django.forms import widgets, formset_factory, inlineformset_factory, BaseInlineFormSet
from django.contrib.auth.hashers import make_password
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth import get_user_model
import os

class CompanyForm(forms.ModelForm):
    class Meta:
        model = Company
        fields = ['company_name', 'location', 'description', 'linkedin_url', 'website_url', 'doc_upload_for_leave', 'cin_number', 'pan_number', 'is_internal_company']
        widgets = {
            'company_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter company name'
            }),
            'location': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter company location'
            }),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Enter company description'
            }),
            'linkedin_url': forms.URLInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter LinkedIn profile URL'
            }),
            'website_url': forms.URLInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter company website URL'
            }),
            'doc_upload_for_leave': forms.CheckboxInput(attrs={
                'class': 'form-check-input',
                'id': 'id_doc_upload_for_leave'
            }),
            'cin_number': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter CIN number'
            }),
            'pan_number': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter PAN number'
            }),
            'is_internal_company': forms.CheckboxInput(attrs={
                'class': 'form-check-input',
                'id': 'id_is_internal_company'
            })
        }

    def clean_company_name(self):
        company_name = self.cleaned_data.get('company_name')
        if company_name:
            exists = Company.objects.filter(company_name__iexact=company_name)
            if self.instance.pk:
                exists = exists.exclude(pk=self.instance.pk)
            if exists.exists():
                raise ValidationError('A company with this name already exists.')
        return company_name

class EmployeeForm(forms.ModelForm):
    same_as_current = forms.BooleanField(
        required=False, 
        label='Permanent address same as current address',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input', 'id': 'id_same_as_current'})
    )
    
    def clean_employee_id(self):
        employee_id = self.cleaned_data.get('employee_id')
        if employee_id:
            exists = Employee.objects.filter(employee_id=employee_id)
            if self.instance.pk:
                exists = exists.exclude(pk=self.instance.pk)
            if exists.exists():
                raise forms.ValidationError('This Employee ID already exists. Please use a different one.')
            # Allow alphanumeric characters and hyphen
            if not all(c.isalnum() or c == '-' for c in employee_id):
                raise forms.ValidationError('Employee ID must contain only letters, numbers, and hyphen (-).')
        return employee_id

    def clean_phone_number(self):
        phone = self.cleaned_data.get('phone_number')
        if not phone:
            raise forms.ValidationError('Phone number is required.')
        
        # Remove all non-digit characters except + for country code
        cleaned_phone = ''.join(c for c in phone if c.isdigit() or c == '+')
        
        # Remove leading + if present
        if cleaned_phone.startswith('+'):
            cleaned_phone = cleaned_phone[1:]
        
        # Check if the number is too short (less than 8 digits) or too long (more than 15 digits)
        if len(cleaned_phone) < 8 or len(cleaned_phone) > 15:
            raise forms.ValidationError('Phone number must be between 8 and 15 digits.')
        
        return phone  # Return original format to preserve formatting

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if not email:
            raise forms.ValidationError('Email is required.')
        if Employee.objects.filter(email=email).exclude(pk=self.instance.pk if self.instance else None).exists():
            raise forms.ValidationError('This email is already in use.')
        return email

    def clean_first_name(self):
        first_name = self.cleaned_data.get('first_name')
        if not first_name:
            raise forms.ValidationError('First name is required.')
        return first_name

    def clean_last_name(self):
        last_name = self.cleaned_data.get('last_name')
        if not last_name:
            raise forms.ValidationError('Last name is required.')
        return last_name

    def clean_designation(self):
        designation = self.cleaned_data.get('designation')
        if not designation:
            raise forms.ValidationError('Designation is required.')
        return designation

    def clean_date_of_joining(self):
        date_of_joining = self.cleaned_data.get('date_of_joining')
        if not date_of_joining:
            raise forms.ValidationError('Date of joining is required.')
        return date_of_joining

    def clean_status(self):
        status = self.cleaned_data.get('status')
        if not status:
            raise forms.ValidationError('Status is required.')
        return status
    
    def clean(self):
        cleaned_data = super().clean()
        date_of_joining = cleaned_data.get('date_of_joining')
        relieving_date = cleaned_data.get('relieving_date')
        
        if date_of_joining and relieving_date:
            if relieving_date < date_of_joining:
                self.add_error('relieving_date', 'Relieving date cannot be earlier than date of joining.')
        
        return cleaned_data

    class Meta:
        model = Employee
        fields = ['employee_id', 'first_name', 'last_name', 'phone_number', 'email', 'designation', 'pan_number', 'aadhar_number',
                 'address', 'permanent_address', 'permanent_city', 'permanent_state', 'city', 'state', 'date_of_birth', 'date_of_joining', 'probation_period_months', 'probation_end_date', 'relieving_date', 'status', 'is_internal', 'requires_timesheet']
        widgets = {
            'probation_period_months': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'placeholder': 'Probation in months (default: 3)'
            }),
            'probation_end_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'employee_id': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter employee ID'
            }),
            'first_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter first name'
            }),
            'last_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter last name'
            }),
            'phone_number': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter phone number (e.g., +1-234-567-8900)'
            }),
            'email': forms.EmailInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter email'
            }),
            'designation': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter designation'
            }),
            'pan_number': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter PAN number (e.g., ABCDE1234F)'
            }),
            'aadhar_number': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter Aadhar number (12 digits)'
            }),
            'address': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter current address'
            }),
            'permanent_address': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter permanent address'
            }),
            'permanent_city': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter permanent city'
            }),
            'permanent_state': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter permanent state'
            }),
            'city': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter city'
            }),
            'state': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter state'
            }),
            'date_of_birth': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'date_of_joining': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date',
                'placeholder': 'dd-mm-yyyy'
            }),
            'relieving_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date',
                'placeholder': 'dd-mm-yyyy'
            }),
            'status': forms.Select(attrs={
                'class': 'form-control'
            }, choices=Employee.STATUS_CHOICES),
            'is_internal': forms.CheckboxInput(attrs={
                'class': 'form-check-input',
                'id': 'id_is_internal'
            })
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Set required fields
        self.fields['first_name'].required = True
        self.fields['last_name'].required = True
        self.fields['email'].required = True
        self.fields['phone_number'].required = True
        self.fields['designation'].required = True
        self.fields['date_of_joining'].required = True
        self.fields['status'].required = True

    def save(self, commit=True):
        employee = super().save(commit=False)
        # Set default password
        if not employee.pk:  # Only set password for new employees
            employee.set_password('Vinay@123')
        
        if commit:
            employee.save()
        return employee

class EmployeeImmigrationForm(forms.ModelForm):
    class Meta:
        model = EmployeeImmigration
        fields = ['visa_type', 'visa_number', 'visa_expiration', 'passport_number', 'passport_expiration', 'work_authorization_status']
        widgets = {
            'visa_type': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter visa type'}),
            'visa_number': forms.TextInput(attrs={'class': 'form-control'}),
            'visa_expiration': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'passport_number': forms.TextInput(attrs={'class': 'form-control'}),
            'passport_expiration': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'work_authorization_status': forms.Select(attrs={'class': 'form-control'})
        }

class EmployeeEducationForm(forms.ModelForm):
    class Meta:
        model = EmployeeEducation
        fields = ['institution', 'degree', 'major', 'start_date', 'graduation_date']
        widgets = {
            'institution': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter institution name'
            }),
            'degree': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter degree'
            }),
            'major': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter major'
            }),
            'start_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'graduation_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            })
        } 

class EmployeeSkillsForm(forms.ModelForm):
    class Meta:
        model = EmployeeSkills
        fields = ['skill_name', 'proficiency_level']
        widgets = {
            'skill_name': forms.TextInput(attrs={'class': 'form-control'}),
            'proficiency_level': forms.Select(attrs={'class': 'form-control'})
        }

    def clean_skill_name(self):
        skill_name = self.cleaned_data.get('skill_name')
        if not skill_name:
            raise ValidationError('Skill name is required.')
        return skill_name.strip()

class EmployeeExperienceForm(forms.ModelForm):
    class Meta:
        model = EmployeeExperience
        fields = ['company_name', 'job_title', 'start_date', 'end_date', 'description']
        widgets = {
            'company_name': forms.TextInput(attrs={'class': 'form-control'}),
            'job_title': forms.TextInput(attrs={'class': 'form-control'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'end_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        } 

class EmployeePayForm(forms.ModelForm):
    CURRENCY_CHOICES = [
        ('INR', 'INR'),
        ('USD', 'USD'),
    ]

    currency = forms.ChoiceField(
        choices=CURRENCY_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'})
    )

    class Meta:
        model = EmployeePay
        fields = ['salary', 'pay_frequency', 'bonus', 'currency', 'rate_card', 'pf_number', 'uan', 'esic', 'includes_employer_pf', 'effective_date']
        widgets = {
            'salary': forms.NumberInput(attrs={'class': 'form-control'}),
            'pay_frequency': forms.Select(attrs={'class': 'form-control'}),
            'bonus': forms.NumberInput(attrs={'class': 'form-control'}),
            'rate_card': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter Rate Card'}),
            'pf_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter PF Number'}),
            'uan': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter UAN'}),
            'esic': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter ESIC'}),
            'includes_employer_pf': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'effective_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        self.employee = kwargs.pop('employee', None)
        super().__init__(*args, **kwargs)
        
        if self.employee:
            if not self.instance.pk:
                if 'uan' not in self.initial and self.employee.uan_number:
                    self.initial['uan'] = self.employee.uan_number
                if 'esic' not in self.initial and self.employee.esic:
                    self.initial['esic'] = self.employee.esic
                    
            # Check if this is the first pay record for the employee
            first_pay = EmployeePay.objects.filter(employee=self.employee).order_by('effective_date', 'insert_date_time').first()
            
            # It's a revision if:
            # 1. We are adding a new record and one already exists
            # 2. We are updating a record that is NOT the first record
            is_revision = first_pay is not None and (not self.instance.pk or self.instance.pk != first_pay.pk)
            
            if is_revision:
                readonly_fields = ['pay_frequency', 'bonus', 'uan', 'esic', 'currency']
                for field_name in readonly_fields:
                    if field_name in self.fields:
                        if isinstance(self.fields[field_name].widget, forms.Select):
                            self.fields[field_name].disabled = True
                            self.fields[field_name].widget.attrs['class'] = self.fields[field_name].widget.attrs.get('class', '') + ' bg-light'
                        elif isinstance(self.fields[field_name].widget, forms.CheckboxInput):
                            self.fields[field_name].disabled = True
                            self.fields[field_name].widget.attrs['style'] = 'pointer-events: none; background-color: #e9ecef;'
                        else:
                            self.fields[field_name].widget.attrs['readonly'] = True
                            self.fields[field_name].widget.attrs['class'] = self.fields[field_name].widget.attrs.get('class', '') + ' bg-light'

    def clean(self):
        cleaned_data = super().clean()
        effective_date = cleaned_data.get('effective_date')
        
        if effective_date and self.employee:
            # Check if a pay record already exists in the same month and year
            query = EmployeePay.objects.filter(
                employee=self.employee,
                effective_date__year=effective_date.year,
                effective_date__month=effective_date.month
            )
            
            # If updating, exclude the current record
            if self.instance and self.instance.pk:
                query = query.exclude(pk=self.instance.pk)
            
            if query.exists():
                raise forms.ValidationError('A salary revision has already been recorded for this month.')
            
            # Check if effective date is before joining date
            if self.employee.date_of_joining and effective_date < self.employee.date_of_joining:
                joining_date_str = self.employee.date_of_joining.strftime('%d-%b-%Y')
                raise forms.ValidationError(f'The effective date cannot be earlier than the employee\'s joining date ({joining_date_str}).')
        
        return cleaned_data

class EmployeeProjectForm(forms.ModelForm):
    company = forms.ModelChoiceField(
        queryset=Company.objects.all(),
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    project = forms.ModelChoiceField(
        queryset=Project.objects.all().order_by('project_name'),
        required=True,
        empty_label="Select a project",
        widget=forms.Select(attrs={
            'class': 'form-control select2',
            'data-placeholder': 'Select a project'
        })
    )
    worked_for = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'})
    )
    location = forms.ModelChoiceField(
        queryset=CompanyLocation.objects.all(),
        required=False,
        empty_label="Select a location",
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    
    class Meta:
        model = EmployeeProject
        fields = ['project', 'company', 'role', 'worked_for', 'location', 'start_date', 'end_date', 'status']
        widgets = {
            'start_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'end_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'role': forms.TextInput(attrs={
                'class': 'form-control'
            }),
            'status': forms.Select(attrs={
                'class': 'form-control'
            })
        }

    def __init__(self, *args, employee=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.employee = employee
        # Make all fields required except end_date, company, worked_for
        for field_name, field in self.fields.items():
            if field_name not in ['end_date', 'company', 'worked_for']:
                field.required = True

        # Always show all projects in alphabetical order
        self.fields['project'].queryset = Project.objects.all().order_by('project_name')

        if self.employee and self.employee.date_of_joining:
            self.fields['start_date'].initial = self.employee.date_of_joining
    def clean(self):
        cleaned_data = super().clean()
        project = cleaned_data.get('project')
        
        if project and self.employee:
            # Check if this employee is already assigned to this project
            existing_assignment = EmployeeProject.objects.filter(
                employee=self.employee,
                project=project
            ).exclude(pk=self.instance.pk if self.instance else None).first()
            
            if existing_assignment:
                raise forms.ValidationError(
                    f"This employee is already assigned to project '{project.project_name}'"
                )
        
        return cleaned_data

class ProjectForm(forms.ModelForm):
    point_of_contact = forms.ChoiceField(
        choices=[],
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'})
    )

    class Meta:
        model = Project
        fields = [
            'project_name',
            'description',
            'technology',
            'status',
            'start_date',
            'end_date',
            'company',
            'location',
            'point_of_contact',
        ]
        widgets = {
            'project_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter project name'
            }),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Enter project description'
            }),
            'technology': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter technology used'
            }),
            'status': forms.Select(attrs={
                'class': 'form-control'
            }, choices=Project.STATUS_CHOICES),
            'start_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'end_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'company': forms.Select(attrs={
                'class': 'form-control'
            }),
            'location': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter project location'
            })
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Ensure company dropdown is ordered alphabetically
        self.fields['company'].queryset = self.fields['company'].queryset.order_by('company_name')
        company_id = self.data.get('company') or self.initial.get('company')
        if company_id:
            from .models import CompanyContact
            contacts = CompanyContact.objects.filter(company_id=company_id)
            self.fields['point_of_contact'].choices = [('', 'Select a contact')] + [
                (c.id, c.contact_person) for c in contacts
            ]
        else:
            self.fields['point_of_contact'].choices = [('', 'Select a company first')]
        for field in self.fields:
            if self.errors.get(field):
                existing_classes = self.fields[field].widget.attrs.get('class', '')
                if 'is-invalid' not in existing_classes:
                    self.fields[field].widget.attrs['class'] = existing_classes + ' is-invalid'

    def clean(self):
        cleaned_data = super().clean()
        return cleaned_data

    def save(self, commit=True):
        project = super().save(commit=False)
        if commit:
            project.save()
        return project

class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True

class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_file_clean = super().clean
        if isinstance(data, (list, tuple)):
            result = [single_file_clean(d, initial) for d in data]
        else:
            result = single_file_clean(data, initial)
        return result

class TimesheetForm(forms.ModelForm):
    documents = MultipleFileField(
        required=False,
        widget=MultipleFileInput(attrs={
            'class': 'form-control',
            'accept': '.pdf,.doc,.docx,.xls,.xlsx,.txt'
        })
    )

    class Meta:
        model = Timesheet
        fields = ['date', 'project', 'attendance_status', 'hours_worked', 'task_description', 'worked_for', 'status']
        widgets = {
            'date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'project': forms.Select(attrs={
                'class': 'form-control',
                'required': True
            }),
            'hours_worked': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.5',
                'min': '0'
            }),
            'task_description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3
            }),
            'worked_for': forms.TextInput(attrs={
                'class': 'form-control',
                'id': 'timesheet_worked_for'
            }),
            'status': forms.HiddenInput()
        }

    def __init__(self, *args, employee=None, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        
        # Lock fields if timesheet is already approved (unless user is admin)
        if self.instance and self.instance.pk and self.instance.status == 'approved':
            is_admin = False
            if user:
                # Check for is_superuser or is_staff
                is_admin = user.is_superuser or user.is_staff
            
            if not is_admin:
                for field in self.fields:
                    self.fields[field].disabled = True
        if employee:
            # Get active project assignments for this employee
            active_assignments = EmployeeProject.objects.filter(
                employee=employee,
                status='active'
            ).select_related('project', 'project__company')

            # Filter to only include projects that are in progress
            in_progress_projects = [
                assignment.project for assignment in active_assignments
                if assignment.project.status == 'in_progress'
            ]

            if in_progress_projects:
                # Show only the employee's assigned in-progress projects
                self.fields['project'].queryset = Project.objects.filter(
                    pk__in=[p.pk for p in in_progress_projects]
                ).select_related('company')
            else:
                # If no projects assigned, show empty queryset
                self.fields['project'].queryset = Project.objects.none()
            
            # Set initial worked_for if project is selected
            if self.instance and self.instance.project and self.instance.project.company:
                self.initial['worked_for'] = self.instance.project.company.company_name
                
        self.fields['status'].required = False
        self.fields['worked_for'].required = False

    def clean(self):
        cleaned_data = super().clean()
        project = cleaned_data.get('project')
        hours_worked = cleaned_data.get('hours_worked')
        # Detect weekly submission from hidden field
        submission_type = self.data.get('submission_type')
        attendance_status = (cleaned_data.get('attendance_status') or '').strip()
        if submission_type == 'weekly':
            attendance_status = 'weekly'
            cleaned_data['attendance_status'] = 'weekly'
        
        if project:
            # Set worked_for based on project's company
            if project.company:
                cleaned_data['worked_for'] = project.company.company_name
            else:
                cleaned_data['worked_for'] = ''

        if hours_worked is not None:
            if hours_worked < 0:
                self.add_error('hours_worked', 'Hours worked must be non-negative.')
            elif attendance_status == 'weekly' and hours_worked > 168:
                self.add_error('hours_worked', 'Weekly total hours cannot exceed 168.')
            elif attendance_status != 'weekly' and hours_worked > 24:
                self.add_error('hours_worked', 'Hours worked cannot exceed 24 hours per day.')
        
        # Reset status to pending if an employee is making changes to a rejected entry
        if self.instance and self.instance.pk and self.instance.status == 'rejected':
            cleaned_data['status'] = 'pending'
            
        return cleaned_data

class DocumentTypeForm(forms.ModelForm):
    class Meta:
        model = DocumentType
        fields = ['type_name']
        widgets = {
            'type_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter document type',
                'type': 'search'
            }),
        } 

class DocumentForm(forms.ModelForm):
    class Meta:
        model = Document
        fields = ['document_type', 'file_path', 'description']
        widgets = {
            'document_type': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter document type'
            }),
            'file_path': forms.FileInput(attrs={
                'class': 'form-control',
                'accept': '.pdf,.doc,.docx,.txt'
            }),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Enter document description'
            })
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['document_type'].required = True
        self.fields['file_path'].required = True

class NoteForm(forms.ModelForm):
    class Meta:
        model = Note
        fields = ['communication_type', 'content', 'created_by']
        widgets = {
            'communication_type': forms.Select(attrs={'class': 'form-control'}),
            'content': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'created_by': forms.TextInput(attrs={'class': 'form-control'})
        }

    def clean_content(self):
        content = self.cleaned_data.get('content')
        if len(content) > 500:
            raise ValidationError('Content must be 500 characters or less.')
        return content

class PerformanceForm(forms.ModelForm):
    class Meta:
        model = Performance
        fields = ['review_date', 'rating', 'feedback', 'reviewer', 'improvement_plan']
        widgets = {
            'review_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'rating': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '5'}),
            'feedback': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
            'reviewer': forms.TextInput(attrs={'class': 'form-control'}),
            'improvement_plan': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
        } 

class EmployeeFamilyForm(forms.ModelForm):
    class Meta:
        model = EmployeeFamily
        fields = ['member_name', 'relationship', 'contact']
        widgets = {
            'member_name': forms.TextInput(attrs={'class': 'form-control', 'required': True}),
            'relationship': forms.TextInput(attrs={'class': 'form-control', 'required': True}),
            'contact': forms.TextInput(attrs={'class': 'form-control'})
        }

    def __init__(self, *args, **kwargs):
        self.employee = kwargs.pop('employee', None)
        super().__init__(*args, **kwargs)
        # Make required fields more obvious
        self.fields['member_name'].required = True
        self.fields['relationship'].required = True
        self.fields['contact'].required = False

    def clean(self):
        cleaned_data = super().clean()
        member_name = cleaned_data.get('member_name')
        relationship = cleaned_data.get('relationship')
        
        if not member_name:
            self.add_error('member_name', 'Member name is required.')
        if not relationship:
            self.add_error('relationship', 'Relationship is required.')
            
        return cleaned_data

    def save(self, commit=True):
        family_member = super().save(commit=False)
        if self.employee:
            family_member.employee = self.employee
        if commit:
            family_member.save()
        return family_member

class EmployeeEmergencyForm(forms.ModelForm):
    class Meta:
        model = EmployeeEmergency
        fields = ['contact_name', 'relationship', 'contact_number', 'email']
        widgets = {
            'contact_name': forms.TextInput(attrs={'class': 'form-control'}),
            'relationship': forms.TextInput(attrs={'class': 'form-control'}),
            'contact_number': forms.TextInput(attrs={
                'class': 'form-control',
                'pattern': '[0-9]{10}',  # HTML5 pattern for exactly 10 digits
                'title': 'Please enter exactly 10 digits',
                'maxlength': '10',
                'type': 'tel',  # Use tel type for better mobile keyboard
                'inputmode': 'numeric'  # Forces numeric keyboard on mobile
            }),
            'email': forms.EmailInput(attrs={'class': 'form-control'})
        }

    def clean_contact_number(self):
        contact_number = self.cleaned_data.get('contact_number')
        if not contact_number:
            raise forms.ValidationError('Contact number is required')
        
        # Remove any spaces or special characters
        contact_number = ''.join(filter(str.isdigit, contact_number))
        
        if not contact_number.isdigit():
            raise forms.ValidationError('Contact number must contain only digits')
        if len(contact_number) != 10:
            raise forms.ValidationError('Contact number must be exactly 10 digits')
        return contact_number

class EmployeeBankDetailsForm(forms.ModelForm):
    class Meta:
        model = EmployeeBankDetails
        fields = [
            'account_holder_name',
            'country',
            'bank_name',
            'branch_address',
            'account_type',
            'account_number',
            'ifsc_code',
            'routing_number',
            'iban',
            'swift_code',
        ]
        widgets = {
            'account_holder_name': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Enter account holder name'}),
            'country': forms.Select(attrs={'class': 'form-control'}),
            'bank_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter bank name'}),
            'branch_address': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Enter branch address'}),
            'account_type': forms.Select(attrs={'class': 'form-control'}),
            'account_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter account number'}),
            'ifsc_code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter IFSC code'}),
            'routing_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter routing number'}),
            'iban': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter IBAN'}),
            'swift_code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter SWIFT code (optional)'}),
        }

class W4Form(forms.ModelForm):
    class Meta:
        model = W4
        fields = [
            'filing_status',
            'multiple_jobs',
            'dependents_count',
            'other_income',
            'deductions',
            'total_allowances',
            'additional_withholding'
        ]
        widgets = {
            'filing_status': forms.Select(attrs={
                'class': 'form-control',
                'placeholder': 'Select filing status'
            }),
            'multiple_jobs': forms.CheckboxInput(attrs={
                'class': 'form-check-input'
            }),
            'dependents_count': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'placeholder': 'Enter number of dependents'
            }),
            'other_income': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0',
                'placeholder': 'Enter other income amount'
            }),
            'deductions': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0',
                'placeholder': 'Enter deductions amount'
            }),
            'total_allowances': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'placeholder': 'Enter total allowances'
            }),
            'additional_withholding': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0',
                'placeholder': 'Enter additional withholding amount'
            })
        }

    def clean(self):
        cleaned_data = super().clean()
        # Ensure numeric fields are non-negative
        for field in ['dependents_count', 'other_income', 'deductions', 'total_allowances', 'additional_withholding']:
            value = cleaned_data.get(field)
            if value and value < 0:
                self.add_error(field, 'This value cannot be negative.')
        return cleaned_data

class ContactForm(forms.Form):
    contact_person = forms.CharField(
        max_length=100,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter contact person name'
        })
    )
    contact_email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter contact email'
        })
    )
    contact_phone = forms.CharField(
        max_length=20,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter contact phone'
        })
    )
    is_primary = forms.BooleanField(
        required=False,
        initial=False,
        widget=forms.CheckboxInput(attrs={
            'class': 'form-check-input'
        })
    )

class CompanyContactForm(forms.ModelForm):
    id = forms.IntegerField(required=False, widget=forms.HiddenInput())

    class Meta:
        model = CompanyContact
        fields = ['id', 'contact_person', 'contact_email', 'contact_phone', 'is_primary']
        widgets = {
            'contact_person': forms.TextInput(attrs={'class': 'form-control'}),
            'contact_email': forms.EmailInput(attrs={'class': 'form-control'}),
            'contact_phone': forms.TextInput(attrs={'class': 'form-control'}),
            'is_primary': forms.CheckboxInput(attrs={'class': 'form-check-input'})
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Make all fields not required by default
        self.fields['contact_person'].required = False
        self.fields['contact_email'].required = False
        self.fields['contact_phone'].required = False

    def clean(self):
        cleaned_data = super().clean()
        contact_person = cleaned_data.get('contact_person')
        contact_email = cleaned_data.get('contact_email')
        contact_phone = cleaned_data.get('contact_phone')

        # If any field is filled, all fields become required
        if any([contact_person, contact_email, contact_phone]):
            if not contact_person:
                self.add_error('contact_person', 'Contact person name is required when adding contact information')
            if not contact_email:
                self.add_error('contact_email', 'Contact email is required when adding contact information')
            if not contact_phone:
                self.add_error('contact_phone', 'Contact phone is required when adding contact information')
        # No length or digit-only validation for contact_phone
        return cleaned_data

class CompanyContactFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        for form in self.forms:
            if not form.is_valid():
                continue
            if form.cleaned_data and not form.cleaned_data.get('DELETE', False):
                # If any field is filled, all fields become required
                contact_person = form.cleaned_data.get('contact_person')
                contact_email = form.cleaned_data.get('contact_email')
                contact_phone = form.cleaned_data.get('contact_phone')

                if any([contact_person, contact_email, contact_phone]):
                    if not contact_person:
                        form.add_error('contact_person', 'Contact person name is required when adding contact information')
                    if not contact_email:
                        form.add_error('contact_email', 'Contact email is required when adding contact information')
                    if not contact_phone:
                        form.add_error('contact_phone', 'Contact phone is required when adding contact information')

class CompanyDocumentForm(forms.ModelForm):
    document = forms.FileField(required=False, widget=forms.FileInput(attrs={'class': 'form-control form-control-sm'}))
    id = forms.IntegerField(required=False, widget=forms.HiddenInput())
    
    class Meta:
        model = CompanyDocument
        fields = ['id', 'document', 'document_name', 'description']
        widgets = {
            'document_name': forms.TextInput(attrs={'class': 'form-control form-control-sm'}),
            'description': forms.Textarea(attrs={'class': 'form-control form-control-sm', 'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Make ID field not required for new documents
        if not self.instance.pk:
            self.fields['id'].required = False
            self.fields['id'].initial = None

    def clean(self):
        cleaned_data = super().clean()
        document = cleaned_data.get('document')
        document_name = cleaned_data.get('document_name')
        
        # Skip validation if form is marked for deletion
        if self.data.get(f'{self.prefix}-DELETE'):
            return cleaned_data
            
        # If this is a new document upload, document field is required only if document_name is provided
        if not self.instance.pk and not document and document_name:
            self.add_error('document', 'This field is required when document name is provided.')
            
        # If document is provided but no name, use the filename
        if document and not document_name:
            cleaned_data['document_name'] = document.name
            
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        if commit:
            instance.save()
        return instance

class CompanyDocumentFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        # Skip validation for empty forms
        if not any(form.cleaned_data and not form.cleaned_data.get('DELETE', False)
                  for form in self.forms):
            return

    def is_valid(self):
        # Skip ID validation for new documents
        for form in self.forms:
            if not form.instance.pk:  # If this is a new document
                if 'id' in form.errors:
                    del form.errors['id']
                # Only validate if the form has data and is not marked for deletion
                if form.cleaned_data and not form.cleaned_data.get('DELETE', False):
                    if not form.cleaned_data.get('document_name'):
                        form.add_error('document_name', 'This field is required.')
                    if not form.cleaned_data.get('document'):
                        form.add_error('document', 'This field is required.')
        return super().is_valid()

# Create the formsets
CompanyContactFormSet = inlineformset_factory(
    Company,
    CompanyContact,
    form=CompanyContactForm,
    formset=CompanyContactFormSet,
    extra=1,
    can_delete=True,
    fields=['id', 'contact_person', 'contact_email', 'contact_phone', 'is_primary']
)

CompanyDocumentFormSet = inlineformset_factory(
    Company,
    CompanyDocument,
    form=CompanyDocumentForm,
    formset=CompanyDocumentFormSet,
    extra=1,
    can_delete=True,
    fields=['document', 'document_name', 'description']
)

class CompanyLocationForm(forms.ModelForm):
    id = forms.IntegerField(required=False, widget=forms.HiddenInput())

    class Meta:
        model = CompanyLocation
        fields = ['id', 'address', 'city', 'state', 'state_code', 'gstin', 'is_primary']
        widgets = {
            'address': forms.Textarea(attrs={'class': 'form-control form-control-sm', 'rows': 1, 'placeholder': 'Full address'}),
            'city': forms.TextInput(attrs={'class': 'form-control form-control-sm', 'placeholder': 'e.g. Hyderabad'}),
            'state': forms.TextInput(attrs={'class': 'form-control form-control-sm', 'placeholder': 'e.g. Telangana'}),
            'state_code': forms.TextInput(attrs={'class': 'form-control form-control-sm', 'placeholder': 'e.g. 36'}),
            'gstin': forms.TextInput(attrs={'class': 'form-control form-control-sm', 'placeholder': 'e.g. 36AAQCM0105M1ZC'}),
            'is_primary': forms.CheckboxInput(attrs={'class': 'form-check-input'})
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in ['address', 'city', 'state', 'state_code', 'gstin']:
            self.fields[field].required = False

    def clean(self):
        cleaned_data = super().clean()
        address = cleaned_data.get('address')
        city = cleaned_data.get('city')
        state = cleaned_data.get('state')
        gstin = cleaned_data.get('gstin')

        if any([address, city, state, gstin]):
            if not address:
                self.add_error('address', 'Address is required.')
            if not city:
                self.add_error('city', 'City is required.')
            if not state:
                self.add_error('state', 'State is required.')
        return cleaned_data

class BaseCompanyLocationFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()

CompanyLocationFormSet = inlineformset_factory(
    Company,
    CompanyLocation,
    form=CompanyLocationForm,
    formset=BaseCompanyLocationFormSet,
    extra=0,
    can_delete=True,
    fields=['id', 'address', 'city', 'state', 'state_code', 'gstin', 'is_primary']
)

from django.forms import modelformset_factory

CompanyLocationCreateFormSet = modelformset_factory(
    CompanyLocation,
    form=CompanyLocationForm,
    extra=0,
    can_delete=False,
    fields=['address', 'city', 'state', 'state_code', 'gstin', 'is_primary']
)

class CompanyBillingServiceForm(forms.ModelForm):
    id = forms.IntegerField(required=False, widget=forms.HiddenInput())
    
    class Meta:
        model = CompanyBillingService
        fields = ['id', 'service', 'billing_type', 'payroll_fee_percentage']
        widgets = {
            'service': forms.Select(attrs={'class': 'form-select form-select-sm'}),
            'billing_type': forms.Select(attrs={'class': 'form-select form-select-sm billing-type-select'}),
            'payroll_fee_percentage': forms.NumberInput(attrs={'class': 'form-control form-control-sm payroll-fee-input', 'step': '0.01'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in ['service', 'billing_type', 'payroll_fee_percentage']:
            self.fields[field].required = False

    def clean(self):
        cleaned_data = super().clean()
        service = cleaned_data.get('service')
        billing_type = cleaned_data.get('billing_type')
        payroll_fee_percentage = cleaned_data.get('payroll_fee_percentage')

        if service or billing_type:
            if not service:
                self.add_error('service', 'Service is required.')
            if not billing_type:
                self.add_error('billing_type', 'Billing type is required.')
            if billing_type == 'percentage' and not payroll_fee_percentage:
                self.add_error('payroll_fee_percentage', 'Payroll Fee % is required for Percentage billing.')
            elif not payroll_fee_percentage:
                cleaned_data['payroll_fee_percentage'] = Decimal('0.00')
        return cleaned_data

class BaseCompanyBillingServiceFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()

CompanyBillingServiceFormSet = inlineformset_factory(
    Company,
    CompanyBillingService,
    form=CompanyBillingServiceForm,
    formset=BaseCompanyBillingServiceFormSet,
    extra=0,
    can_delete=True,
    fields=['id', 'service', 'billing_type', 'payroll_fee_percentage']
)

CompanyBillingServiceCreateFormSet = modelformset_factory(
    CompanyBillingService,
    form=CompanyBillingServiceForm,
    extra=0,
    can_delete=False,
    fields=['service', 'billing_type', 'payroll_fee_percentage']
)

class ProjectContactForm(forms.ModelForm):
    class Meta:
        model = ProjectContact
        fields = ['contact_person', 'contact_email', 'contact_phone', 'is_primary']
        widgets = {
            'contact_person': forms.TextInput(attrs={'class': 'form-control'}),
            'contact_email': forms.EmailInput(attrs={'class': 'form-control'}),
            'contact_phone': forms.TextInput(attrs={'class': 'form-control'}),
            'is_primary': forms.CheckboxInput(attrs={'class': 'form-check-input'})
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Make all fields optional
        for field in self.fields.values():
            field.required = False

    def clean(self):
        cleaned_data = super().clean()
        
        # If the form is empty or marked for deletion, return without validation
        if self.cleaned_data.get('DELETE', False) or not any([
            cleaned_data.get('contact_person'),
            cleaned_data.get('contact_email'),
            cleaned_data.get('contact_phone')
        ]):
            return cleaned_data

class ProjectDocumentForm(forms.ModelForm):
    document = forms.FileField(
        required=True,
        widget=forms.FileInput(attrs={'class': 'form-control'})
    )
    
    class Meta:
        model = ProjectDocument
        fields = ['document', 'document_name', 'description']
        widgets = {
            'document_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter document name'
            }),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Enter document description'
            })
        }

    def clean(self):
        cleaned_data = super().clean()
        document = cleaned_data.get('document')
        document_name = cleaned_data.get('document_name')
        
        # If document is provided but no name, use the filename
        if document and not document_name:
            cleaned_data['document_name'] = document.name
            
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        if commit:
            instance.save()
        return instance

# Create the formsets
ProjectDocumentFormSet = inlineformset_factory(
    Project,
    ProjectDocument,
    form=ProjectDocumentForm,
    extra=1,
    can_delete=True,
    fields=('document', 'document_name', 'description')
)

class EmploymentDetailsForm(forms.ModelForm):
    class Meta:
        model = EmploymentDetails
        fields = ['previous_company', 'designation', 'description', 'start_month', 'end_month']
        widgets = {
            'previous_company': forms.TextInput(attrs={'class': 'form-control'}),
            'designation': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'start_month': forms.TextInput(attrs={'class': 'form-control', 'type': 'month', 'placeholder': 'month, year'}),
            'end_month': forms.TextInput(attrs={'class': 'form-control', 'type': 'month', 'placeholder': 'month, year'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['designation'].required = False

    def clean(self):
        cleaned_data = super().clean()
        start_month = cleaned_data.get('start_month')
        end_month = cleaned_data.get('end_month')

        if start_month and end_month:
            if end_month < start_month:
                raise forms.ValidationError('End date must be after the start date.')

        return cleaned_data

class DynamicDropdownForm(forms.Form):
    # Common dropdown choices
    STATUS_CHOICES = [
        ('', 'Select Status'),
        ('active', 'Active'),
        ('inactive', 'Inactive'),
        ('pending', 'Pending'),
        ('completed', 'Completed'),
        ('on_hold', 'On Hold'),
        ('cancelled', 'Cancelled')
    ]

    DESIGNATION_CHOICES = [
        ('', 'Select Designation'),
        ('software_engineer', 'Software Engineer'),
        ('senior_engineer', 'Senior Engineer'),
        ('tech_lead', 'Tech Lead'),
        ('project_manager', 'Project Manager'),
        ('product_manager', 'Product Manager'),
        ('business_analyst', 'Business Analyst'),
        ('qa_engineer', 'QA Engineer'),
        ('devops_engineer', 'DevOps Engineer'),
        ('data_scientist', 'Data Scientist'),
        ('data_engineer', 'Data Engineer'),
        ('ml_engineer', 'ML Engineer'),
        ('ui_ux_designer', 'UI/UX Designer'),
        ('system_architect', 'System Architect'),
        ('administrator', 'Administrator')
    ]

    TECHNOLOGY_CHOICES = [
        ('', 'Select Technology'),
        ('python', 'Python'),
        ('java', 'Java'),
        ('javascript', 'JavaScript'),
        ('react', 'React'),
        ('angular', 'Angular'),
        ('vue', 'Vue.js'),
        ('node', 'Node.js'),
        ('django', 'Django'),
        ('flask', 'Flask'),
        ('spring', 'Spring'),
        ('dotnet', '.NET'),
        ('php', 'PHP'),
        ('ruby', 'Ruby'),
        ('go', 'Go'),
        ('rust', 'Rust'),
        ('aws', 'AWS'),
        ('azure', 'Azure'),
        ('gcp', 'Google Cloud'),
        ('docker', 'Docker'),
        ('kubernetes', 'Kubernetes'),
        ('machine_learning', 'Machine Learning'),
        ('artificial_intelligence', 'Artificial Intelligence'),
        ('data_science', 'Data Science'),
        ('blockchain', 'Blockchain'),
        ('mobile_development', 'Mobile Development')
    ]

    # Dynamic dropdown fields
    status = forms.ChoiceField(
        choices=STATUS_CHOICES,
        widget=forms.Select(attrs={
            'class': 'form-control select2',
            'data-placeholder': 'Select Status'
        })
    )

    designation = forms.ChoiceField(
        choices=DESIGNATION_CHOICES,
        widget=forms.Select(attrs={
            'class': 'form-control select2',
            'data-placeholder': 'Select Designation'
        })
    )

    technology = forms.ChoiceField(
        choices=TECHNOLOGY_CHOICES,
        widget=forms.Select(attrs={
            'class': 'form-control select2',
            'data-placeholder': 'Select Technology'
        })
    )

    # Dynamic company dropdown
    company = forms.ModelChoiceField(
        queryset=Company.objects.all().order_by('company_name'),
        required=False,
        widget=forms.Select(attrs={
            'class': 'form-control select2',
            'data-placeholder': 'Select Company'
        })
    )

    # Dynamic project dropdown
    project = forms.ModelChoiceField(
        queryset=Project.objects.all().order_by('project_name'),
        required=False,
        widget=forms.Select(attrs={
            'class': 'form-control select2',
            'data-placeholder': 'Select Project'
        })
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # You can add dynamic choices here based on context
        # For example, filter projects based on selected company
        if 'company' in self.data:
            try:
                company_id = int(self.data.get('company'))
                self.fields['project'].queryset = Project.objects.filter(
                    company_id=company_id
                ).order_by('project_name')
            except (ValueError, TypeError):
                pass

class InsurancePremiumForm(forms.ModelForm):
    class Meta:
        model = InsurancePremium
        fields = ['health_card_id', 'premium_amount', 'premium_start_date', 'premium_end_date']
        widgets = {
            'health_card_id': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter Health Card ID'
            }),
            'premium_amount': forms.NumberInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter Yearly Premium Amount (Employee Share)',
                'step': '0.01'
            }),
            'premium_start_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'premium_end_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            })
        }
        labels = {
            'health_card_id': 'Health Card ID',
            'premium_amount': 'Yearly Premium Amount (Employee Share)',
            'premium_start_date': 'Premium Start Date',
            'premium_end_date': 'Premium End Date'
        }

class LeaveApplicationForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        employee = kwargs.pop('employee', None)
        super().__init__(*args, **kwargs)
        self.employee = employee
        if employee:
            active_assignments = EmployeeProject.objects.filter(employee=employee, status__in=['active', 'on_hold'])
            self.doc_upload_required = active_assignments.filter(project__company__doc_upload_for_leave=True).exists()
        else:
            self.doc_upload_required = False
            
        if self.doc_upload_required and 'document' in self.fields:
            self.fields['document'].required = True
            self.fields['document'].widget.attrs['required'] = 'required'
    
    class Meta:
        model = LeaveApplication
        fields = ['start_date', 'end_date', 'is_half_day', 'half_day_date', 'leave_type', 'reason', 'medical_certificate', 'document']
        widgets = {
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'end_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'is_half_day': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'half_day_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'leave_type': forms.Select(attrs={'class': 'form-control'}),
            'reason': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'medical_certificate': forms.FileInput(attrs={'class': 'form-control'}),
            'document': forms.FileInput(attrs={
                'class': 'form-control',
                'accept': 'image/*,application/pdf,.doc,.docx,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document'
            }),
        }
        labels = {
            'start_date': 'Leave From',
            'end_date': 'Leave To',
            'is_half_day': 'Half Day',
            'half_day_date': 'Half Day Date',
            'reason': 'Reason',
            'document': 'Document Attachment',
        }

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get('start_date')
        end_date = cleaned_data.get('end_date')
        is_half_day = cleaned_data.get('is_half_day')
        half_day_date = cleaned_data.get('half_day_date')
        leave_type = cleaned_data.get('leave_type')
        document = cleaned_data.get('document')
        
        if start_date and end_date:
            if end_date < start_date:
                raise forms.ValidationError('End date cannot be before start date.')

            if leave_type == 'comp_off' and is_half_day:
                raise forms.ValidationError('Comp-off must be applied as full day only.')

            if is_half_day:
                range_days = (end_date - start_date).days + 1
                if range_days >= 2:
                    if not half_day_date:
                        raise forms.ValidationError('Please select the date for the half day.')
                    if half_day_date < start_date or half_day_date > end_date:
                        raise forms.ValidationError('Half day date must be within the leave range.')
        
        # Check if document upload is required under company policy
        if self.doc_upload_required and not document and not self.instance.pk:
            self.add_error('document', 'A document upload is required for leave applications under your current company policy.')
        
        # Validate format (all formats: images, pdf, doc/docx)
        if document:
            ext = os.path.splitext(document.name)[1].lower()
            allowed_exts = ['.pdf', '.doc', '.docx', '.jpg', '.jpeg', '.png', '.gif']
            if ext not in allowed_exts:
                self.add_error('document', 'Allowed formats are PDF, DOC, DOCX, and Images.')
                
        return cleaned_data


class CompOffGrantForm(forms.Form):
    employee = forms.ModelChoiceField(
        queryset=Employee.objects.all().order_by('first_name', 'last_name'),
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    days = forms.FloatField(
        min_value=0.5,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5'})
    )
    note = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2})
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['employee'].label_from_instance = lambda obj: f"{obj.full_name} ({obj.employee_id})"


# =====================
# Finance MIS Forms
# =====================

from .models import Expense, ExpenseCategory, CompliancePayment, Invoice

class ExpenseUploadForm(forms.Form):
    """Form for uploading expenses via Excel"""
    excel_file = forms.FileField(
        label='Upload Excel File',
        help_text='Excel file should have columns: Category, Amount, Description, Expense Date, Employee (optional)',
        widget=forms.FileInput(attrs={'class': 'form-control', 'accept': '.xlsx,.xls'})
    )

class ReceivableUploadForm(forms.Form):
    """Form for uploading receivables via Excel"""
    excel_file = forms.FileField(
        label='Upload Excel File',
        help_text='Excel file should have columns: Employee, Category, Amount (₹), Date',
        widget=forms.FileInput(attrs={'class': 'form-control', 'accept': '.xlsx,.xls'})
    )

class ExpenseForm(forms.ModelForm):
    category = forms.CharField(
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'list': 'category-list',
            'placeholder': 'Type or select category...'
        }),
        label='Category'
    )

    employee_name = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'list': 'employee-list',
            'placeholder': 'Type or select employee...',
            'autocomplete': 'off'
        }),
        label='Employee'
    )

    class Meta:
        model = Expense
        fields = ['category', 'amount', 'description', 'expense_date', 'status', 'receipt']
        widgets = {
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'expense_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'status': forms.Select(attrs={'class': 'form-control'}),
            'receipt': forms.FileInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            if self.instance.category:
                self.initial['category'] = self.instance.category.name
            if getattr(self.instance, 'employee', None):
                self.initial['employee_name'] = self.instance.employee.full_name

    def clean_category(self):
        category_name = self.cleaned_data.get('category')
        if not category_name or not category_name.strip():
            raise forms.ValidationError('Category is required.')
        category_name = category_name.strip()
        from employees.models import ExpenseCategory
        category_obj, _ = ExpenseCategory.objects.get_or_create(
            name=category_name,
            defaults={'is_active': True}
        )
        return category_obj

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get('status')
        emp_name = cleaned_data.get('employee_name')

        if emp_name and emp_name.strip():
            from employees.models import Employee
            from django.db.models.functions import Concat
            from django.db.models import Value
            employee = Employee.objects.annotate(
                annotated_full_name=Concat('first_name', Value(' '), 'last_name')
            ).filter(annotated_full_name__icontains=emp_name.strip()).first()
            
            if not employee:
                self.add_error('employee_name', 'Employee not found. Please select from the list.')
            else:
                self.instance.employee = employee
        else:
            if status == 'reimbursed':
                self.add_error('employee_name', 'Employee is required when status is Reimbursed.')
            else:
                self.instance.employee = None

        return cleaned_data


class CompliancePaymentForm(forms.ModelForm):
    applicable_date = forms.DateField(
        required=True,
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        label='Applicable Date'
    )

    class Meta:
        model = CompliancePayment
        fields = ['payment_type', 'amount', 'due_date', 'status', 'description', 'receipt']
        widgets = {
            'payment_type': forms.Select(attrs={'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'status': forms.Select(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'receipt': forms.FileInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            if self.instance.year and self.instance.month:
                from datetime import date
                self.fields['applicable_date'].initial = date(self.instance.year, self.instance.month, 1)

    def save(self, commit=True):
        instance = super().save(commit=False)
        app_date = self.cleaned_data.get('applicable_date')
        if app_date:
            instance.month = app_date.month
            instance.year = app_date.year
        if commit:
            instance.save()
        return instance


class InvoiceForm(forms.ModelForm):
    class Meta:
        model = Invoice
        fields = ['client', 'invoice_number', 'employee', 'amount', 'gst_amount', 'total_amount', 'description', 'issue_date', 'due_date', 'project', 'status', 'payment_date', 'paid_amount', 'invoice_file']
        widgets = {
            'client': forms.Select(attrs={'class': 'form-control'}),
            'invoice_number': forms.TextInput(attrs={'class': 'form-control'}),
            'employee': forms.Select(attrs={'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'id': 'id_amount'}),
            'gst_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'id': 'id_gst_amount'}),
            'total_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'readonly': 'readonly', 'id': 'id_total_amount'}),
            'paid_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'id': 'id_paid_amount'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'issue_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'project': forms.Select(attrs={'class': 'form-control'}),
            'status': forms.Select(attrs={'class': 'form-control'}),
            'payment_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'invoice_file': forms.FileInput(attrs={'class': 'form-control'}),
        }


    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Import models here to avoid touching module-level imports
        from employees.models import Employee, Company

        # Ensure client dropdown is alphabetical
        try:
            self.fields['client'].queryset = Company.objects.order_by('company_name')
        except Exception:
            pass

        # By default render employee dropdown empty — it will be populated via AJAX
        # If editing an existing invoice, include the currently selected employee so it remains visible
        # If the form is bound (POST), use all employees to allow validation to pass.
        self.fields['employee'].required = False
        if self.is_bound:
            self.fields['employee'].queryset = Employee.objects.all()
        elif self.instance and getattr(self.instance, 'pk', None) and getattr(self.instance, 'employee_id', None):
            self.fields['employee'].queryset = Employee.objects.filter(pk=self.instance.employee_id)
        else:
            self.fields['employee'].queryset = Employee.objects.none()

        # Allow invoices for in_progress, completed, and on_hold projects
        # to support both current work and retroactive invoicing for historical projects
        # If the form is bound, allow any project to validate successfully.
        self.fields['project'].required = False
        if self.is_bound:
            self.fields['project'].queryset = Project.objects.all()
        else:
            self.fields['project'].queryset = Project.objects.filter(
                status__in=['in_progress', 'completed', 'on_hold'],
                company__in=Company.objects.all()
            )

        self.fields['paid_amount'].required = False

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get('status')
        paid_amount = cleaned_data.get('paid_amount')
        total_amount = cleaned_data.get('total_amount')

        if status == 'partially_paid':
            if not paid_amount or paid_amount <= 0:
                self.add_error('paid_amount', 'Please enter the amount received from the client.')
            elif total_amount and paid_amount >= total_amount:
                self.add_error('paid_amount', 'Paid amount must be less than total amount for partial payment. Use "Received" status for full payment.')

        return cleaned_data


class InvoiceUploadForm(forms.Form):
    excel_file = forms.FileField(
        label='Select Excel File',
        help_text='Supported formats: .xlsx, .xls',
        widget=forms.FileInput(attrs={'class': 'form-control', 'accept': '.xlsx, .xls'})
    )

class ComplianceUploadForm(forms.Form):
    excel_file = forms.FileField(
        label='Select Excel File',
        help_text='Supported formats: .xlsx, .xls',
        widget=forms.FileInput(attrs={'class': 'form-control', 'accept': '.xlsx, .xls'})
    )


from .models import Receivable, ReceivableCategory

class ReceivableForm(forms.ModelForm):
    category = forms.CharField(
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'list': 'category-list',
            'placeholder': 'Type or select category...'
        }),
        label='Category'
    )

    class Meta:
        model = Receivable
        fields = ['company', 'category', 'amount', 'description', 'receivable_date', 'status', 'receipt']
        widgets = {
            'company': forms.Select(attrs={'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'receivable_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'status': forms.Select(attrs={'class': 'form-control'}),
            'receipt': forms.FileInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and self.instance.category:
            self.initial['category'] = self.instance.category.name

    def clean_category(self):
        category_name = self.cleaned_data.get('category')
        if not category_name or not category_name.strip():
            raise forms.ValidationError('Category is required.')
        category_name = category_name.strip()
        from employees.models import ReceivableCategory
        category_obj, _ = ReceivableCategory.objects.get_or_create(
            name=category_name,
            defaults={'is_active': True}
        )
        return category_obj


class SalaryAdvanceForm(forms.ModelForm):
    class Meta:
        model = SalaryAdvance
        fields = ['request_date', 'amount', 'deduction_per_month', 'amount_recovered', 'reason', 'status']
        widgets = {
            'request_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'amount': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0',
                'placeholder': 'Enter advance amount'
            }),
            'deduction_per_month': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0',
                'placeholder': 'Monthly deduction amount'
            }),
            'amount_recovered': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0',
                'placeholder': 'Amount already recovered so far'
            }),
            'reason': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Enter reason for advance'
            }),
            'status': forms.Select(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Not rendered on the Add form, so it must not be required there.
        self.fields['amount_recovered'].required = False

    def clean(self):
        from decimal import Decimal
        cleaned_data = super().clean()
        amount = cleaned_data.get('amount')
        deduction_per_month = cleaned_data.get('deduction_per_month')
        amount_recovered = cleaned_data.get('amount_recovered')

        if amount_recovered is None:
            cleaned_data['amount_recovered'] = Decimal('0')
            amount_recovered = cleaned_data['amount_recovered']

        if amount and amount <= 0:
            self.add_error('amount', 'Advance amount must be greater than zero.')
        if deduction_per_month and deduction_per_month <= 0:
            self.add_error('deduction_per_month', 'Monthly deduction must be greater than zero.')
        if amount and deduction_per_month and deduction_per_month > amount:
            self.add_error('deduction_per_month', 'Monthly deduction cannot exceed the total advance amount.')
        if amount_recovered is not None and amount and amount_recovered > amount:
            self.add_error('amount_recovered', 'Amount recovered cannot exceed the total advance amount.')
        if amount_recovered is not None and amount_recovered < 0:
            self.add_error('amount_recovered', 'Amount recovered cannot be negative.')

        return cleaned_data


class FullTimeEmployeeForm(forms.ModelForm):
    employee_id = forms.CharField(
        max_length=50,
        required=True,
        label="Emp ID",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'id': 'id_employee_id',
            'placeholder': 'Enter Employee ID'
        })
    )
    first_name = forms.CharField(
        max_length=150,
        required=True,
        label="First Name",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter first name'
        })
    )
    last_name = forms.CharField(
        max_length=150,
        required=True,
        label="Last Name",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter last name'
        })
    )
    designation = forms.CharField(
        max_length=100,
        required=False,
        label="Designation",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter designation (e.g. Software Engineer, Team Lead)'
        })
    )
    email = forms.EmailField(
        required=True,
        label="Email",
        widget=forms.EmailInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter email address'
        })
    )
    phone_number = forms.CharField(
        max_length=20,
        required=True,
        label="Phone Number",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter phone number'
        })
    )
    date_of_joining = forms.DateField(
        required=True,
        label="Date of Joining",
        widget=forms.DateInput(attrs={
            'class': 'form-control flatpickr-date',
            'placeholder': 'YYYY-MM-DD',
            'type': 'text'
        })
    )
    deployed_to = forms.ModelChoiceField(
        queryset=Company.objects.all().order_by('company_name'),
        required=True,
        empty_label="-- Select Company --",
        label="Deployed To",
        widget=forms.Select(attrs={
            'class': 'form-select',
            'id': 'id_deployed_to'
        })
    )
    deployed_location = forms.ModelChoiceField(
        queryset=CompanyLocation.objects.all().order_by('city', 'location_name'),
        required=False,
        empty_label="-- Select Location --",
        label="Location",
        widget=forms.Select(attrs={
            'class': 'form-select',
            'id': 'id_deployed_location'
        })
    )
    ctc = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=True,
        label="CTC",
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter Annual CTC (e.g. 600000.00)',
            'step': '0.01'
        })
    )

    class Meta:
        model = Employee
        fields = [
            'employee_id',
            'first_name',
            'last_name',
            'designation',
            'email',
            'phone_number',
            'date_of_joining',
            'deployed_to',
            'deployed_location',
            'ctc'
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and self.instance.deployed_to_id:
            self.fields['deployed_location'].queryset = CompanyLocation.objects.filter(
                company_id=self.instance.deployed_to_id
            ).order_by('city', 'location_name')
        elif 'deployed_to' in self.data:
            try:
                co_id = int(self.data.get('deployed_to'))
                self.fields['deployed_location'].queryset = CompanyLocation.objects.filter(
                    company_id=co_id
                ).order_by('city', 'location_name')
            except (ValueError, TypeError):
                pass

    def clean_employee_id(self):
        employee_id = self.cleaned_data.get('employee_id')
        if employee_id:
            exists = Employee.objects.filter(employee_id=employee_id)
            if self.instance and self.instance.pk:
                exists = exists.exclude(pk=self.instance.pk)
            if exists.exists():
                raise forms.ValidationError('This Employee ID already exists. Please use a different one.')
        return employee_id

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if not email:
            raise forms.ValidationError('Email is required.')
        exists = Employee.objects.filter(email=email)
        if self.instance and self.instance.pk:
            exists = exists.exclude(pk=self.instance.pk)
        if exists.exists():
            raise forms.ValidationError('This email is already in use.')
        return email

    def clean_phone_number(self):
        phone = self.cleaned_data.get('phone_number')
        if not phone:
            raise forms.ValidationError('Phone number is required.')
        cleaned_phone = ''.join(c for c in phone if c.isdigit() or c == '+')
        if cleaned_phone.startswith('+'):
            cleaned_phone = cleaned_phone[1:]
        if len(cleaned_phone) < 8 or len(cleaned_phone) > 15:
            raise forms.ValidationError('Phone number must be between 8 and 15 digits.')
        return phone

    def clean(self):
        cleaned_data = super().clean()
        deployed_to = cleaned_data.get('deployed_to')
        deployed_location = cleaned_data.get('deployed_location')
        if deployed_to and not deployed_location:
            primary_loc = CompanyLocation.objects.filter(company=deployed_to, is_primary=True).first()
            if not primary_loc:
                primary_loc = CompanyLocation.objects.filter(company=deployed_to).first()
            if primary_loc:
                cleaned_data['deployed_location'] = primary_loc
        return cleaned_data
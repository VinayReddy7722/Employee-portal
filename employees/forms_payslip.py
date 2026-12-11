from django import forms
from .models import Payslip, PayslipItem, Employee
from .forms import MultipleFileField, MultipleFileInput
import calendar

class PayslipForm(forms.ModelForm):
    employee = forms.ModelChoiceField(
        queryset=Employee.objects.all(),
        widget=forms.Select(attrs={'class': 'form-control select2'}),
        label='Employee',
        required=True,
        to_field_name=None,
    )
    leaves = forms.FloatField(
        label='Leaves',
        min_value=0,
        required=True,
        initial=0.0,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'id': 'id_leaves', 'placeholder': '0', 'step': '0.5'})
    )
    payroll_days = forms.FloatField(
        label='Days worked',
        min_value=0,
        required=False,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'readonly': 'readonly', 'id': 'id_payroll_days', 'step': '0.5'})
    )
    year = forms.IntegerField(
        label='Year',
        required=True,
        initial=2026,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Enter year'})
    )
    ctc = forms.DecimalField(
        label='CTC',
        min_value=0,
        required=True,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'id': 'id_ctc', 'placeholder': 'Enter CTC amount'})
    )
    pan_number = forms.CharField(
        label='PAN Number',
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'readonly': 'readonly', 'id': 'id_pan_number'})
    )
    aadhar_number = forms.CharField(
        label='Aadhar Number',
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'readonly': 'readonly', 'id': 'id_aadhar_number'})
    )
    send_email = forms.BooleanField(
        label='Send Email to Employee',
        required=False,
        initial=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'})
    )
    relieving_date = forms.DateField(
        label='Relieving Date',
        required=False,
        widget=forms.DateInput(attrs={
            'class': 'form-control flatpickr-date',
            'type': 'text',
            'placeholder': 'Select relieving date (if applicable)',
            'id': 'id_relieving_date'
        }),
        help_text='If the employee is relieved in this month, the payslip will be calculated up to this date.'
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Show only full name in dropdown
        self.fields['employee'].label_from_instance = lambda obj: obj.full_name
        # Set month choices to month names
        # By default, show all months; JS will filter for current year
        self.fields['month'].choices = [('', '---------')] + [(f"{i:02d}", calendar.month_name[i]) for i in range(1, 13)]
        self.fields['month'].required = False  # Make optional for Timesheet upload
        self.fields['year'].required = False   # Make optional for Timesheet upload
        # No need to set year widget/choices here; handled by field definition above

    tds = forms.DecimalField(label='TDS', min_value=0, required=False, widget=forms.NumberInput(attrs={'class': 'form-control', 'id': 'id_tds', 'placeholder': 'TDS will be auto-calculated'}))
    advance = forms.DecimalField(
        label='Salary Advance',
        min_value=0,
        required=False,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'id': 'id_advance', 'placeholder': 'Advance will be auto-calculated'})
    )
    pf = forms.DecimalField(
        label='PF',
        min_value=0,
        required=False,
        max_digits=12,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'id': 'id_pf', 'placeholder': 'PF will be auto-calculated'}),
        help_text='PF will be auto-calculated but can be edited if needed.'
    )
    hra = forms.DecimalField(label='HRA', min_value=0, required=False, widget=forms.HiddenInput(), max_digits=12, decimal_places=2)
    travel_allowance = forms.DecimalField(label='Travel Allowance', min_value=0, required=False, widget=forms.HiddenInput(), max_digits=12, decimal_places=2)
    medical = forms.DecimalField(label='Medical', min_value=0, required=False, widget=forms.HiddenInput(), max_digits=12, decimal_places=2)
    other_allowances = forms.DecimalField(label='Other Allowances', min_value=0, required=False, widget=forms.HiddenInput(), max_digits=12, decimal_places=2)
    esi = forms.DecimalField(label='ESIC', min_value=0, required=False, widget=forms.HiddenInput(), max_digits=12, decimal_places=2)
    health_insurance = forms.DecimalField(label='Health Insurance', min_value=0, required=False, widget=forms.HiddenInput(), max_digits=12, decimal_places=2)
    timesheet_file = MultipleFileField(
        label='Upload Timesheet(s)',
        required=False,
        widget=MultipleFileInput(attrs={'class': 'form-control', 'accept': '.xlsx,.xls,.csv', 'id': 'id_timesheet_file'})
    )

    def clean(self):
        cleaned_data = super().clean()
        from .salary_utils import get_payroll_cycle_bounds
        
        # Handle multiple files
        files = self.files.getlist('timesheet_file')
        employee = cleaned_data.get('employee')
        
        all_dates = set()
        
        # 1. Process ALL uploaded files first
        if files and employee:
            from .services import process_timesheet_file
            
            for f in files:
                try:
                    summary = process_timesheet_file(f, employee)
                    if 'dates_processed' in summary and summary['dates_processed']:
                         all_dates.update(summary['dates_processed'])
                except Exception as e:
                    print(f"Error processing file {f.name}: {e}")
            
            # 2. Consolidate Dates & Validate Month/Year
            if all_dates:
                # Extract unique payroll-cycle end (Year, Month) pairs.
                unique_months = set(
                    (get_payroll_cycle_bounds(d.year, d.month)[1].year, get_payroll_cycle_bounds(d.year, d.month)[1].month)
                    for d in all_dates
                )
                
                if len(unique_months) > 1:
                    # Sort for cleaner error message
                    sorted_months = sorted(list(unique_months))
                    month_strs = [f"{calendar.month_name[m]} {y}" for y, m in sorted_months]
                    error_msg = f"Uploaded timesheets span multiple months: {', '.join(month_strs)}. Please upload only for a single payroll month."
                    self.add_error('timesheet_file', error_msg)
                    return cleaned_data
                
                # Success: Set One Single Month/Year
                target_year, target_month = list(unique_months)[0]
                cleaned_data['year'] = target_year
                cleaned_data['month'] = f"{target_month:02d}"
                
            else:
                self.add_error('timesheet_file', "No valid dates could be extracted from the uploaded files. Please check the file format.")

        # 3. Fallback: Manual Entry Validation
        # Only check if NO files were uploaded (Manual Mode)
        if not files:
            # Validate month
            if not cleaned_data.get('month'):
                self.add_error('month', 'Please select a month.')
            # Validate year
            if not cleaned_data.get('year'):
                self.add_error('year', 'Please enter the year.')
            # Validate leaves field
            if cleaned_data.get('leaves') is None:
                self.add_error('leaves', 'Please enter the number of leaves (enter 0 if no leaves).')
            # Validate CTC
            if not cleaned_data.get('ctc'):
                self.add_error('ctc', 'Please enter the CTC amount.')

        # 4. Final Calculation (Leaves & Days)
        # Now we have a guaranteed Month/Year if validation passed
        month = cleaned_data.get('month')
        year = cleaned_data.get('year')
        generation_method = self.data.get('generation_method')
        
        if month and year and employee:
            try:
                m = int(month)
                y = int(year)
                
                # Calculate Leaves from DB (Single Source of Truth)
                from .models import Timesheet
                leaves_count = Timesheet.objects.filter(
                    employee=employee,
                    date__range=get_payroll_cycle_bounds(y, m),
                    attendance_status='leave'
                ).count()
                
                # If files were uploaded, we override leaves from DB
                if files:
                    cleaned_data['leaves'] = leaves_count

                # Recalculate Payroll Days
                # If manual inputs provided custom leaves, use them.
                current_leaves = cleaned_data.get('leaves')
                if current_leaves is None: current_leaves = 0
                
                cycle_start, cycle_end = get_payroll_cycle_bounds(y, m)
                days_in_month = (cycle_end - cycle_start).days + 1
                
                # Check if relieving_date is provided
                relieving_date = cleaned_data.get('relieving_date')
                if generation_method == 'saved_timesheet':
                    saved_payroll_days = cleaned_data.get('payroll_days')
                    if saved_payroll_days is None:
                        payroll_days = days_in_month - current_leaves
                        cleaned_data['payroll_days'] = max(0, payroll_days)
                    else:
                        cleaned_data['payroll_days'] = max(0, float(saved_payroll_days))
                elif relieving_date:
                    # Validate relieving_date falls in the selected payroll cycle.
                    if relieving_date < cycle_start or relieving_date > cycle_end:
                        self.add_error('relieving_date', f'Relieving date must be between {cycle_start.strftime("%d-%b-%Y")} and {cycle_end.strftime("%d-%b-%Y")}.')
                    else:
                        # Calculate payroll days from cycle start to relieving date.
                        payroll_days = ((relieving_date - cycle_start).days + 1) - current_leaves
                        if payroll_days < 0:
                            payroll_days = 0
                        cleaned_data['payroll_days'] = payroll_days
                        # Store the relieving_date in cleaned_data for later use
                        cleaned_data['relieving_date'] = relieving_date
                else:
                    # No relieving date, use normal calculation (full month)
                    payroll_days = days_in_month - current_leaves
                    cleaned_data['payroll_days'] = max(0, payroll_days)
                
                # 5. Fetch Active Pay for the determined period
                from .models import EmployeePay
                from datetime import date as dt_date
                active_pay = EmployeePay.get_active_pay(employee, cycle_end)
                
                # If files were uploaded, we override the CTC to match the file's month
                # If it's manual and CTC is missing, we fill it.
                if active_pay and (files or not cleaned_data.get('ctc')):
                    cleaned_data['ctc'] = active_pay.salary

            except (ValueError, TypeError):
                pass

        ctc = cleaned_data.get('ctc')
        # Only calculate if not provided
        if ctc:
            monthly = float(ctc) / 12.0
            if not cleaned_data.get('basic_salary'):
                cleaned_data['basic_salary'] = monthly * 0.5
            if not cleaned_data.get('hra'):
                cleaned_data['hra'] = monthly * 0.3
            if not cleaned_data.get('travel_allowance'):
                cleaned_data['travel_allowance'] = monthly * 0.1
            if not cleaned_data.get('other_allowances'):
                cleaned_data['other_allowances'] = monthly * 0.1
            if not cleaned_data.get('medical'):
                cleaned_data['medical'] = 0.0
        # Always truncate to 2 decimals for calculated fields
        for field in ['basic_salary', 'hra', 'travel_allowance', 'other_allowances']:
            value = cleaned_data.get(field)
            if value is not None:
                value_str = str(value)
                if '.' in value_str:
                    int_part, dec_part = value_str.split('.')
                    dec_part = dec_part[:2].ljust(2, '0')  # Always 2 digits
                    value_str = f"{int_part}.{dec_part}" if dec_part else int_part
                    cleaned_data[field] = value_str
                else:
                    cleaned_data[field] = value_str
        # Remove validation error for decimal places
        for field in ['basic_salary', 'hra', 'travel_allowance', 'other_allowances']:
            if field in self._errors:
                self._errors.pop(field)
        return cleaned_data

    additional_pay = forms.DecimalField(
        label='Additional Pay',
        min_value=0,
        required=False,
        initial=0.0,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'id': 'id_additional_pay', 'placeholder': '0.00'})
    )

    class Meta:
        model = Payslip
        fields = [
            'employee', 'month', 'year', 'payroll_days', 'leaves', 'basic_salary', 'hra', 'travel_allowance', 'medical', 'other_allowances', 'allowances', 'pf', 'pt', 'esi', 'health_insurance', 'tds', 'deductions', 'advance', 'additional_pay', 'relieving_date', 'net_salary'
        ]
        widgets = {
            'month': forms.Select(attrs={'class': 'form-control'}),
            'basic_salary': forms.HiddenInput(),
            'hra': forms.HiddenInput(),
            'travel_allowance': forms.HiddenInput(),
            'medical': forms.HiddenInput(),
            'other_allowances': forms.HiddenInput(),
            'allowances': forms.NumberInput(attrs={'class': 'form-control'}),
            'pf': forms.NumberInput(attrs={'class': 'form-control'}),
            'pt': forms.NumberInput(attrs={'class': 'form-control'}),
            'esi': forms.HiddenInput(),
            'health_insurance': forms.HiddenInput(),
            'tds': forms.NumberInput(attrs={'class': 'form-control'}),
            'deductions': forms.NumberInput(attrs={'class': 'form-control'}),
            'advance': forms.NumberInput(attrs={'class': 'form-control'}),
            'net_salary': forms.NumberInput(attrs={'class': 'form-control'}),
        }

class PayslipItemForm(forms.ModelForm):
    class Meta:
        model = PayslipItem
        fields = ['item_type', 'name', 'amount']
        widgets = {
            'item_type': forms.Select(attrs={'class': 'form-control'}),
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control'}),
        }

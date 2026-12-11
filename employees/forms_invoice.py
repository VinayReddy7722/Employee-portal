from django import forms
from django.forms import inlineformset_factory
from .models import (
    Company, CompanyLocation, CompanyBankAccount,
    CompanySignatory, ServiceCatalog, TaxInvoice, TaxInvoiceLineItem
)


class CompanyLocationForm(forms.ModelForm):
    class Meta:
        model = CompanyLocation
        fields = ['location_name', 'address', 'city', 'state', 'state_code', 'gstin', 'is_primary']
        widgets = {
            'location_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Hyderabad HQ'}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Full street address'}),
            'city': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Hyderabad'}),
            'state': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Telangana'}),
            'state_code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 36'}),
            'gstin': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 36AAQCM0105M1ZC'}),
            'is_primary': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class CompanyBankAccountForm(forms.ModelForm):
    class Meta:
        model = CompanyBankAccount
        fields = ['bank_name', 'account_number', 'ifsc_code', 'branch_name', 'is_default']
        widgets = {
            'bank_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. ICICI BANK LTD'}),
            'account_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 059805005550'}),
            'ifsc_code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. ICIC0000598'}),
            'branch_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. MIND SPACE, Hyderabad-81'}),
            'is_default': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class CompanySignatoryForm(forms.ModelForm):
    class Meta:
        model = CompanySignatory
        fields = ['name', 'designation', 'signature_image', 'is_default']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. R N HARI BABU'}),
            'designation': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Manager - Operations'}),
            'signature_image': forms.FileInput(attrs={'class': 'form-control'}),
            'is_default': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class ServiceCatalogForm(forms.ModelForm):
    class Meta:
        model = ServiceCatalog
        fields = ['service_name', 'sac_code', 'default_tax_rate', 'description']
        widgets = {
            'service_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Monthly Payroll Fee'}),
            'sac_code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 998513'}),
            'default_tax_rate': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }


class TaxInvoiceForm(forms.ModelForm):
    class Meta:
        model = TaxInvoice
        fields = [
            'invoice_number', 'period_of_invoice', 'invoice_date', 'due_date',
            'supplier_company', 'supplier_location',
            'recipient_company', 'recipient_location',
            'place_of_supply', 'bank_account', 'signatory', 'reverse_charge'
        ]
        widgets = {
            'invoice_number': forms.TextInput(attrs={'class': 'form-control'}),
            'period_of_invoice': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. August 2026'}),
            'invoice_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'supplier_company': forms.Select(attrs={'class': 'form-select'}),
            'supplier_location': forms.Select(attrs={'class': 'form-select'}),
            'recipient_company': forms.Select(attrs={'class': 'form-select'}),
            'recipient_location': forms.Select(attrs={'class': 'form-select'}),
            'place_of_supply': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Bengaluru'}),
            'bank_account': forms.Select(attrs={'class': 'form-select'}),
            'signatory': forms.Select(attrs={'class': 'form-select'}),
            'reverse_charge': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class TaxInvoiceLineItemForm(forms.ModelForm):
    class Meta:
        model = TaxInvoiceLineItem
        fields = [
            'service', 'description', 'sac_code', 'candidate_name',
            'designation', 'date_of_joining', 'days_worked',
            'monthly_ctc', 'payroll_fee_rate', 'fee_amount', 'tax_rate'
        ]
        widgets = {
            'service': forms.Select(attrs={'class': 'form-select service-select'}),
            'description': forms.TextInput(attrs={'class': 'form-control'}),
            'sac_code': forms.TextInput(attrs={'class': 'form-control'}),
            'candidate_name': forms.TextInput(attrs={'class': 'form-control'}),
            'designation': forms.TextInput(attrs={'class': 'form-control'}),
            'date_of_joining': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'days_worked': forms.NumberInput(attrs={'class': 'form-control'}),
            'monthly_ctc': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'payroll_fee_rate': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'fee_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'tax_rate': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
        }


TaxInvoiceLineItemFormSet = inlineformset_factory(
    TaxInvoice,
    TaxInvoiceLineItem,
    form=TaxInvoiceLineItemForm,
    extra=1,
    can_delete=True
)

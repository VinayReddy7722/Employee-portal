import os
from datetime import date
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.core.mail import EmailMessage
from django.conf import settings
from io import BytesIO
from django.db.models import Q

from .models import (
    Company, CompanyLocation, CompanyBankAccount,
    CompanySignatory, ServiceCatalog, TaxInvoice, TaxInvoiceLineItem, Employee,
    CompanyBillingService
)
from .forms_invoice import (
    CompanyLocationForm, CompanyBankAccountForm, CompanySignatoryForm,
    ServiceCatalogForm, TaxInvoiceForm, TaxInvoiceLineItemFormSet
)
from .invoice_utils import (
    generate_invoice_number, calculate_and_update_invoice, convert_number_to_words_indian,
    sync_tax_invoice_to_finance_invoice
)


def is_admin_or_hr(user):
    return user.is_authenticated and (user.is_superuser or user.is_staff or getattr(user, 'is_internal', False))


@login_required
@user_passes_test(is_admin_or_hr)
def organization_profile(request):
    """
    Dedicated view for managing 'Our Company Profile' (Locations, GSTINs, Bank Accounts, Signatories, SAC codes).
    """
    our_company = Company.objects.filter(is_internal_company=True).first()
    if not our_company:
        # Create default organization if not present
        our_company = Company.objects.create(
            company_name="MLOPS SOLUTIONS PRIVATE LIMITED",
            location="5th Floor, 16, Bizness Square, Laxmi Cyber City, Whitefields, HITEC City, Hyderabad, Telangana 500081",
            cin_number="U72900TG2022PTC164921",
            pan_number="AAQCM0105M",
            is_internal_company=True
        )

    # Ensure default location exists
    if not our_company.locations.exists():
        CompanyLocation.objects.create(
            company=our_company,
            location_name="Hyderabad HQ",
            address="5th Floor, 16, Bizness Square, Laxmi Cyber City, Whitefields, HITEC City",
            city="Hyderabad",
            state="Telangana",
            state_code="36",
            gstin="36AAQCM0105M1ZC",
            is_primary=True
        )

    # Ensure default bank account exists
    if not our_company.bank_accounts.exists():
        CompanyBankAccount.objects.create(
            company=our_company,
            bank_name="ICICI BANK LTD",
            account_number="059805005550",
            ifsc_code="ICIC0000598",
            branch_name="MIND SPACE, Hyderabad-81",
            is_default=True
        )

    # Ensure default signatory exists
    if not our_company.signatories.exists():
        CompanySignatory.objects.create(
            company=our_company,
            name="R N HARI BABU",
            designation="Manager - Operations",
            is_default=True
        )

    # Ensure default SAC Service exists
    if not ServiceCatalog.objects.exists():
        ServiceCatalog.objects.create(
            service_name="Monthly Payroll Fee",
            sac_code="998513",
            default_tax_rate=18.00,
            description="Monthly payroll fee / contract staffing service charges"
        )

    locations = our_company.locations.all()
    bank_accounts = our_company.bank_accounts.all()
    signatories = our_company.signatories.all()
    services = ServiceCatalog.objects.all()

    location_form = CompanyLocationForm()
    bank_form = CompanyBankAccountForm()
    signatory_form = CompanySignatoryForm()
    service_form = ServiceCatalogForm()

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "update_company":
            our_company.company_name = request.POST.get("company_name", our_company.company_name)
            our_company.cin_number = request.POST.get("cin_number", our_company.cin_number)
            our_company.pan_number = request.POST.get("pan_number", our_company.pan_number)
            our_company.location = request.POST.get("location", our_company.location)
            our_company.save()
            messages.success(request, "Company details updated successfully!")

        elif action == "add_location":
            form = CompanyLocationForm(request.POST)
            if form.is_valid():
                loc = form.save(commit=False)
                loc.company = our_company
                loc.save()
                messages.success(request, f"Location '{loc.location_name}' added successfully!")

        elif action == "add_bank":
            form = CompanyBankAccountForm(request.POST)
            if form.is_valid():
                bank = form.save(commit=False)
                bank.company = our_company
                bank.save()
                messages.success(request, f"Bank Account '{bank.bank_name}' added successfully!")

        elif action == "add_signatory":
            form = CompanySignatoryForm(request.POST, request.FILES)
            if form.is_valid():
                sig = form.save(commit=False)
                sig.company = our_company
                sig.save()
                messages.success(request, f"Signatory '{sig.name}' added successfully!")

        elif action == "add_service":
            form = ServiceCatalogForm(request.POST)
            if form.is_valid():
                srv = form.save()
                messages.success(request, f"Service '{srv.service_name}' (SAC: {srv.sac_code}) added!")

        elif action == "edit_location":
            loc_id = request.POST.get("location_id")
            loc = get_object_or_404(CompanyLocation, id=loc_id, company=our_company)
            form = CompanyLocationForm(request.POST, instance=loc)
            if form.is_valid():
                form.save()
                messages.success(request, f"Location '{loc.location_name}' updated successfully!")

        elif action == "delete_location":
            loc_id = request.POST.get("location_id")
            loc = get_object_or_404(CompanyLocation, id=loc_id, company=our_company)
            name = loc.location_name
            loc.delete()
            messages.success(request, f"Location '{name}' deleted successfully!")

        elif action == "edit_bank":
            bank_id = request.POST.get("bank_id")
            bank = get_object_or_404(CompanyBankAccount, id=bank_id, company=our_company)
            form = CompanyBankAccountForm(request.POST, instance=bank)
            if form.is_valid():
                form.save()
                messages.success(request, f"Bank Account '{bank.bank_name}' updated successfully!")

        elif action == "delete_bank":
            bank_id = request.POST.get("bank_id")
            bank = get_object_or_404(CompanyBankAccount, id=bank_id, company=our_company)
            name = bank.bank_name
            bank.delete()
            messages.success(request, f"Bank Account '{name}' deleted successfully!")

        elif action == "edit_signatory":
            sig_id = request.POST.get("signatory_id")
            sig = get_object_or_404(CompanySignatory, id=sig_id, company=our_company)
            form = CompanySignatoryForm(request.POST, request.FILES, instance=sig)
            if form.is_valid():
                form.save()
                messages.success(request, f"Signatory '{sig.name}' updated successfully!")

        elif action == "delete_signatory":
            sig_id = request.POST.get("signatory_id")
            sig = get_object_or_404(CompanySignatory, id=sig_id, company=our_company)
            name = sig.name
            sig.delete()
            messages.success(request, f"Signatory '{name}' deleted successfully!")

        elif action == "edit_service":
            srv_id = request.POST.get("service_id")
            srv = get_object_or_404(ServiceCatalog, id=srv_id)
            form = ServiceCatalogForm(request.POST, instance=srv)
            if form.is_valid():
                form.save()
                messages.success(request, f"Service '{srv.service_name}' updated successfully!")

        elif action == "delete_service":
            srv_id = request.POST.get("service_id")
            srv = get_object_or_404(ServiceCatalog, id=srv_id)
            name = srv.service_name
            srv.delete()
            messages.success(request, f"Service '{name}' deleted successfully!")

        return redirect("organization_profile")

    context = {
        "company": our_company,
        "locations": locations,
        "bank_accounts": bank_accounts,
        "signatories": signatories,
        "services": services,
        "location_form": location_form,
        "bank_form": bank_form,
        "signatory_form": signatory_form,
        "service_form": service_form,
    }
    return render(request, "invoices/organization_profile.html", context)


@login_required
@user_passes_test(is_admin_or_hr)
def tax_invoice_list(request):
    """
    Lists all generated Tax Invoices.
    """
    invoices = TaxInvoice.objects.select_related('supplier_company', 'recipient_company', 'recipient_location').all()
    context = {"invoices": invoices}
    return render(request, "invoices/tax_invoice_list.html", context)


@login_required
@user_passes_test(is_admin_or_hr)
def tax_invoice_create(request):
    """
    Create a new Tax Invoice.
    """
    our_company = Company.objects.filter(is_internal_company=True).first()
    client_companies = Company.objects.filter(is_internal_company=False)

    if request.method == "POST":
        form = TaxInvoiceForm(request.POST)
        formset = TaxInvoiceLineItemFormSet(request.POST)
        if form.is_valid() and formset.is_valid():
            invoice = form.save(commit=False)
            if not invoice.created_by and hasattr(request.user, 'employee_id'):
                invoice.created_by = request.user
            invoice.save()
            formset.instance = invoice
            formset.save()

            # Perform automatic tax calculations (Same State vs Different State)
            calculate_and_update_invoice(invoice)
            messages.success(request, f"Tax Invoice {invoice.invoice_number} created successfully!")
            return redirect("tax_invoice_detail", pk=invoice.pk)
    else:
        # Pre-fill default values
        default_number = generate_invoice_number()
        today = date.today()
        period_str = today.strftime("%B %Y")

        default_supplier_loc = our_company.locations.filter(is_primary=True).first() if our_company else None
        default_bank = our_company.bank_accounts.filter(is_default=True).first() if our_company else None
        default_sig = our_company.signatories.filter(is_default=True).first() if our_company else None

        initial = {
            'invoice_number': default_number,
            'period_of_invoice': period_str,
            'invoice_date': today,
            'supplier_company': our_company,
            'supplier_location': default_supplier_loc,
            'bank_account': default_bank,
            'signatory': default_sig,
        }
        form = TaxInvoiceForm(initial=initial)
        formset = TaxInvoiceLineItemFormSet()

    context = {
        "form": form,
        "formset": formset,
        "our_company": our_company,
        "client_companies": client_companies,
    }
    return render(request, "invoices/tax_invoice_form.html", context)


@login_required
@user_passes_test(is_admin_or_hr)
def tax_invoice_detail(request, pk):
    """
    Renders Tax Invoice matching the exact reference sample invoice layout.
    """
    invoice = get_object_or_404(
        TaxInvoice.objects.select_related(
            'supplier_company', 'supplier_location',
            'recipient_company', 'recipient_location',
            'bank_account', 'signatory'
        ).prefetch_related('line_items__service'),
        pk=pk
    )

    line_items = invoice.line_items.select_related("service").all()
    has_non_sourcing = any(not item.is_sourcing for item in line_items)
    has_rate_card = any(item.billing_type == 'rate_card' for item in line_items)
    has_non_rate_card = any(item.billing_type != 'rate_card' for item in line_items)

    context = {
        "invoice": invoice,
        "line_items": line_items,
        "has_non_sourcing": has_non_sourcing,
        "has_rate_card": has_rate_card,
        "has_non_rate_card": has_non_rate_card,
    }
    return render(request, "invoices/tax_invoice_detail.html", context)


@login_required
@user_passes_test(is_admin_or_hr)
def tax_invoice_pdf(request, pk):
    """
    Generates and returns PDF for the Tax Invoice.
    """
    invoice = get_object_or_404(
        TaxInvoice.objects.select_related(
            'supplier_company', 'supplier_location',
            'recipient_company', 'recipient_location',
            'bank_account', 'signatory'
        ).prefetch_related('line_items__service'),
        pk=pk
    )

    line_items = invoice.line_items.select_related("service").all()
    has_non_sourcing = any(not item.is_sourcing for item in line_items)
    has_rate_card = any(item.billing_type == 'rate_card' for item in line_items)
    has_non_rate_card = any(item.billing_type != 'rate_card' for item in line_items)

    context = {
        "invoice": invoice,
        "line_items": line_items,
        "has_non_sourcing": has_non_sourcing,
        "has_rate_card": has_rate_card,
        "has_non_rate_card": has_non_rate_card,
        "auto_print": request.GET.get("print") == "1",
    }
    html_string = render_to_string("invoices/tax_invoice_pdf_template.html", context)

    if context["auto_print"]:
        return HttpResponse(html_string)

    safe_filename = f"Tax_Invoice_{invoice.invoice_number.replace('/', '_')}.pdf"

    from xhtml2pdf import pisa
    result_buffer = BytesIO()
    pisa_status = pisa.CreatePDF(html_string, dest=result_buffer)
    pdf_bytes = result_buffer.getvalue()

    if pdf_bytes:
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'
        return response

    return HttpResponse("Failed to generate PDF.", status=500)


@login_required
@user_passes_test(is_admin_or_hr)
def tax_invoice_send_email(request, pk):
    """
    Sends invoice via no-reply mail directly to recipient contacts with attached PDF.
    """
    invoice = get_object_or_404(TaxInvoice, pk=pk)
    recipient_company = invoice.recipient_company

    if request.method == "POST":
        custom_email = request.POST.get('custom_email', '').strip()
        selected_email = request.POST.get('contact_email', '').strip()
        to_email = custom_email if custom_email else selected_email
        
        if not to_email:
            messages.error(request, "Please provide a valid email address.")
            return redirect("tax_invoice_detail", pk=invoice.pk)
    else:
        messages.error(request, "Invalid request method.")
        return redirect("tax_invoice_detail", pk=invoice.pk)

    # Render PDF content
    line_items = list(invoice.line_items.select_related("service").all())
    html_string = render_to_string("invoices/tax_invoice_pdf_template.html", {
        "invoice": invoice,
        "line_items": line_items,
        "has_non_sourcing": any(not item.is_sourcing for item in line_items),
        "has_rate_card": any(item.billing_type == 'rate_card' for item in line_items),
        "has_non_rate_card": any(item.billing_type != 'rate_card' for item in line_items),
        "auto_print": False,
    })

    pdf_data = None
    pdf_error = None
    try:
        from xhtml2pdf import pisa
        result_buffer = BytesIO()
        pisa_status = pisa.CreatePDF(html_string, dest=result_buffer)
        pdf_data = result_buffer.getvalue()
        if not pdf_data:
            pdf_error = "xhtml2pdf produced empty PDF"
    except Exception as e:
        pdf_error = str(e)
        import logging
        logging.getLogger(__name__).error(f"PDF generation failed for invoice {invoice.invoice_number}: {e}")

    subject = f"Tax Invoice {invoice.invoice_number} from {invoice.supplier_company.company_name}"
    period_line = f" for the period {invoice.period_of_invoice}" if invoice.period_of_invoice else ""
    body = f"""Dear Team,

Please find attached Tax Invoice {invoice.invoice_number}{period_line}.

Total Invoice Amount: Rs. {invoice.total_amount:,.2f}
({invoice.amount_in_words})

Regards,
Finance & Accounts Team
{invoice.supplier_company.company_name}
"""

    email = EmailMessage(
        subject=subject,
        body=body,
        from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'no-reply@mlopssol.com'),
        to=[to_email],
    )

    if pdf_data:
        filename = f"Invoice_{invoice.invoice_number.replace('/', '_')}.pdf"
        email.attach(filename, pdf_data, 'application/pdf')

    try:
        email.send(fail_silently=False)
        invoice.status = 'sent'
        invoice.sent_at = date.today()
        invoice.save()
        if pdf_data:
            messages.success(request, f"Invoice {invoice.invoice_number} with PDF attachment successfully sent to {to_email}!")
        else:
            messages.warning(request, f"Invoice {invoice.invoice_number} sent to {to_email} WITHOUT PDF attachment. PDF generation error: {pdf_error}")
    except Exception as ex:
        messages.error(request, f"Failed to send email: {str(ex)}")

    return redirect("tax_invoice_detail", pk=invoice.pk)


@login_required
@user_passes_test(is_admin_or_hr)
def raise_invoice(request):
    """
    Simplified 'Raise Invoice' form:
    Select Client -> Location -> add employees with service description & days worked.
    On submit, auto-generates the full TaxInvoice with line items and tax calculations.
    """
    from datetime import date as dt_date
    from decimal import Decimal
    import json

    our_company = Company.objects.filter(is_internal_company=True).first()
    client_companies = Company.objects.filter(is_internal_company=False).order_by('company_name')
    services = ServiceCatalog.objects.all()

    if request.method == "POST":
        client_id = request.POST.get('client_company')
        location_id = request.POST.get('client_location')
        period_start_str = request.POST.get('period_start', '')
        period_end_str = request.POST.get('period_end', '')
        invoice_date_str = request.POST.get('invoice_date', '')

        # Build period string from date range
        p_start = None
        p_end = None
        period = ''
        try:
            if period_start_str:
                p_start = dt_date.fromisoformat(period_start_str)
            if period_end_str:
                p_end = dt_date.fromisoformat(period_end_str)
            if p_start and p_end:
                if p_start.month == p_end.month and p_start.year == p_end.year:
                    period = f"{p_start.strftime('%d %b')} - {p_end.strftime('%d %b %Y')}"
                else:
                    period = f"{p_start.strftime('%d %b %Y')} - {p_end.strftime('%d %b %Y')}"
        except (ValueError, TypeError):
            period = ''
            p_start = None
            p_end = None

        # Parse invoice date
        try:
            invoice_date = dt_date.fromisoformat(invoice_date_str)
        except (ValueError, TypeError):
            invoice_date = dt_date.today()

        client_company = Company.objects.filter(pk=client_id).first()
        client_location = CompanyLocation.objects.filter(pk=location_id).first()

        if not client_company or not client_location or not our_company:
            messages.error(request, "Please select a valid client and location.")
            return redirect("raise_invoice")

        # Get supplier defaults
        supplier_location = our_company.locations.filter(is_primary=True).first() or our_company.locations.first()
        default_bank = our_company.bank_accounts.filter(is_default=True).first()
        default_signatory = our_company.signatories.filter(is_default=True).first()

        if not supplier_location:
            messages.error(request, "Please configure your organization's location in Org Settings first.")
            return redirect("raise_invoice")

        # Use user-provided invoice number or auto-generate
        custom_invoice_number = request.POST.get('invoice_number', '').strip()
        invoice_number = custom_invoice_number if custom_invoice_number else generate_invoice_number()

        # Create TaxInvoice
        invoice = TaxInvoice.objects.create(
            invoice_number=invoice_number,
            period_of_invoice=period or invoice_date.strftime("%B %Y"),
            invoice_date=invoice_date,
            supplier_company=our_company,
            supplier_location=supplier_location,
            recipient_company=client_company,
            recipient_location=client_location,
            place_of_supply=client_location.city,
            bank_account=default_bank,
            signatory=default_signatory,
            reverse_charge=False,
            status='draft',
            created_by=request.user if hasattr(request.user, 'pk') else None,
        )

        # Parse employee rows from POST
        employee_ids = request.POST.getlist('employee_id[]')
        service_ids = request.POST.getlist('service_id[]')
        
        # Depending on billing type, we might receive different inputs
        days_list = request.POST.getlist('days_worked[]')
        hours_list = request.POST.getlist('hours_worked[]')
        rate_list = request.POST.getlist('rate_per_hour[]')
        
        company_billing_type = client_company.billing_type
        default_fee_rate = client_company.payroll_fee_percentage or Decimal('0.00')

        for i, emp_id in enumerate(employee_ids):
            if not emp_id:
                continue
            try:
                emp = Employee.objects.get(pk=emp_id)
            except Employee.DoesNotExist:
                continue

            service_id = service_ids[i] if i < len(service_ids) else None
            
            # Look up per-service billing config from CompanyBillingService
            billing_config = None
            if service_id and str(service_id).startswith('bs_'):
                bs_id = str(service_id).replace('bs_', '')
                billing_config = CompanyBillingService.objects.filter(pk=bs_id).first()
                if billing_config:
                    service = billing_config.service
            elif service_id and str(service_id).startswith('srv_'):
                srv_id = str(service_id).replace('srv_', '')
                service = ServiceCatalog.objects.filter(pk=srv_id).first()
            elif service_id:
                # Fallback for old data or if prefix wasn't used
                service = ServiceCatalog.objects.filter(pk=service_id).first()
                billing_config = CompanyBillingService.objects.filter(
                    company=client_company, service=service
                ).first()
            
            desc = service.service_name if service else "Services Provided"
            sac = service.sac_code if service else "998513"
            tax_rate = service.default_tax_rate if service else Decimal('18.00')

            # Use per-service config if available, otherwise fall back to company-level defaults
            if billing_config:
                item_billing_type = billing_config.billing_type
                fee_rate = billing_config.payroll_fee_percentage or Decimal('0.00')
            else:
                item_billing_type = company_billing_type
                fee_rate = default_fee_rate

            # Get employee CTC from Employee.ctc or latest EmployeePay
            # Use get_salary_for_month to handle mid-month salary hikes (blended CTC)
            from .models import EmployeePay
            pay = EmployeePay.objects.filter(employee=emp).first()

            # Attempt to get blended salary for the invoice period
            pay_res = None
            target_date = p_start or invoice_date
            if target_date:
                pay_res = EmployeePay.get_salary_for_month(emp, target_date.year, target_date.month)
                if pay_res and pay_res.get('active_pay'):
                    pay = pay_res['active_pay']
            
            monthly_ctc = Decimal('0.00')
            fee_amount = Decimal('0.00')
            rate_per_hour = None
            hours_worked = None
            days = 0
            is_sourcing = ('sourcing' in (desc or '').lower()) or getattr(emp, 'is_full_time', False)

            if is_sourcing:
                # Sourcing Charges: Always percentage-based, fee is % of Annual CTC, GST on fee only
                item_billing_type = 'percentage'
                days = 0

                # Look up sourcing config from company if available
                sourcing_bs = CompanyBillingService.objects.filter(
                    company=client_company,
                    service__service_name__icontains='sourcing'
                ).first()
                if sourcing_bs:
                    if not billing_config or 'sourcing' not in (billing_config.service.service_name or '').lower():
                        service = sourcing_bs.service
                        desc = service.service_name
                        sac = service.sac_code
                        tax_rate = service.default_tax_rate
                    if not fee_rate or fee_rate == Decimal('0.00'):
                        fee_rate = sourcing_bs.payroll_fee_percentage or Decimal('8.33')
                elif not fee_rate or fee_rate == Decimal('0.00'):
                    fee_rate = Decimal('8.33')

                annual_ctc = Decimal(str(emp.ctc or (pay.salary if pay else 0) or 0))
                monthly_ctc = annual_ctc
                fee_amount = (monthly_ctc * fee_rate / Decimal('100.00')).quantize(Decimal('0.01'))
            elif item_billing_type == 'rate_card':
                # Rate card calculation
                h_worked_str = hours_list[i] if i < len(hours_list) and hours_list[i] else '0'
                r_hour_str = rate_list[i] if i < len(rate_list) and rate_list[i] else '0'
                
                hours_worked = Decimal(h_worked_str)
                rate_per_hour = Decimal(r_hour_str)
                
                # Monthly CTC / Basic Value is Hours * Rate
                monthly_ctc = (hours_worked * rate_per_hour).quantize(Decimal('0.01'))
                # In rate card, the entire basic value is the taxable fee amount
                fee_amount = monthly_ctc
                fee_rate = Decimal('0.00')
                days = 0
            else:
                # Percentage calculation (Monthly Payroll Fee / Contract Staffing)
                days = int(days_list[i]) if i < len(days_list) and days_list[i] else 31

                # Use blended salary from get_salary_for_month (handles mid-month hikes)
                if pay_res and pay_res.get('active_pay'):
                    annual_ctc = Decimal(str(pay_res['annual_ctc']))
                    base_monthly = Decimal(str(pay_res['monthly_salary']))
                else:
                    annual_ctc = Decimal(str(emp.ctc or (pay.salary if pay else 0) or 0))
                    base_monthly = annual_ctc / Decimal('12.0')

                # Prorate based on days worked (assuming 31-day billing cycle)
                if days < 31:
                    monthly_ctc = ((base_monthly / Decimal('31.0')) * Decimal(str(days))).quantize(Decimal('0.01'))
                else:
                    monthly_ctc = base_monthly.quantize(Decimal('0.01'))
                
                # Calculate fee
                fee_amount = (monthly_ctc * fee_rate / Decimal('100.00')).quantize(Decimal('0.01'))

            TaxInvoiceLineItem.objects.create(
                invoice=invoice,
                service=service,
                description=desc,
                sac_code=sac,
                candidate_name=f"{emp.first_name} {emp.last_name}".strip(),
                designation=emp.designation or ("FT Candidate" if getattr(emp, 'is_full_time', False) else ""),
                date_of_joining=emp.date_of_joining,
                days_worked=days,
                billing_type=item_billing_type,
                monthly_ctc=monthly_ctc,
                payroll_fee_rate=fee_rate,
                rate_per_hour=rate_per_hour,
                hours_worked=hours_worked,
                fee_amount=fee_amount,
                tax_rate=tax_rate,
            )

        # Auto-calculate all taxes (IGST vs CGST/SGST)
        calculate_and_update_invoice(invoice)

        # FT Candidates / Sourcing-only invoices don't have a billing period
        if invoice.is_sourcing_only:
            invoice.period_of_invoice = ''
            invoice.save(update_fields=['period_of_invoice'])

        # Sync to main finance Invoice model so it appears in the Invoices list
        sync_tax_invoice_to_finance_invoice(invoice)

        messages.success(request, f"Tax Invoice {invoice.invoice_number} raised successfully!")
        return redirect("tax_invoice_detail", pk=invoice.pk)

    # GET - render form
    today = dt_date.today()
    # Default period: 1st to last day of current month
    import calendar
    last_day = calendar.monthrange(today.year, today.month)[1]
    default_start = dt_date(today.year, today.month, 1)
    default_end = dt_date(today.year, today.month, last_day)
    next_invoice_number = generate_invoice_number()
    context = {
        "our_company": our_company,
        "client_companies": client_companies,
        "services": services,
        "today": today.isoformat(),
        "default_period_start": default_start.isoformat(),
        "default_period_end": default_end.isoformat(),
        "next_invoice_number": next_invoice_number,
    }
    return render(request, "invoices/raise_invoice.html", context)


@login_required
def api_company_locations(request, company_id):
    """
    AJAX API: Returns all locations for a given company as JSON.
    """
    company = get_object_or_404(Company, id=company_id)
    loc_qs = CompanyLocation.objects.filter(company_id=company_id)
    
    # If no CompanyLocation exists, but company has location text, ensure a default location exists
    if not loc_qs.exists() and company.location and company.location.strip():
        city_guess = company.location.split(',')[0].strip() or 'Head Office'
        CompanyLocation.objects.create(
            company=company,
            location_name='Head Office',
            city=city_guess,
            state='',
            state_code='00',
            address=company.location.strip(),
            is_primary=True
        )
        loc_qs = CompanyLocation.objects.filter(company_id=company_id)

    locations = []
    for loc in loc_qs:
        label_parts = []
        if loc.location_name:
            label_parts.append(loc.location_name)
        if loc.city:
            label_parts.append(loc.city)
        if loc.state:
            label_parts.append(loc.state)
        display_name = " - ".join(label_parts) if label_parts else (loc.address or f"Location #{loc.id}")
        locations.append({
            'id': loc.id,
            'location_name': loc.location_name,
            'city': loc.city,
            'state': loc.state,
            'state_code': loc.state_code,
            'gstin': loc.gstin,
            'is_primary': loc.is_primary,
            'address': loc.address,
            'display_name': display_name
        })
    
    # Get per-service billing configs
    billing_services = CompanyBillingService.objects.filter(company=company).select_related('service')
    billing_services_data = []
    for bs in billing_services:
        billing_services_data.append({
            'bs_id': bs.id,
            'service_id': bs.service_id,
            'service_name': bs.service.service_name,
            'sac_code': bs.service.sac_code,
            'billing_type': bs.billing_type,
            'payroll_fee_percentage': float(bs.payroll_fee_percentage or 0.00),
        })
    
    data = {
        'billing_type': company.billing_type,
        'payroll_fee_percentage': float(company.payroll_fee_percentage or 0.00),
        'billing_services': billing_services_data,
        'locations': locations
    }
    return JsonResponse(data, safe=False)


@login_required
def api_company_location_employees(request, company_id, location_id):
    """
    AJAX API: Returns employees assigned to a company+location via EmployeeProject.
    Falls back to all company employees if no location-specific assignments exist.
    """
    from .models import EmployeeProject, EmployeePay, Timesheet
    from datetime import datetime, date as dt_date

    # Parse date range if provided
    start_date_str = request.GET.get('start_date', '')
    end_date_str = request.GET.get('end_date', '')
    filter_start = None
    filter_end = None
    if start_date_str and end_date_str:
        try:
            filter_start = dt_date.fromisoformat(start_date_str)
            filter_end = dt_date.fromisoformat(end_date_str)
        except (ValueError, TypeError):
            pass

    # Fallback: parse old period format if date range not provided
    if not filter_start or not filter_end:
        period = request.GET.get('period', '')
        if period:
            try:
                dt = datetime.strptime(period.strip(), "%B %Y")
                import calendar
                last_day = calendar.monthrange(dt.year, dt.month)[1]
                filter_start = dt_date(dt.year, dt.month, 1)
                filter_end = dt_date(dt.year, dt.month, last_day)
            except ValueError:
                pass

    # Strictly fetch only employees assigned to this exact company & location combination
    assignments = EmployeeProject.objects.filter(
        project__company_id=company_id,
        location_id=location_id,
        status='active'
    ).select_related('employee').distinct()

    seen_ids = set()
    employees = []
    for a in assignments:
        emp = a.employee
        if emp.pk in seen_ids:
            continue
        seen_ids.add(emp.pk)

        pay = EmployeePay.objects.filter(employee=emp).first()
        rate_per_hour = 0.0
        annual_ctc = 0.0
        monthly_ctc = 0.0
        if filter_start:
            pay_res = EmployeePay.get_salary_for_month(emp, filter_start.year, filter_start.month)
            if pay_res and pay_res.get('active_pay'):
                pay = pay_res['active_pay']
                annual_ctc = float(pay_res['annual_ctc'])
                monthly_ctc = float(pay_res['monthly_salary'])
                if pay and pay.rate_card:
                    try:
                        rate_per_hour = float(pay.rate_card)
                    except ValueError:
                        rate_per_hour = 0.0
        elif pay:
            salary_val = float(pay.salary)
            annual_ctc = salary_val
            # Always treat as annual CTC as requested by the user
            base_monthly = salary_val / 12.0
            monthly_ctc = base_monthly
            
            # Parse rate card value for Rate Card billing
            if pay.rate_card:
                try:
                    rate_per_hour = float(pay.rate_card)
                except ValueError:
                    rate_per_hour = 0.0
        else:
            monthly_ctc = 0.0
            annual_ctc = 0.0
            
        # Fetch total timesheet hours for the date range
        total_timesheet_hours = 0.0
        if filter_start and filter_end:
            timesheets = Timesheet.objects.filter(
                employee=emp,
                date__gte=filter_start,
                date__lte=filter_end,
                status='approved'
            )
            for ts in timesheets:
                total_timesheet_hours += float(ts.hours_worked or 0)

        employees.append({
            'id': emp.pk,
            'name': f"{emp.first_name} {emp.last_name}".strip(),
            'designation': emp.designation or a.role or "",
            'date_of_joining': emp.date_of_joining.isoformat() if emp.date_of_joining else "",
            'monthly_ctc': monthly_ctc,
            'annual_ctc': annual_ctc,
            'rate_per_hour': rate_per_hour,
            'total_timesheet_hours': total_timesheet_hours,
            'is_full_time': bool(getattr(emp, 'is_full_time', False)),
        })

    # Also fetch FT Candidates deployed to this company & location
    from .models import Employee
    ft_query = Employee.objects.filter(
        deployed_to_id=company_id,
        status='active'
    )
    if location_id:
        ft_query = ft_query.filter(Q(deployed_location_id=location_id) | Q(deployed_location__isnull=True))

    for emp in ft_query:
        if emp.pk in seen_ids:
            continue
        seen_ids.add(emp.pk)

        pay = EmployeePay.objects.filter(employee=emp).first()
        rate_per_hour = 0.0
        annual_ctc = 0.0
        monthly_ctc = 0.0
        if filter_start:
            pay_res = EmployeePay.get_salary_for_month(emp, filter_start.year, filter_start.month)
            if pay_res and pay_res.get('active_pay'):
                pay = pay_res['active_pay']
                annual_ctc = float(pay_res['annual_ctc'])
                monthly_ctc = float(pay_res['monthly_salary'])
                if pay and pay.rate_card:
                    try:
                        rate_per_hour = float(pay.rate_card)
                    except ValueError:
                        rate_per_hour = 0.0
        elif pay or emp.ctc:
            salary_val = float(emp.ctc or (pay.salary if pay else 0) or 0)
            annual_ctc = salary_val
            monthly_ctc = salary_val / 12.0 if salary_val else 0.0
            if pay and pay.rate_card:
                try:
                    rate_per_hour = float(pay.rate_card)
                except ValueError:
                    rate_per_hour = 0.0

        total_timesheet_hours = 0.0
        if filter_start and filter_end:
            timesheets = Timesheet.objects.filter(
                employee=emp,
                date__gte=filter_start,
                date__lte=filter_end,
                status='approved'
            )
            for ts in timesheets:
                total_timesheet_hours += float(ts.hours_worked or 0)

        employees.append({
            'id': emp.pk,
            'name': f"{emp.first_name} {emp.last_name}".strip(),
            'designation': emp.designation or "FT Candidate",
            'date_of_joining': emp.date_of_joining.isoformat() if emp.date_of_joining else "",
            'monthly_ctc': monthly_ctc,
            'annual_ctc': annual_ctc,
            'rate_per_hour': rate_per_hour,
            'total_timesheet_hours': total_timesheet_hours,
            'is_full_time': True,
        })

    return JsonResponse(employees, safe=False)

@login_required
@user_passes_test(is_admin_or_hr)
def tax_invoice_update(request, pk):
    """
    Edit a Tax Invoice using the same rich 'Raise Invoice' form.
    Pre-populates client, location, employees, services, and all line item data.
    """
    import json
    from datetime import date as dt_date
    from decimal import Decimal, ROUND_HALF_UP

    invoice = get_object_or_404(
        TaxInvoice.objects.select_related(
            'supplier_company', 'recipient_company', 'recipient_location'
        ).prefetch_related('line_items__service'),
        pk=pk
    )

    if invoice.status in ('cancelled',):
        messages.error(request, "Cancelled invoices cannot be edited.")
        return redirect("tax_invoice_detail", pk=invoice.pk)

    our_company = Company.objects.filter(is_internal_company=True).first()
    client_companies = Company.objects.filter(is_internal_company=False).order_by('company_name')
    services = ServiceCatalog.objects.all()

    if request.method == "POST":
        # Reuse the raise_invoice POST logic but update the existing invoice
        period_start_str = request.POST.get('period_start', '')
        period_end_str = request.POST.get('period_end', '')
        invoice_date_str = request.POST.get('invoice_date', '')
        client_id = request.POST.get('client_company')
        location_id = request.POST.get('client_location')

        # Build period string
        p_start = None
        p_end = None
        period = ''
        try:
            if period_start_str:
                p_start = dt_date.fromisoformat(period_start_str)
            if period_end_str:
                p_end = dt_date.fromisoformat(period_end_str)
            if p_start and p_end:
                if p_start.month == p_end.month and p_start.year == p_end.year:
                    period = f"{p_start.strftime('%d %b')} - {p_end.strftime('%d %b %Y')}"
                else:
                    period = f"{p_start.strftime('%d %b %Y')} - {p_end.strftime('%d %b %Y')}"
        except (ValueError, TypeError):
            period = ''
            p_start = None
            p_end = None

        try:
            invoice_date = dt_date.fromisoformat(invoice_date_str)
        except (ValueError, TypeError):
            invoice_date = dt_date.today()

        client_company = Company.objects.filter(pk=client_id).first()
        client_location = CompanyLocation.objects.filter(pk=location_id).first()

        if not client_company or not client_location or not our_company:
            messages.error(request, "Please select a valid client and location.")
            return redirect("tax_invoice_edit", pk=invoice.pk)

        supplier_location = our_company.locations.filter(is_primary=True).first() or our_company.locations.first()
        default_bank = our_company.bank_accounts.filter(is_default=True).first()
        default_signatory = our_company.signatories.filter(is_default=True).first()

        custom_invoice_number = request.POST.get('invoice_number', '').strip()

        # Update invoice header fields
        invoice.invoice_number = custom_invoice_number if custom_invoice_number else invoice.invoice_number
        invoice.period_of_invoice = period or invoice_date.strftime("%B %Y")
        invoice.invoice_date = invoice_date
        invoice.recipient_company = client_company
        invoice.recipient_location = client_location
        invoice.place_of_supply = client_location.city
        invoice.supplier_location = supplier_location
        invoice.bank_account = default_bank
        invoice.signatory = default_signatory
        invoice.save()

        # Delete old line items and recreate
        invoice.line_items.all().delete()

        # Parse employee rows from POST (same logic as raise_invoice)
        employee_ids = request.POST.getlist('employee_id[]')
        service_ids = request.POST.getlist('service_id[]')
        days_list = request.POST.getlist('days_worked[]')
        hours_list = request.POST.getlist('hours_worked[]')
        rate_list = request.POST.getlist('rate_per_hour[]')

        company_billing_type = client_company.billing_type
        default_fee_rate = client_company.payroll_fee_percentage or Decimal('0.00')

        from .models import EmployeePay

        for i, emp_id in enumerate(employee_ids):
            if not emp_id:
                continue
            try:
                emp = Employee.objects.get(pk=emp_id)
            except Employee.DoesNotExist:
                continue

            service_id = service_ids[i] if i < len(service_ids) else None
            service = None
            billing_config = None

            if service_id and str(service_id).startswith('bs_'):
                bs_id = str(service_id).replace('bs_', '')
                billing_config = CompanyBillingService.objects.filter(pk=bs_id).first()
                if billing_config:
                    service = billing_config.service
            elif service_id and str(service_id).startswith('srv_'):
                srv_id = str(service_id).replace('srv_', '')
                service = ServiceCatalog.objects.filter(pk=srv_id).first()
            elif service_id:
                service = ServiceCatalog.objects.filter(pk=service_id).first()
                billing_config = CompanyBillingService.objects.filter(
                    company=client_company, service=service
                ).first()

            desc = service.service_name if service else "Services Provided"
            sac = service.sac_code if service else "998513"
            tax_rate = service.default_tax_rate if service else Decimal('18.00')

            if billing_config:
                item_billing_type = billing_config.billing_type
                fee_rate = billing_config.payroll_fee_percentage or Decimal('0.00')
            else:
                item_billing_type = company_billing_type
                fee_rate = default_fee_rate

            pay = EmployeePay.objects.filter(employee=emp).first()
            pay_res = None
            target_date = p_start or invoice_date
            if target_date:
                pay_res = EmployeePay.get_salary_for_month(emp, target_date.year, target_date.month)
                if pay_res and pay_res.get('active_pay'):
                    pay = pay_res['active_pay']

            monthly_ctc = Decimal('0.00')
            fee_amount = Decimal('0.00')
            rate_per_hour = None
            hours_worked = None
            days = 0
            is_sourcing = ('sourcing' in (desc or '').lower()) or getattr(emp, 'is_full_time', False)

            if is_sourcing:
                item_billing_type = 'percentage'
                days = 0
                sourcing_bs = CompanyBillingService.objects.filter(
                    company=client_company,
                    service__service_name__icontains='sourcing'
                ).first()
                if sourcing_bs:
                    if not billing_config or 'sourcing' not in (billing_config.service.service_name or '').lower():
                        service = sourcing_bs.service
                        desc = service.service_name
                        sac = service.sac_code
                        tax_rate = service.default_tax_rate
                    if not fee_rate or fee_rate == Decimal('0.00'):
                        fee_rate = sourcing_bs.payroll_fee_percentage or Decimal('8.33')
                elif not fee_rate or fee_rate == Decimal('0.00'):
                    fee_rate = Decimal('8.33')

                annual_ctc = Decimal(str(emp.ctc or (pay.salary if pay else 0) or 0))
                monthly_ctc = annual_ctc
                fee_amount = (monthly_ctc * fee_rate / Decimal('100.00')).quantize(Decimal('0.01'))
            elif item_billing_type == 'rate_card':
                h_worked_str = hours_list[i] if i < len(hours_list) and hours_list[i] else '0'
                r_hour_str = rate_list[i] if i < len(rate_list) and rate_list[i] else '0'
                hours_worked = Decimal(h_worked_str)
                rate_per_hour = Decimal(r_hour_str)
                monthly_ctc = (hours_worked * rate_per_hour).quantize(Decimal('0.01'))
                fee_amount = monthly_ctc
                fee_rate = Decimal('0.00')
                days = 0
            else:
                days = int(days_list[i]) if i < len(days_list) and days_list[i] else 31
                if pay_res and pay_res.get('active_pay'):
                    annual_ctc = Decimal(str(pay_res['annual_ctc']))
                    base_monthly = Decimal(str(pay_res['monthly_salary']))
                else:
                    annual_ctc = Decimal(str(emp.ctc or (pay.salary if pay else 0) or 0))
                    base_monthly = annual_ctc / Decimal('12.0')
                if days < 31:
                    monthly_ctc = ((base_monthly / Decimal('31.0')) * Decimal(str(days))).quantize(Decimal('0.01'))
                else:
                    monthly_ctc = base_monthly.quantize(Decimal('0.01'))
                fee_amount = (monthly_ctc * fee_rate / Decimal('100.00')).quantize(Decimal('0.01'))

            TaxInvoiceLineItem.objects.create(
                invoice=invoice,
                service=service,
                description=desc,
                sac_code=sac,
                candidate_name=f"{emp.first_name} {emp.last_name}".strip(),
                designation=emp.designation or ("FT Candidate" if getattr(emp, 'is_full_time', False) else ""),
                date_of_joining=emp.date_of_joining,
                days_worked=days,
                billing_type=item_billing_type,
                monthly_ctc=monthly_ctc,
                payroll_fee_rate=fee_rate,
                rate_per_hour=rate_per_hour,
                hours_worked=hours_worked,
                fee_amount=fee_amount,
                tax_rate=tax_rate,
            )

        calculate_and_update_invoice(invoice)

        if invoice.is_sourcing_only:
            invoice.period_of_invoice = ''
            invoice.save(update_fields=['period_of_invoice'])

        sync_tax_invoice_to_finance_invoice(invoice)

        # Update finance Invoice with payment/status fields from the form
        from .models import Invoice as FinanceInvoice
        fin_inv = FinanceInvoice.objects.filter(invoice_number=invoice.invoice_number).first()
        if fin_inv:
            inv_status = request.POST.get('invoice_status', '')
            due_date_str = request.POST.get('due_date', '')
            payment_date_str = request.POST.get('payment_date', '')
            paid_amount_str = request.POST.get('paid_amount', '')
            tds_rate_str = request.POST.get('tds_rate', '')
            description = request.POST.get('description', '')

            if inv_status:
                fin_inv.status = inv_status
                # Also sync tax invoice status
                tax_status_map = {'draft': 'draft', 'sent': 'sent', 'partially_paid': 'sent', 'paid': 'paid', 'overdue': 'sent', 'cancelled': 'cancelled'}
                invoice.status = tax_status_map.get(inv_status, invoice.status)
                invoice.save(update_fields=['status'])

            if due_date_str:
                try:
                    fin_inv.due_date = dt_date.fromisoformat(due_date_str)
                    invoice.due_date = fin_inv.due_date
                    invoice.save(update_fields=['due_date'])
                except (ValueError, TypeError):
                    pass

            if payment_date_str:
                try:
                    fin_inv.payment_date = dt_date.fromisoformat(payment_date_str)
                except (ValueError, TypeError):
                    fin_inv.payment_date = None
            elif inv_status == 'paid':
                fin_inv.payment_date = dt_date.today()
            else:
                fin_inv.payment_date = None

            if paid_amount_str and paid_amount_str.strip() != '':
                try:
                    fin_inv.paid_amount = Decimal(paid_amount_str)
                except Exception:
                    fin_inv.paid_amount = Decimal('0')
            elif inv_status == 'paid':
                tds_pct = Decimal('0')
                if tds_rate_str and tds_rate_str.strip():
                    try:
                        tds_pct = Decimal(tds_rate_str.strip())
                    except Exception:
                        tds_pct = Decimal('0')
                tds_deduction = (fin_inv.amount * tds_pct / Decimal('100')).quantize(Decimal('0.01'))
                paid_raw = max(Decimal('0'), (fin_inv.amount - tds_deduction) + (fin_inv.gst_amount or Decimal('0')))
                fin_inv.paid_amount = paid_raw.quantize(Decimal('1'), rounding=ROUND_HALF_UP).quantize(Decimal('0.01'))
            else:
                fin_inv.paid_amount = Decimal('0')

            if description:
                fin_inv.description = description

            # Save without overriding fin_inv.gst_amount or fin_inv.total_amount
            fin_inv.save(update_fields=['status', 'due_date', 'payment_date', 'paid_amount', 'description'])

        messages.success(request, f"Tax Invoice {invoice.invoice_number} updated successfully!")
        return redirect("invoice_list")

    # GET - Render the raise invoice form with pre-populated data
    today = dt_date.today()
    import calendar

    # Parse period start/end from the stored period_of_invoice string
    edit_period_start = ''
    edit_period_end = ''
    period_str = invoice.period_of_invoice or ''
    if ' - ' in period_str:
        # Format: "01 Oct - 31 Oct 2026" or "01 Oct 2026 - 31 Oct 2026"
        parts = period_str.split(' - ')
        try:
            from dateutil.parser import parse as dateparse
            p_start = dateparse(parts[0].strip(), dayfirst=True)
            p_end = dateparse(parts[1].strip(), dayfirst=True)
            # If start has no year, use end's year
            if p_start.year == today.year and p_end.year != today.year:
                p_start = p_start.replace(year=p_end.year)
            edit_period_start = p_start.strftime('%Y-%m-%d')
            edit_period_end = p_end.strftime('%Y-%m-%d')
        except Exception:
            pass
    elif period_str:
        # Format: "October 2026"
        try:
            from datetime import datetime
            dt = datetime.strptime(period_str.strip(), "%B %Y")
            last_day = calendar.monthrange(dt.year, dt.month)[1]
            edit_period_start = dt_date(dt.year, dt.month, 1).isoformat()
            edit_period_end = dt_date(dt.year, dt.month, last_day).isoformat()
        except ValueError:
            pass

    # Serialize existing line items as JSON for JS pre-population
    from .models import Invoice as FinanceInvoice
    finance_invoice = FinanceInvoice.objects.filter(invoice_number=invoice.invoice_number).first()

    line_items_data = []
    for item in invoice.line_items.select_related('service').all():
        # Robust employee match by full name, parts, or linked finance invoice
        emp_match = None
        cand_name = (item.candidate_name or '').strip()
        if cand_name:
            for e in Employee.objects.all():
                if f"{e.first_name} {e.last_name}".strip().lower() == cand_name.lower():
                    emp_match = e
                    break
            if not emp_match:
                parts = cand_name.split()
                if len(parts) >= 2:
                    emp_match = Employee.objects.filter(
                        first_name__iexact=parts[0], last_name__iexact=parts[-1]
                    ).first()
                if not emp_match and parts:
                    emp_match = Employee.objects.filter(
                        first_name__icontains=parts[0]
                    ).first()

        if not emp_match and finance_invoice and finance_invoice.employee:
            emp_match = finance_invoice.employee

        # Determine the mode
        if item.is_sourcing:
            mode = 'sourcing'
        elif item.billing_type == 'rate_card':
            mode = 'rate_card'
        else:
            mode = 'percentage'

        # Build service ID to match the format used by the frontend
        service_id_str = ''
        if item.service_id:
            bs = CompanyBillingService.objects.filter(
                company=invoice.recipient_company,
                service=item.service
            ).first()
            if bs:
                service_id_str = f'bs_{bs.id}'
            else:
                service_id_str = f'srv_{item.service_id}'

        line_items_data.append({
            'employee_id': emp_match.id if emp_match else '',
            'candidate_name': cand_name or (f"{emp_match.first_name} {emp_match.last_name}".strip() if emp_match else ''),
            'designation': item.designation or (emp_match.designation if emp_match else '') or '',
            'date_of_joining': item.date_of_joining.isoformat() if item.date_of_joining else ((emp_match.date_of_joining.isoformat() if emp_match and emp_match.date_of_joining else '')),
            'days_worked': item.days_worked,
            'billing_type': item.billing_type,
            'monthly_ctc': float(item.monthly_ctc),
            'payroll_fee_rate': float(item.payroll_fee_rate),
            'rate_per_hour': float(item.rate_per_hour) if item.rate_per_hour else 0,
            'hours_worked': float(item.hours_worked) if item.hours_worked else 0,
            'fee_amount': float(item.fee_amount),
            'service_id': service_id_str,
            'service_name': item.description or '',
            'sac_code': item.sac_code or '',
            'mode': mode,
            'is_full_time': bool(getattr(emp_match, 'is_full_time', False)) if emp_match else item.is_sourcing,
        })

    # Look up the corresponding finance Invoice for payment/status fields
    from .models import Invoice as FinanceInvoice
    finance_invoice = FinanceInvoice.objects.filter(invoice_number=invoice.invoice_number).first()

    context = {
        "our_company": our_company,
        "client_companies": client_companies,
        "services": services,
        "today": invoice.invoice_date.isoformat() if invoice.invoice_date else today.isoformat(),
        "default_period_start": edit_period_start,
        "default_period_end": edit_period_end,
        "next_invoice_number": invoice.invoice_number,
        # Edit mode context
        "is_edit": True,
        "edit_invoice": invoice,
        "edit_client_id": invoice.recipient_company_id,
        "edit_location_id": invoice.recipient_location_id,
        "edit_line_items_json": json.dumps(line_items_data),
        "edit_finance_invoice": finance_invoice,
    }
    return render(request, "invoices/raise_invoice.html", context)

@login_required
@user_passes_test(is_admin_or_hr)
def tax_invoice_delete(request, pk):
    invoice = get_object_or_404(TaxInvoice, pk=pk)
    
    if request.method == "POST":
        invoice_number = invoice.invoice_number
        from .models import Invoice
        Invoice.objects.filter(invoice_number=invoice_number).delete()
        invoice.delete()
        messages.success(request, f"Tax Invoice {invoice_number} deleted successfully.")
        return redirect("tax_invoice_list")
        
    # Standard redirect if accessed via GET (we will use a form/modal in UI to POST)
    messages.error(request, "Invalid request method for deleting.")
    return redirect("tax_invoice_detail", pk=pk)

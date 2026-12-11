import math
from datetime import datetime, date
from decimal import Decimal, ROUND_HALF_UP, ROUND_UP
from django.db.models import Max
from .models import TaxInvoice, TaxInvoiceLineItem, Company, CompanyLocation, ServiceCatalog, Employee


def convert_number_to_words_indian(num):
    """
    Converts a number (float, decimal, or int) to Indian Currency Words format.
    Example: 823099 -> 'Eight Lakh Twenty Three Thousand and Ninety Nine Rupees Only'
    Example: 267121 -> 'Two Lakh Sixty Seven Thousand One Hundred and Twenty One Rupees Only'
    """
    if num is None:
        return ""
    
    num_int = int(math.floor(float(num)))
    paisa = int(round((float(num) - num_int) * 100))

    if num_int == 0:
        words = "Zero Rupees"
    else:
        units = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
                 "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
        tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

        def _convert_below_thousand(n, has_parts=False):
            out = []
            if n >= 100:
                out.append(units[n // 100] + " Hundred")
                n %= 100
                if n > 0:
                    out.append("and")
            elif has_parts and n > 0:
                out.append("and")
            
            if n >= 20:
                out.append(tens[n // 10])
                if n % 10 > 0:
                    out.append(units[n % 10])
            elif n > 0:
                out.append(units[n])
            return " ".join(out)

        parts = []
        # Crores (10,00,00,000)
        crores = num_int // 10000000
        num_int %= 10000000
        if crores > 0:
            parts.append(_convert_below_thousand(crores) + " Crore")

        # Lakhs (10,00,000)
        lakhs = num_int // 100000
        num_int %= 100000
        if lakhs > 0:
            parts.append(_convert_below_thousand(lakhs) + " Lakh")

        # Thousands (1,000)
        thousands = num_int // 1000
        num_int %= 1000
        if thousands > 0:
            parts.append(_convert_below_thousand(thousands) + " Thousand")

        # Remaining (<1000)
        if num_int > 0:
            parts.append(_convert_below_thousand(num_int, has_parts=bool(parts)))

        words = " ".join(parts) + " Rupees"

    if paisa > 0:
        words += f" and {paisa} Paisa"

    words += " Only"
    return words


def generate_invoice_number(prefix="MLOPS"):
    """
    Generates sequence format: MLOPS/26-27/157
    Financial Year is calculated based on April - March period.
    """
    today = date.today()
    year = today.year
    if today.month >= 4:
        fy_start = year % 100
        fy_end = (year + 1) % 100
    else:
        fy_start = (year - 1) % 100
        fy_end = year % 100

    fy_str = f"{fy_start:02d}-{fy_end:02d}"
    prefix_search = f"{prefix}/{fy_str}/"

    # Find maximum existing sequence
    existing_invoices = TaxInvoice.objects.filter(invoice_number__startswith=prefix_search)
    max_seq = 0
    for inv in existing_invoices:
        try:
            seq_part = inv.invoice_number.split('/')[-1]
            seq_num = int(seq_part)
            if seq_num > max_seq:
                max_seq = seq_num
        except (ValueError, IndexError):
            pass

    next_seq = max_seq + 1
    # Standard format: MLOPS/26-27/157
    return f"{prefix}/{fy_str}/{next_seq:03d}"


def is_sourcing_item(item):
    """True when the line item is a Sourcing Charges service or FT Candidate."""
    name = ""
    service = getattr(item, "service", None)
    if service is not None:
        name = service.service_name or ""
    name = (name or getattr(item, "description", None) or "").lower()
    designation = (getattr(item, "designation", None) or "").lower()
    return "sourcing" in name or "ft candidate" in designation


def calculate_and_update_invoice(invoice):
    """
    Recalculates tax totals and amount in words for a TaxInvoice.
    State Code logic:
    - Same State Code (Intra-State) -> CGST 9% + SGST 9%
    - Different State Code (Inter-State) -> IGST 18%
    """
    supplier_code = str(invoice.supplier_location.state_code).strip() if invoice.supplier_location and invoice.supplier_location.state_code else ""
    recipient_code = str(invoice.recipient_location.state_code).strip() if invoice.recipient_location and invoice.recipient_location.state_code else ""

    supplier_state = str(invoice.supplier_location.state).strip().lower() if invoice.supplier_location and invoice.supplier_location.state else ""
    recipient_state = str(invoice.recipient_location.state).strip().lower() if invoice.recipient_location and invoice.recipient_location.state else ""

    if supplier_code and recipient_code:
        is_same_state = (supplier_code == recipient_code)
    else:
        # Fallback to state names if state codes are missing
        is_same_state = bool(supplier_state and recipient_state and supplier_state == recipient_state)

    subtotal = Decimal('0.00')
    total_cgst = Decimal('0.00')
    total_sgst = Decimal('0.00')
    total_igst = Decimal('0.00')

    line_items = invoice.line_items.select_related("service").all()
    for item in line_items:
        fee = Decimal(str(item.fee_amount or 0))
        ctc = Decimal(str(item.monthly_ctc or 0))
        sourcing = is_sourcing_item(item)

        # Re-compute fee amount if percentage-based candidate item
        if item.billing_type != 'rate_card' and ctc > 0 and item.payroll_fee_rate > 0:
            raw_fee = (ctc * Decimal(str(item.payroll_fee_rate))) / Decimal('100.00')
            item.fee_amount = raw_fee.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            fee = item.fee_amount

        if item.billing_type == 'rate_card':
            # For rate card: taxable value = monthly_ctc (i.e., rate_per_hour * hours_worked)
            taxable_value = ctc
        elif sourcing:
            # Sourcing Charges: fee is % of annual CTC; GST applies on fee only
            taxable_value = fee
        else:
            # Monthly Payroll Fee / Contract Staffing: taxable value = CTC + Fee
            taxable_value = ctc + fee
        
        tax_rate = Decimal(str(item.tax_rate or 18.00))

        if is_same_state:
            # CGST 9% + SGST 9%
            half_rate = tax_rate / Decimal('2.00')
            item.cgst_amount = (taxable_value * half_rate / Decimal('100.00')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            item.sgst_amount = (taxable_value * half_rate / Decimal('100.00')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            item.igst_amount = Decimal('0.00')
        else:
            # IGST 18%
            item.cgst_amount = Decimal('0.00')
            item.sgst_amount = Decimal('0.00')
            item.igst_amount = (taxable_value * tax_rate / Decimal('100.00')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        item.total_amount = taxable_value + item.cgst_amount + item.sgst_amount + item.igst_amount
        item.save()

        subtotal += taxable_value
        total_cgst += item.cgst_amount
        total_sgst += item.sgst_amount
        total_igst += item.igst_amount

    raw_total = subtotal + total_cgst + total_sgst + total_igst
    total_invoice_amount = raw_total.quantize(Decimal('1'), rounding=ROUND_HALF_UP).quantize(Decimal('0.01'))

    invoice.subtotal = subtotal
    invoice.total_cgst = total_cgst
    invoice.total_sgst = total_sgst
    invoice.total_igst = total_igst
    invoice.total_amount = total_invoice_amount
    invoice.amount_in_words = convert_number_to_words_indian(total_invoice_amount)
    invoice.save()

    sync_tax_invoice_to_finance_invoice(invoice)

    return invoice


def sync_tax_invoice_to_finance_invoice(tax_invoice):
    """
    Synchronizes a TaxInvoice with the main finance Invoice model so that
    it is listed and tracked in the Invoices list (employees/finance/invoices/).
    """
    from .models import Invoice, Employee
    from datetime import timedelta
    from decimal import Decimal

    first_item = tax_invoice.line_items.first()
    emp = None
    if first_item and first_item.candidate_name:
        name_parts = first_item.candidate_name.strip().split()
        if len(name_parts) >= 2:
            emp = Employee.objects.filter(
                first_name__iexact=name_parts[0],
                last_name__iexact=name_parts[-1]
            ).first()
        if not emp and len(name_parts) >= 1:
            emp = Employee.objects.filter(first_name__icontains=name_parts[0]).first()

    status_map = {
        'draft': 'draft',
        'generated': 'sent',
        'sent': 'sent',
        'paid': 'paid',
        'cancelled': 'cancelled',
    }
    finance_status = status_map.get(tax_invoice.status, 'draft')

    total_gst = (tax_invoice.total_cgst or Decimal('0')) + \
                (tax_invoice.total_sgst or Decimal('0')) + \
                (tax_invoice.total_igst or Decimal('0'))

    period_str = f" for {tax_invoice.period_of_invoice}" if tax_invoice.period_of_invoice else ""
    desc = f"Tax Invoice {tax_invoice.invoice_number}{period_str}"
    candidates = [i.candidate_name for i in tax_invoice.line_items.all() if i.candidate_name]
    if candidates:
        desc += f" ({candidates[0]})"

    due = tax_invoice.due_date or (tax_invoice.invoice_date + timedelta(days=30))

    created_by_emp = None
    if tax_invoice.created_by:
        if isinstance(tax_invoice.created_by, Employee):
            created_by_emp = tax_invoice.created_by
        elif hasattr(tax_invoice.created_by, 'pk'):
            created_by_emp = Employee.objects.filter(pk=tax_invoice.created_by.pk).first()

    inv_obj, _ = Invoice.objects.update_or_create(
        invoice_number=tax_invoice.invoice_number,
        defaults={
            'client': tax_invoice.recipient_company,
            'amount': tax_invoice.subtotal or Decimal('0.00'),
            'gst_amount': total_gst,
            'total_amount': tax_invoice.total_amount or Decimal('0.00'),
            'issue_date': tax_invoice.invoice_date,
            'due_date': due,
            'status': finance_status,
            'description': desc,
            'employee': emp,
            'created_by': created_by_emp,
        }
    )
    return inv_obj


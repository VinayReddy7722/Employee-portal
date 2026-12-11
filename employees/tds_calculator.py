def calculate_tds(gross_salary, month_count=12):
    # Ensure gross_salary is float
    gross_salary = float(gross_salary)
    # 1. Standard deduction
    standard_deduction = 75000
    taxable_income = gross_salary - standard_deduction

    # 2. Slab rates (progressive)
    slabs = [
        (400000, 0.00),
        (800000, 0.05),
        (1200000, 0.10),
        (1600000, 0.15),
        (2000000, 0.20),
        (2400000, 0.25),
        (float('inf'), 0.30)
    ]
    slab_limits = [400000, 800000, 1200000, 1600000, 2000000, 2400000]
    tax = 0
    prev_limit = 0
    remaining_income = taxable_income
    for i, (limit, rate) in enumerate(slabs):
        if remaining_income <= 0:
            break
        slab_amount = min(limit - prev_limit, remaining_income)
        if slab_amount > 0:
            tax += slab_amount * rate
            remaining_income -= slab_amount
        prev_limit = limit
    # 3. Rebate u/s 87A (for taxable income up to ₹12,00,000)
    # Gross salary ₹12,75,000 - ₹75,000 std deduction = ₹12,00,000 taxable
    if taxable_income <= 1200000:
        tax = 0
    # 4. Cess
    cess = tax * 0.04
    final_annual_tds = tax + cess
    
    # Use month_count for monthly split (e.g. if employee joined mid-year)
    divisor = float(month_count) if month_count > 0 else 1.0
    monthly_tds = final_annual_tds / divisor
    monthly_take_home = (gross_salary / divisor) - monthly_tds
    
    return {
        'Gross Salary': f'₹{gross_salary:,.2f}',
        'Standard Deduction': f'₹{standard_deduction:,.2f}',
        'Taxable Income': f'₹{taxable_income:,.2f}',
        'Tax Before Cess': f'₹{tax:,.2f}',
        'Cess': f'₹{cess:,.2f}',
        'Final Annual TDS': f'₹{final_annual_tds:,.2f}',
        'Monthly TDS': f'₹{monthly_tds:,.2f}',
        'Monthly Take-Home Salary': f'₹{monthly_take_home:,.2f}'
    }

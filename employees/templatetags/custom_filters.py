from django import template
import os
import calendar

register = template.Library()

@register.filter
def gt(value, arg):
    """Returns True if value > arg."""
    try:
        return float(value) > float(arg)
    except (ValueError, TypeError):
        return False

@register.filter
def eq(value, arg):
    """Returns True if value == arg."""
    return str(value) == str(arg)

@register.filter
def mask_account(value):
    """
    Masks all but the last 5 digits of an account number.
    Example: 12345678901230 -> xxxxxxxx01230
    """
    if not value:
        return ''
    value_str = str(value)
    if len(value_str) <= 5:
        return value_str
    return 'X' * (len(value_str) - 5) + value_str[-5:]

@register.filter
def endswith(value, arg):
    """Returns True if string ends with arg."""
    if value:
        return str(value).endswith(str(arg))
    return False

@register.filter
def get_item(dictionary, key):
    """Returns the value for the given key in a dictionary."""
    if dictionary:
        return dictionary.get(str(key))
    return None

@register.filter
def filename(value):
    """Returns the base name of a file path."""
    if value:
        return os.path.basename(str(value))
    return ''

@register.filter
def get_extension(value):
    """Returns the file extension without the dot."""
    if value:
        return os.path.splitext(str(value))[1][1:]
    return ''

@register.filter
def split(value, arg):
    """Splits a string by the given separator."""
    if value:
        return str(value).split(arg)
    return []

@register.filter
def month_year(value):
    """
    Converts 'YYYY-MM' to 'Mon YYYY' (e.g., '2024-02' -> 'Feb 2024')
    """
    if value and len(str(value)) == 7:
        try:
            year, month = str(value).split('-')
            month_name = calendar.month_abbr[int(month)]
            return f"{month_name} {year}"
        except Exception:
            return value
    return value or "-"

@register.filter
def days_until(d1, d2):
    """Calculates difference between two dates in days."""
    try:
        delta = d1 - d2
        return abs(delta.days)
    except Exception:
        return 0

@register.filter
def indian_comma(value, decimals=None):
    """
    Formats numbers according to Indian numbering system.
    Retains decimal places if present or if decimals parameter is specified.
    Examples:
        1300000.00 -> 13,00,000.00
        108290.00 -> 1,08,290.00
        9746.10 -> 9,746.10
        127782.20 -> 1,27,782.20
        -0.20 -> -0.20
        5000 -> 5,000
    """
    if value is None or value == '':
        return ''
    try:
        from decimal import Decimal
        val_str = str(value).strip().replace(',', '')
        dec_part = ''
        
        if decimals is not None:
            d = int(decimals)
            val = Decimal(val_str).quantize(Decimal('10') ** -d)
            parts = f"{val:.{d}f}".split('.')
            int_part = parts[0]
            if len(parts) > 1:
                dec_part = '.' + parts[1]
        elif '.' in val_str:
            parts = val_str.split('.')
            int_part = parts[0]
            dec_part = '.' + parts[1]
        elif isinstance(value, (float, Decimal)):
            parts = f"{float(value):.2f}".split('.')
            int_part = parts[0]
            dec_part = '.' + parts[1]
        else:
            int_part = val_str

        # Handle negative numbers
        negative = False
        if int_part.startswith('-'):
            negative = True
            int_part = int_part[1:]

        # Indian grouping: last 3 digits, then groups of 2 digits
        if len(int_part) <= 3:
            res = int_part
        else:
            res = int_part[-3:]
            int_part = int_part[:-3]
            while int_part:
                if len(int_part) <= 2:
                    res = int_part + ',' + res
                    break
                else:
                    res = int_part[-2:] + ',' + res
                    int_part = int_part[:-2]

        return ('-' if negative else '') + res + dec_part
    except Exception:
        return value


@register.filter
def ordinal(value):
    """Converts an integer to ordinal form (1st, 2nd, 3rd, 4th, ...)."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return value

    abs_n = abs(n)
    if 10 <= (abs_n % 100) <= 20:
        suffix = 'th'
    else:
        suffix = {1: 'st', 2: 'nd', 3: 'rd'}.get(abs_n % 10, 'th')
    return f"{n}{suffix}"

@register.filter
def get_list(dictionary, key):
    """Returns the list of values for the given key in a QueryDict."""
    if hasattr(dictionary, 'getlist'):
        return dictionary.getlist(key)
    return dictionary.get(key)

@register.filter
def split_semicolon_pairs(value):
    """Splits a string by semicolon and then comma into a list of tuples."""
    if not value:
        return []
    result = []
    for item in str(value).split(';'):
        if ',' in item:
            parts = item.split(',', 1)
            result.append((parts[0].strip(), parts[1].strip()))
    return result
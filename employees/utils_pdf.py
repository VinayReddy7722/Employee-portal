from xhtml2pdf import pisa
from io import BytesIO
from django.template.loader import render_to_string
from django.http import HttpResponse

def render_to_pdf(template_src, context_dict={}):
    """
    Helper function to render a template to a PDF response using xhtml2pdf.
    xhtml2pdf is more reliable on Windows environments than WeasyPrint.
    """
    html = render_to_string(template_src, context_dict)
    result = BytesIO()
    
    # Create the PDF
    pdf = pisa.pisaDocument(BytesIO(html.encode("UTF-8")), result)
    
    if not pdf.err:
        return result.getvalue(), None
    
    return None, f"PDF generation error: {pdf.err}"

def generate_pdf_from_string(html_string):
    """Generates PDF binary from a raw HTML string"""
    result = BytesIO()
    pdf = pisa.pisaDocument(BytesIO(html_string.encode("UTF-8")), result)
    
    if not pdf.err:
        return result.getvalue(), None
    
    return None, f"PDF generation error: {pdf.err}"

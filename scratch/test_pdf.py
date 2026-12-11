from xhtml2pdf import pisa
from io import BytesIO

def test_pdf():
    html = "<html><body><h1>Hello PDF</h1><p>Test PDF generation on Windows.</p></body></html>"
    result = BytesIO()
    pdf = pisa.pisaDocument(BytesIO(html.encode("UTF-8")), result)
    
    if not pdf.err:
        print("PDF generated successfully!")
        with open("scratch/test_output.pdf", "wb") as f:
            f.write(result.getvalue())
    else:
        print(f"PDF generation failed: {pdf.err}")

if __name__ == "__main__":
    test_pdf()


import csv
from django.http import HttpResponse

def download_salary_sample_csv(request):
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="salary_upload_sample.csv"'

    writer = csv.writer(response)
    writer.writerow(['emp_id', 'name', 'month', 'working_days', 'lwp'])
    writer.writerow(['EMP001', 'John Doe', 'October', '22', '0'])
    writer.writerow(['EMP002', 'Jane Smith', '10', '20', '2'])

    return response

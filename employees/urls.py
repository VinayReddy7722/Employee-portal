from django.urls import path
from django.urls import reverse_lazy
from django.contrib.auth import views as auth_views
from . import views
from . import views_invoice
from .views import get_project_companies

urlpatterns = [
    # PF Details Update (UAN/IP)
    path('employee/<int:pk>/pf-update/', views.employee_pf_update, name='employee_pf_update'),
    # Authentication URLs
    path('', views.employee_list, name='employee_list'),  # This will now be at /employees/
    path('login/', views.custom_login, name='login'),
    path('logout/', views.custom_logout, name='logout'),
    path(
        'password-reset/',
        auth_views.PasswordResetView.as_view(
            template_name='registration/password_reset_form.html',
            email_template_name='registration/password_reset_email.html',
            subject_template_name='registration/password_reset_subject.txt',
            success_url=reverse_lazy('password_reset_done'),
        ),
        name='password_reset',
    ),
    path(
        'password-reset/done/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='registration/password_reset_done.html',
        ),
        name='password_reset_done',
    ),
    path(
        'reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(
            template_name='registration/password_reset_confirm.html',
            success_url=reverse_lazy('password_reset_complete'),
        ),
        name='password_reset_confirm',
    ),
    path(
        'reset/done/',
        auth_views.PasswordResetCompleteView.as_view(
            template_name='registration/password_reset_complete.html',
        ),
        name='password_reset_complete',
    ),
    path(
        'password-change/',
        auth_views.PasswordChangeView.as_view(
            template_name='registration/password_change_form.html',
            success_url=reverse_lazy('password_change_done'),
        ),
        name='password_change',
    ),
    path(
        'password-change/done/',
        auth_views.PasswordChangeDoneView.as_view(
            template_name='registration/password_change_done.html',
        ),
        name='password_change_done',
    ),
    path('history/', views.history_view, name='history'),
    path('history/bulk-delete/', views.history_bulk_delete, name='history_bulk_delete'),

    # =====================
    # Salary Section URLs
    # =====================
    path('salary/', views.salary_dashboard, name='salary_dashboard'),  # Step 2: Dashboard
    path('salary/payslips/', views.payslip_list, name='payslip_list'),  # Step 3: Payslip List
    path('salary/payslip/<int:pk>/', views.payslip_detail, name='payslip_detail'),  # Step 4: Payslip Detail
    path('salary/payslip/<int:pk>/pdf/', views.payslip_pdf, name='payslip_pdf'),  # Step 5: Payslip PDF
    path('salary/payslip/<int:pk>/email/', views.payslip_send_email, name='payslip_send_email'),  # Send via Email
    path('salary/payslips/export/', views.payslip_zip_export, name='payslip_zip_export'),  # Step 6: ZIP Export
    path('admin/salary-upload/', views.salary_upload, name='salary_upload'),  # Step 7: Admin Upload
    path('payslip/generate/', views.payslip_create, name='payslip_create'),  # Payslip Generation (Admin)
    path('payslip/verify/', views.verify_payslip, name='verify_payslip'),  # Verify Payslip
    path('ajax/get-employee-details/', views.get_employee_details, name='get_employee_details'),
    path('salary/payslip/<int:pk>/delete/', views.payslip_delete, name='payslip_delete'),
    path('payroll/bulk-generate/', views.payroll_bulk_generate, name='payroll_bulk_generate'),
    path('payroll/download-sample/', views.download_salary_sample_csv, name='download_salary_sample_csv'),
    # Employee Dashboard
    path('employee/', views.employee_list, name='employee_list'),
    path('employee/<int:pk>/dashboard/', views.employee_dashboard, name='employee_dashboard'),
    path('employee/<int:pk>/margin-reports/generate/', views.employee_margin_report_generate, name='employee_margin_report_generate'),
    path('employee/<int:pk>/margin-reports/<int:report_id>/download/<str:fmt>/', views.employee_margin_report_download, name='employee_margin_report_download'),
    path('employee/<int:pk>/margin-reports/download-selected/', views.employee_margin_report_bulk_download, name='employee_margin_report_bulk_download'),
    path('employee/<int:pk>/margin-reports/<int:report_id>/delete/', views.employee_margin_report_delete, name='employee_margin_report_delete'),
    
    # Employee URLs
    path('employee/create/', views.employee_create, name='employee_create'),
    path('employee/<int:pk>/', views.employee_detail, name='employee_detail'),
    path('employee/<int:pk>/update/', views.employee_update, name='employee_update'),
    path('employee/<int:pk>/delete/', views.employee_delete, name='employee_delete'),

    # Full Time Employee URLs
    path('full-time-employees/', views.full_time_employee_list, name='full_time_employee_list'),
    path('full-time-employees/create/', views.full_time_employee_create, name='full_time_employee_create'),
    path('full-time-employees/<int:pk>/update/', views.full_time_employee_update, name='full_time_employee_update'),
    path('full-time-employees/<int:pk>/delete/', views.full_time_employee_delete, name='full_time_employee_delete'),
    
    # Immigration URLs
    path('employee/<int:employee_id>/immigration/add/', views.immigration_create, name='immigration_create'),
    path('immigration/<int:pk>/update/', views.immigration_update, name='immigration_update'),
    path('immigration/<int:pk>/delete/', views.immigration_delete, name='immigration_delete'),
    
    # Education URLs
    path('employee/<int:employee_id>/education/add/', views.education_create, name='education_create'),
    path('education/<int:pk>/update/', views.education_update, name='education_update'),
    path('education/<int:pk>/delete/', views.education_delete, name='education_delete'),
    
    # Skills URLs
    path('employee/<int:employee_id>/skill/add/', views.skill_create, name='skill_create'),
    path('skill/<int:pk>/update/', views.skill_update, name='skill_update'),
    path('skill/<int:pk>/delete/', views.skill_delete, name='skill_delete'),
    
    # Experience URLs
    path('<int:employee_id>/experience/add/', views.experience_create, name='experience_create'),
    path('experience/<int:pk>/update/', views.experience_update, name='experience_update'),
    path('experience/<int:pk>/delete/', views.experience_delete, name='experience_delete'),
    
    # Pay URLs
    path('<int:employee_id>/pay/add/', views.pay_create, name='pay_create'),
    path('pay/<int:pk>/update/', views.pay_update, name='pay_update'),
    path('pay/<int:pk>/delete/', views.pay_delete, name='pay_delete'),
    path('pay/<int:pk>/', views.pay_detail, name='pay_detail'),
    
    # Project URLs
    path('projects/', views.project_list, name='project_list'),
    path('projects/create/', views.project_create, name='project_create'),
    path('projects/<int:pk>/', views.project_detail, name='project_detail'),
    path('projects/<int:pk>/update/', views.project_update, name='project_update'),
    path('projects/<int:pk>/delete/', views.project_delete, name='project_delete'),
    path('project/<int:project_id>/document/add/', views.project_document_create, name='project_document_create'),
    path('project-document/<int:pk>/update/', views.project_document_update, name='project_document_update'),
    path('project-document/<int:pk>/update-name/', views.project_document_update_name, name='project_document_update_name'),
    path('project-document/<int:pk>/delete/', views.project_document_delete, name='project_document_delete'),
    
    # Employee Project Assignment URLs
    path('project-assignment/<int:pk>/detail/', views.employee_project_assignment_detail, name='employee_project_assignment_detail'),
    path('project-assignment/<int:pk>/update/', views.employee_project_assignment_update, name='employee_project_assignment_update'),
    path('project-assignment/<int:pk>/delete/', views.employee_project_assignment_delete, name='employee_project_assignment_delete'),
    path('employee/<int:employee_id>/project/create/', views.employee_project_create, name='employee_project_create'),
    
    # Document Type URLs
    path('<int:employee_id>/document-type/add/', views.document_type_create, name='document_type_create'),
    path('document-type/<int:pk>/update/', views.document_type_update, name='document_type_update'),
    path('document-type/<int:pk>/delete/', views.document_type_delete, name='document_type_delete'),
    
    # Document URLs
    path('<int:employee_id>/document/add/', views.document_create, name='document_create'),
    path('document/<int:pk>/update/', views.document_update, name='document_update'),
    path('document/<int:pk>/delete/', views.document_delete, name='document_delete'),
    path('document/<int:pk>/', views.document_detail, name='document_detail'),
    path('documents/<int:pk>/delete/', views.document_delete, name='document_delete'),
    path('documents/<int:pk>/download/', views.download_document, name='document_download'),
    
    # Note URLs
    path('<int:employee_id>/note/add/', views.note_create, name='note_create'),
    path('note/<int:pk>/update/', views.note_update, name='note_update'),
    path('note/<int:pk>/delete/', views.note_delete, name='note_delete'),
    
    # Performance URLs
    path('<int:employee_id>/performance/add/', views.performance_create, name='performance_create'),
    path('performance/<int:pk>/update/', views.performance_update, name='performance_update'),
    path('performance/<int:pk>/delete/', views.performance_delete, name='performance_delete'),
    path('performance/<int:pk>/', views.performance_detail, name='performance_detail'),
    
    # Family URLs
    path('<int:employee_id>/family/add/', views.family_create, name='family_create'),
    path('family/<int:pk>/update/', views.family_update, name='family_update'),
    path('family/<int:pk>/delete/', views.family_delete, name='family_delete'),
    path('family/<int:pk>/detail/', views.family_detail, name='family_detail'),
    
    # Emergency Contact URLs
    path('<int:employee_id>/emergency/add/', views.emergency_create, name='emergency_create'),
    path('emergency/<int:pk>/update/', views.emergency_update, name='emergency_update'),
    path('emergency/<int:pk>/delete/', views.emergency_delete, name='emergency_delete'),
    path('emergency/<int:pk>/', views.emergency_detail, name='emergency_detail'),
    
    # Bank Details URLs
    path('<int:employee_id>/bank/add/', views.bank_create, name='bank_create'),
    path('bank/<int:pk>/update/', views.bank_update, name='bank_update'),
    path('bank/<int:pk>/delete/', views.bank_delete, name='bank_delete'),
    path('bank/<int:pk>/', views.bank_detail, name='bank_detail'),
    
    # Insurance Premium URLs
    path('<int:employee_id>/insurance/add/', views.insurance_premium_create, name='insurance_premium_create'),
    path('insurance/<int:pk>/update/', views.insurance_premium_update, name='insurance_premium_update'),
    path('insurance/<int:pk>/delete/', views.insurance_premium_delete, name='insurance_premium_delete'),
    path('insurance/<int:pk>/', views.insurance_premium_detail, name='insurance_premium_detail'),
    
    # Detail View URLs
    path('immigration/<int:pk>/detail/', views.immigration_detail, name='immigration_detail'),
    path('education/<int:pk>/detail/', views.education_detail, name='education_detail'),
    path('skill/<int:pk>/detail/', views.skill_detail, name='skill_detail'),
    path('experience/<int:pk>/detail/', views.experience_detail, name='experience_detail'),
    path('pay/<int:pk>/detail/', views.pay_detail, name='pay_detail'),
    path('document/<int:pk>/detail/', views.document_detail, name='document_detail'),
    path('note/<int:pk>/detail/', views.note_detail, name='note_detail'),
    path('performance/<int:pk>/detail/', views.performance_detail, name='performance_detail'),
    path('bank/<int:pk>/detail/', views.bank_detail, name='bank_detail'),
    path('emergency/<int:pk>/detail/', views.emergency_detail, name='emergency_detail'),
    
    # Timesheet URLs
    path('<int:employee_id>/timesheet/', views.timesheet_list, name='timesheet_list'),
    path('<int:employee_id>/timesheet/add/', views.timesheet_create, name='timesheet_create'),
    path('timesheet/<int:pk>/update/', views.timesheet_update, name='timesheet_update'),
    path('timesheet/<int:pk>/delete/', views.timesheet_delete, name='timesheet_delete'),
    path('timesheet/<int:pk>/detail/', views.timesheet_detail, name='timesheet_detail'),
    path('timesheet/<int:pk>/approve/', views.timesheet_approve, name='timesheet_approve'),
    path('timesheet/<int:pk>/reject/', views.timesheet_reject, name='timesheet_reject'),
    path('timesheet/approvals/', views.team_timesheet_approvals, name='team_timesheet_approvals'),
    path('timesheet/bulk-action/', views.timesheet_bulk_action, name='timesheet_bulk_action'),
    path('<int:employee_id>/timesheet/<int:year>/<int:month>/delete/', views.timesheet_month_delete, name='timesheet_month_delete'),
    path('timesheet/document/<int:pk>/delete/', views.timesheet_document_delete, name='timesheet_document_delete'),
    path('timesheet/document/<int:pk>/view/', views.timesheet_document_view, name='timesheet_document_view'),
    path('api/<int:employee_id>/week-leaves/', views.get_week_leaves, name='get_week_leaves'),
    
    # Company URLs
    path('company/', views.company_list, name='company_list'),
    path('companies/', views.company_list, name='company_list_plural'),
    path('company/export/excel/', views.company_export_excel, name='company_export_excel'),
    path('company/create/', views.company_create, name='company_create'),
    path('company/bulk-delete/', views.company_bulk_delete, name='company_bulk_delete'),
    path('company/<int:pk>/employees/export/', views.company_active_employee_export, name='company_employee_export'),
    path('company/<int:pk>/employees/export/delete-file/', views.company_margin_report_delete_file, name='company_margin_report_delete_file'),
    
    # Additional routes can be added below
    path('company/<int:pk>/active-employees/export/', views.company_active_employee_export, name='company_active_employee_export'),
    path('company/<int:pk>/', views.company_detail, name='company_detail'),
    path('company/<int:pk>/update/', views.company_update, name='company_update'),
    path('company/<int:pk>/delete/', views.company_delete, name='company_delete'),
    path('company/<int:company_id>/document/<int:document_id>/delete/', views.company_document_delete, name='company_document_delete'),
    path('company/<int:company_id>/contact/<int:contact_id>/delete/', views.company_contact_delete, name='company_contact_delete'),
    path('companies/<int:company_id>/documents/create/', views.company_document_upload, name='company_document_create'),
    path('company/document/<int:pk>/update/', views.company_document_update, name='company_document_update'),
    path('employees/company/<int:company_id>/document/<int:document_id>/delete/', views.company_document_delete, name='company_document_delete_alt'),
    path('company/<int:pk>/document/upload/', views.company_document_upload, name='company_document_upload'),
    path('company/<int:company_id>/contacts/', views.get_company_contacts, name='company_contacts'),
    
    # API Project URLs
    path('get_project_details/<int:project_id>/', views.get_project_details, name='get_project_details'),
    path('get_project_worked_for/<int:project_id>/', views.get_project_worked_for, name='get_project_worked_for'),
    path('get_employee_documents/<int:employee_id>/', views.get_employee_documents, name='get_employee_documents'),
    path('get_project_dates/<int:project_id>/', views.get_project_dates, name='get_project_dates'),
    path('api/get_lop_days/', views.get_lop_days_api, name='get_lop_days_api'),
    path('api/get_relieving_date/', views.get_relieving_date_api, name='get_relieving_date_api'),
    path('api/get_tds/', views.get_tds_api, name='get_tds_api'),
    path('api/get_insurance/', views.get_monthly_insurance_premium, name='get_insurance_api'),
    path('api/get_salary_advance/', views.get_salary_advance_api, name='get_salary_advance_api'),
    path('api/check-hike-existence/', views.check_hike_existence, name='check_hike_existence'),
    
    # W4 URLs
    path('<int:employee_id>/w4/add/', views.w4_create, name='w4_create'),
    path('w4/<int:pk>/update/', views.w4_update, name='w4_update'),
    path('w4/<int:pk>/delete/', views.w4_delete, name='w4_delete'),
    path('w4/<int:pk>/detail/', views.w4_detail, name='w4_detail'),
    
    # New API URL
    path('api/project/<int:project_id>/companies/', get_project_companies, name='get_project_companies'),
    path('get_unique_project_names/', views.get_unique_project_names, name='get_unique_project_names'),
    path('get_companies_by_project_name/<str:project_name>/', views.get_companies_by_project_name, name='get_companies_by_project_name'),
    
    # Employment Details URLs
    path('employee/<int:employee_id>/employment-details/', views.employment_details_list, name='employment_details_list'),
    path('employee/<int:employee_id>/employment-details/add/', views.employment_details_add, name='employment_details_add'),
    path('employment-details/<int:pk>/delete/', views.employment_details_delete, name='employment_details_delete'),
    path('employment-details/<int:pk>/view/', views.employment_details_view, name='employment_details_view'),
    path('employment-details/<int:pk>/edit/', views.employment_details_edit, name='employment_details_edit'),
    
    # API endpoints
    path('api/projects/', views.get_projects_by_company, name='get_projects_by_company'),
    path('ajax/get-company-contacts/', views.get_company_contacts, name='get_company_contacts'),
    path('api/company/<int:company_id>/contacts/', views.get_company_contacts, name='get_company_contacts'),
    # Leave URLs
    path('employee/<int:employee_id>/leave/apply/', views.leave_application_create, name='leave_application_create'),
    path('admin/leaves/', views.leave_application_list, name='leave_application_list'),
    path('admin/comp-off/', views.comp_off_manage, name='comp_off_manage'),
    path('admin/comp-off/<int:pk>/edit/', views.comp_off_edit, name='comp_off_edit'),
    path('admin/comp-off/<int:pk>/delete/', views.comp_off_delete, name='comp_off_delete'),
    path('admin/leaves/<int:pk>/approve/', views.leave_application_approve, name='leave_application_approve'),
    path('admin/leaves/<int:pk>/reject/', views.leave_application_reject, name='leave_application_reject'),
    path('leave/<int:pk>/cancel-request/', views.leave_application_cancel_request, name='leave_application_cancel_request'),
    path('admin/leaves/<int:pk>/cancel-approve/', views.leave_application_cancel_approve, name='leave_application_cancel_approve'),
    path('admin/leaves/<int:pk>/cancel-reject/', views.leave_application_cancel_reject, name='leave_application_cancel_reject'),
    path('admin/leaves/export/', views.leave_report_export, name='leave_report_export'),
    path('profile/upload-picture/', views.profile_picture_upload, name='profile_picture_upload'),
    path('profile/delete-picture/', views.profile_picture_delete, name='profile_picture_delete'),
    path('profile/upload-picture/<int:pk>/', views.profile_picture_upload, name='profile_picture_upload_admin'),
    path('profile/delete-picture/<int:pk>/', views.profile_picture_delete, name='profile_picture_delete_admin'),

    # Onboarding
    path('admin/onboarding/generate/', views.generate_onboarding_link, name='generate_onboarding_link'),
    path('admin/onboarding/prefixes/', views.get_employee_id_prefixes, name='get_employee_id_prefixes'),
    path('onboarding/<uuid:session_id>/', views.onboarding_portal, name='onboarding_portal'),

    # NDA
    path('admin/nda/generate/', views.generate_nda_link, name='generate_nda_link'),
    path('nda/<uuid:session_id>/', views.nda_portal, name='nda_portal'),


    # BG Consent
    path('admin/bg-consent/generate/', views.generate_bg_consent_link, name='generate_bg_consent_link'),
    path('bg-consent/<uuid:session_id>/', views.bg_consent_portal, name='bg_consent_portal'),

    # Exit Form
    path('admin/exit/generate/', views.generate_exit_link, name='generate_exit_link'),
    path('exit/<uuid:session_id>/', views.exit_form_portal, name='exit_form_portal'),

    # Finance URLs
    path('finance/', views.finance_dashboard, name='finance_dashboard'),
    path('finance/expenses/', views.expense_list, name='expense_list'),
    path('finance/expenses/add/', views.expense_create, name='expense_create'),
    path('finance/expenses/<int:pk>/', views.expense_detail, name='expense_detail'),
    path('finance/expenses/upload/', views.expense_upload_bulk, name='expense_upload_bulk'),
    path('finance/expenses/sample-download/', views.download_expense_sample, name='download_expense_sample'),

    path('finance/expenses/<int:pk>/edit/', views.expense_update, name='expense_edit'),
    path('finance/expenses/<int:pk>/delete/', views.expense_delete, name='expense_delete'),
    path('finance/expenses/<int:pk>/approve/', views.expense_approve, name='expense_approve'),
    path('finance/expenses/<int:pk>/reject/', views.expense_reject, name='expense_reject'),
    path('finance/compliance/', views.compliance_list, name='compliance_list'),
    path('finance/compliance/add/', views.compliance_create, name='compliance_create'),
    path('finance/compliance/upload/', views.compliance_upload_bulk, name='compliance_upload_bulk'),
    path('finance/compliance/sample-download/', views.download_compliance_sample, name='download_compliance_sample'),
    path('finance/compliance/<int:pk>/', views.compliance_detail, name='compliance_detail'),
    path('finance/compliance/<int:pk>/edit/', views.compliance_update, name='compliance_edit'),
    path('finance/compliance/<int:pk>/delete/', views.compliance_delete, name='compliance_delete'),
    path('finance/compliance/<int:pk>/mark-paid/', views.compliance_mark_paid, name='compliance_mark_paid'),
    path('finance/invoices/', views.invoice_list, name='invoice_list'),
    path('finance/invoices/add/', views.invoice_create, name='invoice_create'),
    path('finance/invoices/upload/', views.invoice_upload_bulk, name='invoice_upload_bulk'),
    path('finance/invoices/sample-download/', views.download_invoice_sample, name='download_invoice_sample'),

    path('finance/invoices/<int:pk>/', views.invoice_detail, name='invoice_detail'),
    path('finance/invoices/<int:pk>/edit/', views.invoice_update, name='invoice_edit'),
    path('finance/invoices/<int:pk>/delete/', views.invoice_delete, name='invoice_delete'),
    path('finance/bulk-update-status/', views.finance_bulk_update_status, name='finance_bulk_update_status'),
    path('ajax/get-company-employees/', views.get_company_employees, name='get_company_employees'),
    path('ajax/get-employee-projects/', views.get_employee_projects, name='get_employee_projects'),

    path('finance/receivables/', views.receivable_list, name='receivable_list'),
    path('finance/receivables/add/', views.receivable_create, name='receivable_create'),
    path('finance/receivables/upload/', views.receivable_upload_bulk, name='receivable_upload_bulk'),
    path('finance/receivables/sample-download/', views.download_receivable_sample, name='download_receivable_sample'),
    path('finance/receivables/<int:pk>/', views.receivable_detail, name='receivable_detail'),
    path('finance/receivables/<int:pk>/edit/', views.receivable_update, name='receivable_edit'),
    path('finance/receivables/<int:pk>/delete/', views.receivable_delete, name='receivable_delete'),
    path('finance/receivables/<int:pk>/mark-paid/', views.receivable_mark_paid, name='receivable_mark_paid'),

    path('finance/invoices/<int:pk>/mark-paid/', views.invoice_mark_paid, name='invoice_mark_paid'),
    path('finance/reports/', views.finance_reports, name='finance_reports'),
    path('finance/reports/export/<str:report_type>/', views.finance_report_export, name='finance_report_export'),

    # Salary Advance URLs
    path('<int:employee_id>/salary-advance/add/', views.salary_advance_create, name='salary_advance_create'),
    path('salary-advance/<int:pk>/update/', views.salary_advance_update, name='salary_advance_update'),
    path('salary-advance/<int:pk>/delete/', views.salary_advance_delete, name='salary_advance_delete'),
    path('salary-advance/<int:pk>/detail/', views.salary_advance_detail, name='salary_advance_detail'),

    # Tax Invoicing & Organization Profile URLs
    path('organization/profile/', views_invoice.organization_profile, name='organization_profile'),
    path('tax-invoices/', views_invoice.tax_invoice_list, name='tax_invoice_list'),
    path('tax-invoices/raise/', views_invoice.raise_invoice, name='raise_invoice'),
    path('tax-invoices/create/', views_invoice.tax_invoice_create, name='tax_invoice_create'),
    path('tax-invoices/<int:pk>/', views_invoice.tax_invoice_detail, name='tax_invoice_detail'),
    path('tax-invoices/<int:pk>/edit/', views_invoice.tax_invoice_update, name='tax_invoice_edit'),
    path('tax-invoices/<int:pk>/delete/', views_invoice.tax_invoice_delete, name='tax_invoice_delete'),
    path('tax-invoices/<int:pk>/pdf/', views_invoice.tax_invoice_pdf, name='tax_invoice_pdf'),
    path('tax-invoices/<int:pk>/send-email/', views_invoice.tax_invoice_send_email, name='tax_invoice_send_email'),

    # Raise Invoice AJAX APIs
    path('api/company/<int:company_id>/locations/', views_invoice.api_company_locations, name='api_company_locations'),
    path('api/company/<int:company_id>/location/<int:location_id>/employees/', views_invoice.api_company_location_employees, name='api_company_location_employees'),
]

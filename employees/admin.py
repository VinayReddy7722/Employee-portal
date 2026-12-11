
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from .models import *
from django import forms
from django.contrib.auth.models import Permission, Group
from django.utils.safestring import mark_safe
from django.contrib.admin import action

class TabbedPermissionWidget(forms.SelectMultiple):
    def render(self, name, value, attrs=None, renderer=None):
        if value is None:
            value = []
            
        selected_ids = set()
        for v in value:
            try:
                selected_ids.add(int(v))
            except (ValueError, TypeError):
                if hasattr(v, 'id'):
                    selected_ids.add(v.id)
                else:
                    try:
                        perm = Permission.objects.get(codename=v)
                        selected_ids.add(perm.id)
                    except Permission.DoesNotExist:
                        pass

        permissions = Permission.objects.select_related('content_type').all()

        TABS = {
            'COMPANIES': ['company', 'companycontact', 'companydocument'],
            'PROJECTS': ['project', 'employeeproject', 'projectcontact', 'projectdocument'],
            'EMPLOYEES': [
                'employee', 'employeeskills', 'employeeeducation', 'employeeimmigration',
                'employeepay', 'employeeexperience', 'employeefamily', 'employeeemergency',
                'employeebankdetails', 'insurancepremium', 'employeedocument', 'w4',
                'performance', 'note'
            ],
            'TIMESHEETS': ['timesheet', 'timesheetdocument'],
            'PAYROLL': ['payslip', 'payslipitem'],
            'FINANCE': ['expense', 'invoice', 'compliancepayment', 'employeemonthlymarginreport', 'receivable', 'receivablecategory'],
            'LEAVE REQUESTS': ['leaveapplication', 'leavebalance', 'compoffbalance', 'holiday', 'lopleave', 'paidleave'],
        }

        grouped_perms = {tab: {} for tab in TABS}
        grouped_perms['OTHERS'] = {}

        for perm in permissions:
            model = perm.content_type.model
            app_label = perm.content_type.app_label
            
            assigned_tab = 'OTHERS'
            for tab, models in TABS.items():
                if model in models and app_label == 'employees':
                    assigned_tab = tab
                    break
            
            if model not in grouped_perms[assigned_tab]:
                grouped_perms[assigned_tab][model] = []
            grouped_perms[assigned_tab][model].append(perm)

        action_weights = {
            'view': 0,
            'add': 1,
            'change': 2,
            'delete': 3
        }

        for tab in grouped_perms:
            for model in grouped_perms[tab]:
                def sort_key(p):
                    action = p.codename.split('_')[0]
                    return (action_weights.get(action, 99), p.codename)
                grouped_perms[tab][model] = sorted(grouped_perms[tab][model], key=sort_key)

        html = []
        container_id = "permission-tabs-" + str(name)
        
        html.append('<div class="custom-tabbed-permissions" id="' + container_id + '">')
        
        html.append("""
        <style>
            /* ===== TabbedPermissions: Professional Dark Theme ===== */
            .custom-tabbed-permissions {
                --tp-bg: #0f172a; /* slate-900 */
                --tp-card-bg: #1e293b; /* slate-800 */
                --tp-card-hover: #334155; /* slate-700 */
                --tp-panel-bg: #0f172a;
                --tp-border: #334155;
                --tp-border-hover: #475569; /* slate-600 */
                --tp-text-title: #f1f5f9; /* slate-100 */
                --tp-text-card: #e2e8f0; /* slate-200 */
                --tp-text-label: #94a3b8; /* slate-400 */
                --tp-text-label-hover: #ffffff;
                --tp-header-border: #1e293b;
            }
            
            .custom-tabbed-permissions {
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
                background: var(--tp-bg);
                border: 1px solid var(--tp-border);
                border-radius: 12px;
                overflow: hidden;
                margin-top: 10px;
                box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.3);
                width: 100%;
                max-width: 800px;
            }
            
            .perm-tabs-nav {
                display: flex;
                flex-wrap: wrap;
                background: var(--tp-card-bg);
                padding: 8px 8px 0 8px;
                border-bottom: 1px solid var(--tp-border);
                gap: 4px;
            }
            
            .perm-tab-btn {
                background: transparent;
                border: none;
                color: var(--tp-text-label);
                padding: 10px 14px;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 0.5px;
                text-transform: uppercase;
                cursor: pointer;
                border-radius: 6px 6px 0 0;
                border-bottom: 2px solid transparent;
                transition: all 0.2s ease;
            }
            
            .perm-tab-btn:hover {
                background: rgba(255, 255, 255, 0.05);
                color: var(--tp-text-title);
            }
            
            .perm-tab-btn.active {
                background: var(--tp-bg);
                color: #f74360; /* ERMS Red */
                border-bottom: 2px solid #f74360;
            }
            
            .perm-tab-panels {
                padding: 20px;
                background: var(--tp-panel-bg);
                min-height: 250px;
            }
            
            .perm-tab-panel {
                display: none;
            }
            
            .perm-tab-panel.active {
                display: block;
                animation: permFadeIn 0.3s ease;
            }
            
            @keyframes permFadeIn {
                from { opacity: 0; transform: translateY(3px); }
                to { opacity: 1; transform: translateY(0); }
            }
            
            .perm-tab-header {
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 18px;
                padding-bottom: 10px;
                border-bottom: 1px solid var(--tp-header-border);
            }
            
            .perm-tab-title {
                font-size: 14px;
                font-weight: 700;
                color: var(--tp-text-title);
                margin: 0;
                text-transform: uppercase;
                letter-spacing: 0.5px;
            }
            
            .perm-tab-actions {
                display: flex;
                gap: 12px;
                align-items: center;
            }
            
            .perm-btn-link {
                font-size: 12px;
                color: #f74360;
                background: transparent;
                border: none;
                cursor: pointer;
                font-weight: 600;
                padding: 4px 8px;
                border-radius: 4px;
                transition: background 0.2s ease;
            }
            
            .perm-btn-link:hover {
                background: rgba(247, 67, 96, 0.1);
                text-decoration: none;
            }
            
            .perm-cards-container {
                display: flex;
                flex-direction: column;
                gap: 12px;
            }
            
            .perm-card {
                display: grid;
                grid-template-columns: 200px 1fr;
                align-items: center;
                background: var(--tp-card-bg);
                border: 1px solid var(--tp-border);
                border-radius: 8px;
                padding: 12px 16px;
                transition: all 0.2s ease;
            }
            
            .perm-card:hover {
                border-color: var(--tp-border-hover);
                background: var(--tp-card-hover);
            }
            
            .perm-card-title {
                font-size: 12px;
                font-weight: 700;
                color: var(--tp-text-title);
                text-transform: capitalize;
            }
            
            .perm-checkbox-group {
                display: flex;
                flex-wrap: wrap;
                gap: 20px;
            }
            
            .perm-checkbox-label {
                display: flex;
                align-items: center;
                gap: 8px;
                font-size: 12px;
                color: var(--tp-text-label);
                cursor: pointer;
                user-select: none;
                font-weight: 500;
            }
            
            .perm-checkbox-label span {
                color: var(--tp-text-label);
                text-transform: capitalize;
            }
            
            .perm-checkbox-label input {
                cursor: pointer;
                width: 14px;
                height: 14px;
                accent-color: #f74360;
                margin: 0;
                flex-shrink: 0;
                border-radius: 3px;
                background-color: var(--tp-panel-bg);
                border: 1px solid var(--tp-border);
            }
            
            .perm-checkbox-label:hover,
            .perm-checkbox-label:hover span {
                color: var(--tp-text-label-hover);
            }
        </style>
        """)

        html.append('<div class="perm-tabs-nav">')
        for i, tab in enumerate(grouped_perms.keys()):
            active_class = "active" if i == 0 else ""
            tab_id = tab.replace(' ', '-')  # safe HTML id/selector
            html.append('<button type="button" class="perm-tab-btn ' + active_class + '" data-tab="' + tab_id + '">' + tab + '</button>')
        html.append('</div>')

        html.append('<div class="perm-tab-panels">')
        for i, (tab, models) in enumerate(grouped_perms.items()):
            active_class = "active" if i == 0 else ""
            tab_id = tab.replace(' ', '-')  # safe HTML id/selector
            html.append('<div class="perm-tab-panel ' + active_class + '" id="panel-' + tab_id + '">')
            
            html.append('<div class="perm-tab-header">')
            html.append('<h4 class="perm-tab-title">' + tab + ' Permissions</h4>')
            html.append('<div class="perm-tab-actions">')
            html.append('<button type="button" class="perm-btn-link select-all-btn">Select All</button>')
            html.append('<button type="button" class="perm-btn-link deselect-all-btn">Deselect All</button>')
            html.append('</div>')
            html.append('</div>')
            
            html.append('<div class="perm-cards-container">')
            
            if not models:
                html.append('<div style="color:#94a3b8;font-size:11px;padding:20px;text-align:center;">No permissions in this category</div>')
            
            CHILD_MODELS = {
                'companycontact': 'company',
                'employeeproject': 'project', 'projectcontact': 'project',
                'employeeskills': 'employee', 'employeeeducation': 'employee', 'employeeimmigration': 'employee',
                'employeepay': 'employee', 'employeeexperience': 'employee', 'employeefamily': 'employee',
                'employeeemergency': 'employee', 'employeebankdetails': 'employee', 'insurancepremium': 'employee',
                'w4': 'employee', 'performance': 'employee', 'note': 'employee',
                'payslipitem': 'payslip'
            }
            
            for model_name, perms in models.items():
                is_child = model_name in CHILD_MODELS
                parent_name = CHILD_MODELS.get(model_name, '')
                card_class = f"perm-card child-of-{parent_name}" if is_child else f"perm-card parent-model-{model_name}"
                style = 'style="display:none;"' if is_child else ''
                
                html.append(f'<div class="{card_class}" {style}>')
                
                friendly_name = model_name
                # Friendly name mappings for leave models
                FRIENDLY = {
                    'leaveapplication': 'Leave Application',
                    'leavebalance': 'Leave Balance',
                    'compoffbalance': 'Comp-Off Balance',
                    'lopleave': 'LOP Leave',
                    'paidleave': 'Paid Leave',
                    'holiday': 'Holiday',
                    'timesheetdocument': 'Timesheet Document',
                    'payslipitem': 'Payslip Item',
                    'compliancepayment': 'Compliance Payment',
                    'employeemonthlymarginreport': 'Monthly Margin Report',
                    'expensecategory': 'Expense Category',
                    'receivable': 'Receivable',
                    'receivablecategory': 'Receivable Category',
                }
                if model_name in FRIENDLY:
                    friendly_name = FRIENDLY[model_name]
                else:
                    friendly_name = model_name.replace('employee', '').replace('company', '').replace('project', '').strip()
                    if not friendly_name:
                        friendly_name = model_name
                    friendly_name = friendly_name.replace('_', ' ').title()
                
                html.append('<div class="perm-card-title">' + friendly_name + '</div>')
                
                html.append('<div class="perm-checkbox-group">')
                for perm in perms:
                    is_checked = "checked" if perm.id in selected_ids else ""
                    # For custom permissions, use the full name; for standard ones, use the action
                    if perm.codename.startswith('can_'):
                        # Custom permission - use full name from the permission object
                        perm_display = perm.name
                    else:
                        # Standard permission - show action (view, add, change, delete)
                        action = perm.codename.split('_')[0].title()
                        perm_display = action
                    
                    html.append('<label class="perm-checkbox-label">')
                    html.append('<input type="checkbox" name="' + name + '" value="' + str(perm.id) + '" ' + is_checked + '>')
                    html.append('<span>' + perm_display + '</span>')
                    html.append('</label>')
                html.append('</div>')
                html.append('</div>')
                
            html.append('</div>')
            html.append('</div>')
            
        html.append('</div>')
        html.append('</div>')

        html.append("""
        <script>
        (function() {
            const wrapper = document.getElementById("CONTAINER_ID");
            if (!wrapper) return;

            const tabs = wrapper.querySelectorAll(".perm-tab-btn");
            const panels = wrapper.querySelectorAll(".perm-tab-panel");

            tabs.forEach(tab => {
                tab.addEventListener("click", () => {
                    tabs.forEach(t => t.classList.remove("active"));
                    panels.forEach(p => p.classList.remove("active"));

                    tab.classList.add("active");
                    const targetPanel = wrapper.querySelector("#panel-" + tab.getAttribute("data-tab"));
                    if (targetPanel) targetPanel.classList.add("active");
                });
            });

            panels.forEach(panel => {
                const selectAll = panel.querySelector(".select-all-btn");
                const deselectAll = panel.querySelector(".deselect-all-btn");
                const checkboxes = panel.querySelectorAll(".perm-checkbox-group input[type='checkbox']");

                if (selectAll) {
                    selectAll.addEventListener("click", () => {
                        checkboxes.forEach(cb => cb.checked = true);
                    });
                }
                if (deselectAll) {
                    deselectAll.addEventListener("click", () => {
                        checkboxes.forEach(cb => cb.checked = false);
                    });
                }
            });

            // Sync parent model checkboxes to hidden child model checkboxes
            const parentCards = wrapper.querySelectorAll('.perm-card[class*="parent-model-"]');
            parentCards.forEach(parentCard => {
                const match = parentCard.className.match(/parent-model-(\w+)/);
                if (!match) return;
                const parentModel = match[1];
                const childCards = wrapper.querySelectorAll(`.child-of-${parentModel}`);
                if (childCards.length === 0) return;
                
                const parentCheckboxes = parentCard.querySelectorAll('input[type="checkbox"]');
                parentCheckboxes.forEach(pcb => {
                    pcb.addEventListener('change', (e) => {
                        const actionSpan = pcb.nextElementSibling;
                        if (!actionSpan) return;
                        const actionName = actionSpan.innerText.trim();
                        
                        childCards.forEach(childCard => {
                            const childCheckboxes = childCard.querySelectorAll('input[type="checkbox"]');
                            childCheckboxes.forEach(ccb => {
                                const childActionSpan = ccb.nextElementSibling;
                                if (childActionSpan && childActionSpan.innerText.trim() === actionName) {
                                    ccb.checked = e.target.checked;
                                }
                            });
                        });
                    });
                });
            });
        })();
        </script>
        """.replace("CONTAINER_ID", container_id))

        return mark_safe("\n".join(html))

# Employee related admin classes
class CustomUserAdmin(UserAdmin):
    model = Employee
    list_display = ('email', 'employee_id', 'first_name', 'last_name', 'probation_status', 'is_staff', 'is_superuser', 'is_active')
    list_filter = ('is_staff', 'is_active', 'status', 'probation_period_months', 'is_superuser', 'requires_timesheet')
    fieldsets = (
        (None, {'fields': ('email', 'password')}),
        ('Personal info', {'fields': ('first_name', 'last_name', 'phone_number', 'pan_number', 'aadhar_number')}),
        ('Employment', {'fields': ('employee_id', 'designation', 'teams', 'date_of_joining', 'status', 'probation_period_months', 'probation_end_date', 'uan_number', 'ip_number', 'esic', 'is_internal', 'requires_timesheet')}),
        ('Address', {'fields': ('address', 'city', 'state', 'permanent_address', 'permanent_city', 'permanent_state')}),
        ('Permissions', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
    )
    filter_horizontal = ('teams', 'groups')

    def probation_status(self, obj):
        if not obj.date_of_joining or obj.probation_period_months == 0:
            return mark_safe('<span style="color:#28a745;font-weight:600;">No Probation</span>')
        if obj.is_probation_over:
            return mark_safe('<span style="color:#28a745;font-weight:600;">Completed</span>')
        end_d = obj.effective_probation_end_date
        d_str = end_d.strftime('%d %b %Y') if end_d else ''
        return mark_safe(f'<span style="color:#dc3545;font-weight:600;">On Probation</span> <small style="color:#6c757d;">({obj.probation_period_months}m, ends {d_str})</small>')
    probation_status.short_description = "Probation"

    def get_fieldsets(self, request, obj=None):
        if request.user.is_superuser:
            return self.fieldsets
        
        # Define fieldsets for non-superusers (staff/HR/Accountant)
        # We can selectively remove fields here
        restricted_fieldsets = (
            (None, {'fields': ('email', 'password')}),
            ('Personal info', {'fields': ('first_name', 'last_name', 'phone_number')}),
            ('Employment', {'fields': ('employee_id', 'designation', 'teams', 'date_of_joining', 'status', 'probation_period_months', 'probation_end_date')}),
            ('Address', {'fields': ('address', 'city', 'state')}),
            ('Permissions', {'fields': ('is_active', 'is_staff', 'groups')}), # Hide superuser checkbox
        )
        return restricted_fieldsets

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if not request.user.is_superuser:
            # Make sure ID and designation are read-only for general staff if needed
            if 'employee_id' not in readonly: readonly.append('employee_id')
        return readonly
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('email', 'password1', 'password2', 'first_name', 'last_name', 'phone_number', 
                      'is_staff', 'is_superuser', 'is_active')}
        ),
    )
    search_fields = ('email', 'employee_id', 'first_name', 'last_name')
    ordering = ('email',)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if 'user_permissions' in form.base_fields:
            form.base_fields['user_permissions'].widget = TabbedPermissionWidget()
        return form

    def get_search_results(self, request, queryset, search_term):
        """Ensure autocomplete results are ordered by employee_id."""
        queryset, use_distinct = super().get_search_results(request, queryset, search_term)
        try:
            queryset = queryset.order_by('employee_id')
        except Exception:
            pass
        return queryset, use_distinct


class EmployeePayAdmin(admin.ModelAdmin):
    list_display = ('employee', 'salary', 'pay_frequency', 'currency')
    
    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser or request.user.groups.filter(name='Accountant').exists()

class EmployeeBankDetailsAdmin(admin.ModelAdmin):
    list_display = ('employee', 'bank_name', 'account_type')
    
    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser or request.user.groups.filter(name='Accountant').exists()

class PerformanceAdmin(admin.ModelAdmin):
    list_display = ('employee', 'review_date', 'rating', 'reviewer')
    
    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser or request.user.groups.filter(name='HR').exists()

class HolidayAdmin(admin.ModelAdmin):
    list_display = ('date', 'occasion', 'is_optional')
    list_filter = ('is_optional', 'date')
    search_fields = ('occasion',)
    ordering = ('-date',)

class EmployeeInline(admin.TabularInline):
    model = Employee
    fields = ('employee_id', 'first_name', 'last_name', 'designation')
    readonly_fields = ('employee_id', 'first_name', 'last_name', 'designation')
    extra = 0
    show_change_link = True
    verbose_name = "Team Member"
    verbose_name_plural = "Team Members"

class TeamAdmin(admin.ModelAdmin):
    list_display = ('name', 'lead')
    search_fields = ('name', 'lead__first_name', 'lead__last_name')

@action(description='Approve selected leave applications')
def approve_leaves(modeladmin, request, queryset):
    """Admin action to approve leave applications with permission check"""
    if not request.user.has_perm('employees.can_approve_leaves') and not request.user.is_superuser:
        modeladmin.message_user(request, 'You do not have permission to approve leaves.', messages.ERROR)
        return
    
    updated = queryset.filter(status='pending').update(status='approved')
    if updated > 0:
        modeladmin.message_user(request, f'{updated} leave application(s) approved successfully.', messages.SUCCESS)
    else:
        modeladmin.message_user(request, 'No pending leave applications to approve.', messages.WARNING)

@action(description='Reject selected leave applications')
def reject_leaves(modeladmin, request, queryset):
    """Admin action to reject leave applications with permission check"""
    if not request.user.has_perm('employees.can_approve_leaves') and not request.user.is_superuser:
        modeladmin.message_user(request, 'You do not have permission to reject leaves.', messages.ERROR)
        return
    
    updated = queryset.filter(status='pending').update(status='rejected')
    if updated > 0:
        modeladmin.message_user(request, f'{updated} leave application(s) rejected successfully.', messages.SUCCESS)
    else:
        modeladmin.message_user(request, 'No pending leave applications to reject.', messages.WARNING)

class LeaveApplicationAdmin(admin.ModelAdmin):
    list_display = ('employee', 'start_date', 'end_date', 'leave_type', 'status', 'leave_category')
    list_filter = ('status', 'leave_type', 'leave_category')
    search_fields = ('employee__first_name', 'employee__last_name', 'employee__email', 'reason')
    autocomplete_fields = ('employee',)
    actions = [approve_leaves, reject_leaves]
    
    def get_actions(self, request):
        """Filter actions based on user permissions"""
        actions = super().get_actions(request)
        # Only show approve/reject actions if user has permission
        if not request.user.has_perm('employees.can_approve_leaves') and not request.user.is_superuser:
            actions.pop('approve_leaves', None)
            actions.pop('reject_leaves', None)
        return actions

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if 'employee' in form.base_fields:
            # Order by employee ID
            form.base_fields['employee'].queryset = Employee.objects.order_by('employee_id')
            # Add custom class for styling
            form.base_fields['employee'].widget.attrs.update({
                'class': 'select2-black',
                'style': 'background-color:#000000;color:#ffffff;'
            })
            # Preserve readable label
            form.base_fields['employee'].label_from_instance = lambda emp: f"{emp.employee_id} - {emp.full_name.strip()}" if emp.full_name.strip() else f"{emp.employee_id} - {emp.first_name} {emp.last_name}".strip()
        return form

    class Media:
        css = {
            'all': ('employees/css/admin_custom.css',)
        }

# Register models with admin site
admin.site.register(Team, TeamAdmin)
admin.site.register(Employee, CustomUserAdmin)
admin.site.register(LeaveApplication, LeaveApplicationAdmin)
admin.site.register(EmployeeSkills)
admin.site.register(EmployeeEducation)
admin.site.register(EmployeeImmigration)
admin.site.register(EmployeePay, EmployeePayAdmin)
admin.site.register(EmployeeExperience)
admin.site.register(EmployeeFamily)
admin.site.register(EmployeeEmergency)
admin.site.register(EmployeeBankDetails, EmployeeBankDetailsAdmin)
admin.site.register(InsurancePremium)
admin.site.register(EmployeeDocument)
admin.site.register(W4)
admin.site.register(Performance, PerformanceAdmin)
admin.site.register(Note)
admin.site.register(Payslip)
admin.site.register(PayslipItem)
admin.site.register(SalaryAdvance)

# 2. Project section
admin.site.register(Project)
admin.site.register(EmployeeProject)
admin.site.register(ProjectContact)
admin.site.register(ProjectDocument)
admin.site.register(Timesheet)
admin.site.register(TimesheetDocument)

# 3. Company section
admin.site.register(CompanyContact)
admin.site.register(CompanyDocument)

# 4. History section
admin.site.register(History)

# 5. Others
admin.site.register(Holiday, HolidayAdmin)
admin.site.register(LeaveBalance)
admin.site.register(CompOffBalance)
admin.site.register(EmploymentDetails)
admin.site.register(Receivable)
admin.site.register(ReceivableCategory)

# Update model Meta options
Project._meta.verbose_name_plural = 'Projects'
EmployeeSkills._meta.verbose_name_plural = 'Employee Skills'
EmployeeProject._meta.verbose_name = 'Project Assignment'
EmployeeProject._meta.verbose_name_plural = 'Project Assignments'
EmployeeFamily._meta.verbose_name_plural = 'Employee Families'
EmployeeEmergency._meta.verbose_name_plural = 'Employee Emergency Contacts'
EmployeeBankDetails._meta.verbose_name_plural = 'Employee Bank Details'
EmployeeExperience._meta.verbose_name_plural = 'Employee Experience'
CompanyContact._meta.verbose_name_plural = 'Company Contacts'
ProjectContact._meta.verbose_name_plural = 'Project Contacts'
ProjectDocument._meta.verbose_name_plural = 'Project Documents'
CompanyDocument._meta.verbose_name_plural = 'Company Documents'
TimesheetDocument._meta.verbose_name_plural = 'Timesheet Documents'
History._meta.verbose_name_plural = 'History'
EmploymentDetails._meta.verbose_name_plural = 'Employment History'
LeaveApplication._meta.verbose_name_plural = 'Leave Applications'
LeaveBalance._meta.verbose_name_plural = 'Leave Balances'
CompOffBalance._meta.verbose_name_plural = 'Comp-Off Balances'

class CustomGroupAdmin(admin.ModelAdmin):
    list_display = ('name',)
    search_fields = ('name',)
    
    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if 'permissions' in form.base_fields:
            form.base_fields['permissions'].widget = TabbedPermissionWidget()
        return form

try:
    admin.site.unregister(Group)
except admin.sites.NotRegistered:
    pass
admin.site.register(Group, CustomGroupAdmin)


# --- Invoicing & Organization Master Admin ---
from .models import (
    Company, CompanyLocation, CompanyBankAccount,
    CompanySignatory, ServiceCatalog, TaxInvoice, TaxInvoiceLineItem
)

class CompanyLocationInline(admin.TabularInline):
    model = CompanyLocation
    extra = 1

class CompanyBankAccountInline(admin.TabularInline):
    model = CompanyBankAccount
    extra = 1

class CompanySignatoryInline(admin.TabularInline):
    model = CompanySignatory
    extra = 1

try:
    admin.site.unregister(Company)
except admin.sites.NotRegistered:
    pass

@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ('company_name', 'is_internal_company', 'cin_number', 'pan_number', 'location')
    list_filter = ('is_internal_company',)
    search_fields = ('company_name', 'cin_number', 'pan_number')
    inlines = [CompanyLocationInline, CompanyBankAccountInline, CompanySignatoryInline]

@admin.register(CompanyLocation)
class CompanyLocationAdmin(admin.ModelAdmin):
    list_display = ('company', 'location_name', 'state', 'state_code', 'gstin', 'is_primary')
    list_filter = ('state', 'is_primary', 'company')
    search_fields = ('location_name', 'gstin', 'address', 'company__company_name')

@admin.register(CompanyBankAccount)
class CompanyBankAccountAdmin(admin.ModelAdmin):
    list_display = ('company', 'bank_name', 'account_number', 'ifsc_code', 'branch_name', 'is_default')
    list_filter = ('bank_name', 'is_default', 'company')

@admin.register(CompanySignatory)
class CompanySignatoryAdmin(admin.ModelAdmin):
    list_display = ('company', 'name', 'designation', 'is_default')
    list_filter = ('is_default', 'company')

@admin.register(ServiceCatalog)
class ServiceCatalogAdmin(admin.ModelAdmin):
    list_display = ('service_name', 'sac_code', 'default_tax_rate')
    search_fields = ('service_name', 'sac_code')

class TaxInvoiceLineItemInline(admin.TabularInline):
    model = TaxInvoiceLineItem
    extra = 1

@admin.register(TaxInvoice)
class TaxInvoiceAdmin(admin.ModelAdmin):
    list_display = ('invoice_number', 'period_of_invoice', 'supplier_company', 'recipient_company', 'invoice_date', 'total_amount', 'status')
    list_filter = ('status', 'period_of_invoice', 'supplier_company', 'recipient_company')
    search_fields = ('invoice_number', 'recipient_company__company_name')
    inlines = [TaxInvoiceLineItemInline]
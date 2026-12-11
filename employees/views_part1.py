
@login_required(login_url='login')
def experience_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = EmployeeExperienceForm(request.POST, request.FILES)
        if form.is_valid():
            experience = form.save(commit=False)
            experience.employee = employee
            experience.save()
            messages.success(request, 'Experience details added successfully.')
            return redirect('employee_detail', pk=employee.pk)
    else:
        form = EmployeeExperienceForm()
    return render(request, 'employees/experience_form.html', {'form': form, 'employee': employee})

@login_required(login_url='login')
def experience_update(request, pk):
    experience = get_object_or_404(EmployeeExperience, pk=pk)
    if request.method == 'POST':
        form = EmployeeExperienceForm(request.POST, request.FILES, instance=experience)
        if form.is_valid():
            form.save()
            messages.success(request, 'Experience details updated successfully.')
            return redirect('employee_detail', pk=experience.employee.pk)
    else:
        form = EmployeeExperienceForm(instance=experience)
    return render(request, 'employees/experience_form.html', {'form': form, 'employee': experience.employee})

@login_required(login_url='login')
def experience_delete(request, pk):
    experience = get_object_or_404(EmployeeExperience, pk=pk)
    employee_pk = experience.employee.pk
    experience.delete()
    messages.success(request, 'Experience details deleted successfully.')
    return redirect('employee_detail', pk=employee_pk)

@login_required(login_url='login')
def experience_detail(request, pk):
    experience = get_object_or_404(EmployeeExperience, pk=pk)
    return render(request, 'employees/experience_detail.html', {'experience': experience})

@login_required(login_url='login')
def pay_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    latest_pay = EmployeePay.objects.filter(employee=employee).order_by('-insert_date_time').first()
    
    initial_data = {}
    if latest_pay:
        initial_data = {
            'pay_frequency': latest_pay.pay_frequency,
            'bonus': latest_pay.bonus,
            'currency': latest_pay.currency,
            'pf_number': latest_pay.pf_number,
            'uan': latest_pay.uan,
            'esic': latest_pay.esic,
        }

    if request.method == 'POST':
        form = EmployeePayForm(request.POST, request.FILES, initial=initial_data, employee=employee)
        if form.is_valid():
            pay = form.save(commit=False)
            pay.employee = employee
            pay.save()
            messages.success(request, 'Pay details added successfully.')
            return redirect('employee_dashboard', pk=employee.pk)
    else:
        form = EmployeePayForm(initial=initial_data, employee=employee)
        
    return render(request, 'employees/pay_form.html', {
        'form': form,
        'employee': employee,
        'action': 'Add',
        'has_previous_pay': latest_pay is not None
    })

@login_required(login_url='login')
def pay_update(request, pk):
    pay = get_object_or_404(EmployeePay, pk=pk)
    first_pay = EmployeePay.objects.filter(employee=pay.employee).order_by('effective_date', 'insert_date_time').first()
    has_previous_pay = first_pay is not None and pay.pk != first_pay.pk

    if request.method == 'POST':
        form = EmployeePayForm(request.POST, request.FILES, instance=pay, employee=pay.employee)
        if form.is_valid():
            form.save()
            messages.success(request, 'Pay details updated successfully.')
            return redirect('employee_detail', pk=pay.employee.pk)
    else:
        form = EmployeePayForm(instance=pay, employee=pay.employee)

    return render(request, 'employees/pay_form.html', {
        'form': form,
        'employee': pay.employee,
        'action': 'Update',
        'has_previous_pay': has_previous_pay
    })

@login_required(login_url='login')
def pay_delete(request, pk):
    pay = get_object_or_404(EmployeePay, pk=pk)
    employee_pk = pay.employee.pk
    pay.delete()
    messages.success(request, 'Pay details deleted successfully.')
    return redirect('employee_detail', pk=employee_pk)

@login_required(login_url='login')
def pay_detail(request, pk):
    pay = get_object_or_404(EmployeePay, pk=pk)
    return render(request, 'employees/pay_detail.html', {'pay': pay})

@login_required(login_url='login')
def project_list(request):
    projects = Project.objects.all()
    return render(request, 'employees/project_list.html', {'projects': projects})

@login_required(login_url='login')
def project_create(request):
    if request.method == 'POST':
        form = ProjectForm(request.POST, request.FILES)
        if form.is_valid():
            project = form.save()
            messages.success(request, 'Project created successfully.')
            return redirect('project_detail', pk=project.pk)
    else:
        form = ProjectForm()
    return render(request, 'employees/project_form.html', {'form': form})

@login_required(login_url='login')
def project_detail(request, pk):
    project = get_object_or_404(Project, pk=pk)
    return render(request, 'employees/project_detail.html', {'project': project})

@login_required(login_url='login')
def project_update(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if request.method == 'POST':
        form = ProjectForm(request.POST, request.FILES, instance=project)
        if form.is_valid():
            form.save()
            messages.success(request, 'Project updated successfully.')
            return redirect('project_detail', pk=project.pk)
    else:
        form = ProjectForm(instance=project)
    return render(request, 'employees/project_form.html', {'form': form, 'project': project})

@login_required(login_url='login')
def project_delete(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if request.method == 'POST':
        project.delete()
        messages.success(request, 'Project deleted successfully.')
        return redirect('project_list')
    return render(request, 'employees/project_confirm_delete.html', {'project': project})

@login_required(login_url='login')
def project_document_create(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    if request.method == 'POST':
        form = ProjectDocumentForm(request.POST, request.FILES)
        if form.is_valid():
            document = form.save(commit=False)
            document.project = project
            document.uploaded_by = request.user
            document.save()
            messages.success(request, 'Project document uploaded successfully.')
            return redirect('project_detail', pk=project.pk)
    else:
        form = ProjectDocumentForm()
    return render(request, 'employees/project_document_form.html', {'form': form, 'project': project})

@login_required(login_url='login')
def project_document_update(request, pk):
    document = get_object_or_404(ProjectDocument, pk=pk)
    if request.method == 'POST':
        form = ProjectDocumentForm(request.POST, request.FILES, instance=document)
        if form.is_valid():
            form.save()
            messages.success(request, 'Project document updated successfully.')
            return redirect('project_detail', pk=document.project.pk)
    else:
        form = ProjectDocumentForm(instance=document)
    return render(request, 'employees/project_document_form.html', {'form': form, 'project': document.project})

@login_required(login_url='login')
def employee_project_create(request, employee_id):
    employee = get_object_or_404(Employee, pk=employee_id)
    if request.method == 'POST':
        form = EmployeeProjectForm(request.POST)
        if form.is_valid():
            assignment = form.save(commit=False)
            assignment.employee = employee
            assignment.save()
            messages.success(request, 'Project assigned successfully.')
            return redirect('employee_detail', pk=employee.pk)
    else:
        form = EmployeeProjectForm()
    return render(request, 'employees/employee_project_form.html', {'form': form, 'employee': employee})

@login_required(login_url='login')
def employee_project_assignment_detail(request, pk):
    assignment = get_object_or_404(EmployeeProject, pk=pk)
    return render(request, 'employees/employee_project_detail.html', {'assignment': assignment})

@login_required(login_url='login')
def employee_project_assignment_update(request, pk):
    assignment = get_object_or_404(EmployeeProject, pk=pk)
    if request.method == 'POST':
        form = EmployeeProjectForm(request.POST, instance=assignment)
        if form.is_valid():
            form.save()
            messages.success(request, 'Project assignment updated successfully.')
            return redirect('employee_detail', pk=assignment.employee.pk)
    else:
        form = EmployeeProjectForm(instance=assignment)
    return render(request, 'employees/employee_project_form.html', {'form': form, 'employee': assignment.employee})

@login_required(login_url='login')
def employee_project_assignment_delete(request, pk):
    assignment = get_object_or_404(EmployeeProject, pk=pk)
    employee_pk = assignment.employee.pk
    assignment.delete()
    messages.success(request, 'Project assignment deleted successfully.')
    return redirect('employee_detail', pk=employee_pk)

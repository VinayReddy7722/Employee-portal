from django.urls import path, include
from django.contrib import admin

admin.site.site_header = 'Employee Management System'
admin.site.site_title = 'EMS Admin Portal'
admin.site.index_title = 'Welcome to EMS Administration'

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('employees.urls')),
] 
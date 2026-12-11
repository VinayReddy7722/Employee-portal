from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth import views as auth_views
from employees import views

# Admin site customization
admin.site.site_header = 'Employee Management System'
admin.site.site_title = 'EMS Admin Portal'
admin.site.index_title = 'Welcome to EMS Administration'

from django.views.generic.base import RedirectView

urlpatterns = [
    path('favicon.ico', RedirectView.as_view(url='/static/favicon.ico')),
    path('admin/holidays/upload', views.holiday_upload, name='holiday_upload'),
    path('admin/holidays/sample/', views.download_holiday_sample_csv, name='download_holiday_sample_csv'),
    path('admin/', admin.site.urls),  # Admin URLs
    path('', views.custom_login, name='login'),  # Root URL is login
    path('employees/', include('employees.urls')),  # All employee URLs require authentication
]

# Add media serving for both development and production
from django.views.static import serve
from django.urls import re_path

# Add media serving for both development and production
urlpatterns += [
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
] 
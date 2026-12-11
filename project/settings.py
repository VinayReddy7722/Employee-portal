from pathlib import Path
import os

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = 'django-insecure-your-secret-key-here'

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = True

ALLOWED_HOSTS = ['127.0.0.1', 'localhost', '0.0.0.0', '192.168.4.70', '10.10.2.63', '13.203.203.27', 'emp.mlopssol.com', 'appointment.ivacbd.com']
CSRF_TRUSTED_ORIGINS = [
    'http://127.0.0.1:8000', 
    'http://localhost:8000', 
    'http://192.168.4.70:8000',
    'http://127.0.0.1',
    'http://localhost',
    'http://192.168.4.70',
    'http://10.10.2.63:8000',
    'http://10.10.2.63:8001',
    'http://10.9.40.11:8000',
    'http://13.203.203.27:8000',
    'http://13.203.203.27',
    'http://emp.mlopssol.com',
    'https://emp.mlopssol.com'
]
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_SAMESITE = 'Lax'
SECURE_CROSS_ORIGIN_OPENER_POLICY = None


# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'widget_tweaks',
    'employees',
]

# Admin site settings
ADMIN_URL = 'admin/'

# Admin site customization
ADMIN_SITE_HEADER = "Employee Management System"
ADMIN_SITE_TITLE = "EMS Admin Portal"
ADMIN_INDEX_TITLE = "Welcome to EMS Administration"

# Add session settings
# SESSION_COOKIE_AGE = 86400  # 24 hours in seconds
# SESSION_EXPIRE_AT_BROWSER_CLOSE = False

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'employees.middleware.CurrentUserMiddleware',
]

ROOT_URLCONF = 'project.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],  # For base.html
        'APP_DIRS': True,

        
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.media',
                'django.template.context_processors.csrf',
                'employees.context_processors.leave_notifications',
            ],
        },
    },
]

WSGI_APPLICATION = 'project.wsgi.application'

# Database
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': 'Django',
        'USER': 'root',
        'PASSWORD': 'Vinay@bittu',
        'HOST': '127.0.0.1',
        'PORT': '3306',
        'OPTIONS': {
            'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
            'charset': 'utf8mb4',
        }
    }
}

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
STATICFILES_DIRS = [
    os.path.join(BASE_DIR, 'employees/static'),
]

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Media files configuration
MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')

# Create media directories with proper permissions
DOCUMENTS_ROOT = os.path.join(MEDIA_ROOT, 'documents')
for directory in [MEDIA_ROOT, DOCUMENTS_ROOT]:
    if not os.path.exists(directory):
        os.makedirs(directory, mode=0o755)

# Custom User Model
AUTH_USER_MODEL = 'employees.Employee'

# Document settings
ALLOWED_DOCUMENT_TYPES = {
    'application/pdf': 'pdf',
    'image/jpeg': 'image',
    'image/png': 'image',
    'image/gif': 'image',
    'application/msword': 'word',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document': 'word',
    'application/vnd.ms-excel': 'excel',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': 'excel',
}

# File preview settings
FILE_PREVIEW_MAX_SIZE = 5 * 1024 * 1024  # 5MB 

# File upload settings
FILE_UPLOAD_PERMISSIONS = 0o644
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o755

# Increase upload limits for base64 preview persistence
DATA_UPLOAD_MAX_MEMORY_SIZE = 104857600  # 50MB
FILE_UPLOAD_MAX_MEMORY_SIZE = 104857600  # 50MB

# Password settings
# PASSWORD_HASHERS = [
#     'django.contrib.auth.hashers.PBKDF2PasswordHasher',
# ]

# Default password for all new employees
# DEFAULT_PASSWORD = 'Vinay@123'  # You can change this 

# Add back authentication backends
AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
]

# Add these settings at the bottom of the file
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'employee_list'
LOGOUT_REDIRECT_URL = 'login'

# Import email settings from config file
from .config import (
    EMAIL_BACKEND,
    EMAIL_HOST,
    EMAIL_PORT,
    EMAIL_USE_TLS,
    EMAIL_HOST_USER,
    EMAIL_HOST_PASSWORD,
    DEFAULT_FROM_EMAIL,
    SERVER_EMAIL
)

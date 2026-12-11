import os
import django
import sys
import configparser

# Add project root to path
sys.path.append('d:\\Vinay\\0405_erms - Copy')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from django.core.mail import send_mail
from django.conf import settings

def test_onboarding_email():
    print("Testing onboarding completion email logic...")
    
    # Simulate the logic in handle_nda_step
    try:
        admin_emails = []
        config_path = os.path.join(settings.BASE_DIR, 'leaveemail_config.ini')
        if os.path.exists(config_path):
            config = configparser.ConfigParser()
            config.read(config_path)
            if 'Leave' in config and 'admin_emails' in config['Leave']:
                admin_emails = [e.strip() for e in config['Leave']['admin_emails'].split(',') if e.strip()]
        
        print(f"Admin emails from config: {admin_emails}")
        
        if not admin_emails:
            from employees.models import Employee
            admins = Employee.objects.filter(is_superuser=True).exclude(email='')
            admin_emails = [admin.email for admin in admins]
            print(f"Fallback admin emails: {admin_emails}")

        if admin_emails:
            candidate_name = "Test Candidate"
            subject = f'Onboarding Completed: {candidate_name}'
            message = "This is a test notification for onboarding completion."
            
            print(f"Attempting to send mail from {settings.DEFAULT_FROM_EMAIL} to {admin_emails}...")
            send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, admin_emails, fail_silently=False)
            print("Email sent successfully!")
        else:
            print("No admin emails found to send to.")
            
    except Exception as e:
        print(f"Failed to send email: {e}")

if __name__ == "__main__":
    test_onboarding_email()

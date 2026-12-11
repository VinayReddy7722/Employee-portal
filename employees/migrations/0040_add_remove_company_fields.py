from django.db import migrations, models

class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0039_remove_company_values'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='company',
            name='website',
        ),
        migrations.RemoveField(
            model_name='company',
            name='industry',
        ),
    ] 
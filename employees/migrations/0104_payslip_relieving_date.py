# Generated migration for adding relieving_date to Payslip model

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0102_employeepay_effective_date'),
    ]

    operations = [
        migrations.AddField(
            model_name='payslip',
            name='relieving_date',
            field=models.DateField(blank=True, help_text="Employee's relieving date for this payslip period", null=True),
        ),
    ]

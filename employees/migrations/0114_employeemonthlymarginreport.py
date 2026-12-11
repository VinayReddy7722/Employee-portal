from django.db import migrations, models
import django.core.validators


class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0113_employeepay_rate_card'),
    ]

    operations = [
        migrations.CreateModel(
            name='EmployeeMonthlyMarginReport',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('year', models.PositiveIntegerField()),
                ('month', models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(12)])),
                ('start_date', models.DateField()),
                ('end_date', models.DateField()),
                ('report_data', models.JSONField(blank=True, default=dict)),
                ('total_margin', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('saved_pdf_file', models.CharField(blank=True, default='', max_length=255)),
                ('source', models.CharField(choices=[('auto', 'Auto'), ('manual', 'Manual')], default='auto', max_length=20)),
                ('generated_at', models.DateTimeField(auto_now=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('employee', models.ForeignKey(on_delete=models.deletion.CASCADE, related_name='monthly_margin_reports', to='employees.employee')),
            ],
            options={
                'ordering': ['-year', '-month', '-generated_at'],
                'unique_together': {('employee', 'year', 'month')},
            },
        ),
    ]
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0014_create_timesheet'),
    ]

    operations = [
        migrations.CreateModel(
            name='W4',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('filing_status', models.CharField(choices=[('single', 'Single'), ('married', 'Married'), ('head_of_household', 'Head of Household'), ('married_separate', 'Married Filing Separately')], max_length=20)),
                ('multiple_jobs', models.BooleanField(default=False)),
                ('dependents', models.IntegerField(default=0)),
                ('other_income', models.DecimalField(decimal_places=2, default=0, max_digits=10)),
                ('deductions', models.DecimalField(decimal_places=2, default=0, max_digits=10)),
                ('extra_withholding', models.DecimalField(decimal_places=2, default=0, max_digits=10)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('employee', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='w4_details', to='employees.employee')),
            ],
            options={
                'verbose_name': 'W4 Form',
                'verbose_name_plural': 'W4 Forms',
            },
        ),
    ] 
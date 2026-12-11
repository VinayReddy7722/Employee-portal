from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0012_create_note'),
    ]

    operations = [
        migrations.CreateModel(
            name='EmployeeEmergency',
            fields=[
                ('emergency_id', models.AutoField(primary_key=True, serialize=False)),
                ('contact_name', models.CharField(max_length=100)),
                ('relationship', models.CharField(max_length=50)),
                ('contact_number', models.CharField(max_length=10)),
                ('email', models.EmailField(blank=True, null=True)),
                ('insert_date_time', models.DateTimeField(auto_now_add=True)),
                ('update_date_time', models.DateTimeField(auto_now=True)),
                ('employee', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='employees.employee')),
            ],
            options={
                'verbose_name': 'Employee Emergency Contact',
                'verbose_name_plural': 'Employee Emergency Contacts',
            },
        ),
    ] 
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0010_create_document'),
    ]

    operations = [
        migrations.CreateModel(
            name='EmployeeEducation',
            fields=[
                ('education_id', models.AutoField(primary_key=True, serialize=False)),
                ('institution', models.CharField(blank=True, max_length=100, null=True)),
                ('institution_location', models.CharField(blank=True, max_length=100, null=True)),
                ('institution_type', models.CharField(choices=[('university', 'University'), ('college', 'College'), ('technical', 'Technical School'), ('other', 'Other')], default='university', max_length=20)),
                ('degree', models.CharField(max_length=100)),
                ('degree_type', models.CharField(blank=True, max_length=50, null=True)),
                ('field_of_study', models.CharField(blank=True, max_length=100, null=True)),
                ('major', models.CharField(blank=True, max_length=100, null=True)),
                ('minor', models.CharField(blank=True, max_length=100, null=True)),
                ('specialization', models.CharField(blank=True, max_length=100, null=True)),
                ('start_date', models.DateField(blank=True, null=True)),
                ('graduation_date', models.DateField()),
                ('gpa', models.DecimalField(blank=True, decimal_places=2, max_digits=3, null=True)),
                ('honors', models.TextField(blank=True, null=True)),
                ('thesis_title', models.CharField(blank=True, max_length=200, null=True)),
                ('activities', models.TextField(blank=True, null=True)),
                ('certifications', models.TextField(blank=True, null=True)),
                ('notes', models.TextField(blank=True, null=True)),
                ('insert_date_time', models.DateTimeField(auto_now_add=True)),
                ('update_date_time', models.DateTimeField(auto_now=True)),
                ('employee', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='employees.employee')),
            ],
            options={
                'verbose_name': 'Employee Education',
                'verbose_name_plural': 'Employee Education',
            },
        ),
    ] 
from django.db import migrations, models

class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0030_update_document_type'),
    ]

    operations = [
        migrations.AddField(
            model_name='w4',
            name='multiple_jobs',
            field=models.BooleanField(default=False, verbose_name='Multiple Jobs or Spouse Works'),
        ),
        migrations.AddField(
            model_name='w4',
            name='dependents_count',
            field=models.IntegerField(default=0, verbose_name='Number of Dependents'),
        ),
        migrations.AddField(
            model_name='w4',
            name='other_income',
            field=models.DecimalField(decimal_places=2, default=0.00, max_digits=10, verbose_name='Other Income (not from jobs)'),
        ),
        migrations.AddField(
            model_name='w4',
            name='deductions',
            field=models.DecimalField(decimal_places=2, default=0.00, max_digits=10, verbose_name='Deductions'),
        ),
    ] 
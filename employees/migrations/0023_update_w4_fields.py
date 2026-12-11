from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [
        ('employees', '0022_update_w4_structure'),
    ]

    operations = [
        migrations.AlterField(
            model_name='w4',
            name='total_allowances',
            field=models.IntegerField(default=0, verbose_name='Total Allowances'),
        ),
        migrations.AlterField(
            model_name='w4',
            name='additional_withholding',
            field=models.DecimalField(decimal_places=2, default=0.0, max_digits=10, verbose_name='Additional Withholding'),
        ),
    ] 
from django.db import migrations, models

class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0033_rename_company_address_company_location_and_more'),
    ]

    operations = [
        migrations.AlterField(
            model_name='project',
            name='technology',
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
    ] 
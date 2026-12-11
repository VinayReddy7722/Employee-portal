from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0105_alter_companydocument_document_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='leaveapplication',
            name='half_day_date',
            field=models.DateField(blank=True, null=True),
        ),
    ]

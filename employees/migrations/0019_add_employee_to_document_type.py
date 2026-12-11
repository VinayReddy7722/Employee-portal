from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0018_create_document_type'),
    ]

    operations = [
        migrations.AddField(
            model_name='documenttype',
            name='employee',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, to='employees.employee'),
        ),
    ] 
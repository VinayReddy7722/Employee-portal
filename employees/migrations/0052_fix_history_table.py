from django.db import migrations

class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0051_fix_history_table_structure'),
    ]

    operations = [
        migrations.RunSQL(
            """
            UPDATE employees_history
            SET table_name = 'Employee'
            WHERE tab = 'Authentication';
            """,
            reverse_sql="""
            -- No reverse SQL needed as this is a data fix
            """
        ),
    ] 
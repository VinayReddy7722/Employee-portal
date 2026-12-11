from django.db import migrations

class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0050_history_record_name'),
    ]

    operations = [
        migrations.RunSQL(
            """
            DROP TABLE IF EXISTS employees_history_temp;
            CREATE TABLE employees_history_temp (
                id bigint AUTO_INCREMENT PRIMARY KEY,
                date_time datetime(6) NOT NULL,
                tab varchar(100) NOT NULL,
                table_name varchar(100) NOT NULL,
                action varchar(20) NOT NULL DEFAULT 'update',
                record_id varchar(50) NOT NULL,
                record_name varchar(255) NULL,
                field varchar(100) NOT NULL,
                old_value longtext NULL,
                new_value longtext NULL,
                updated_by varchar(254) NOT NULL
            );
            INSERT INTO employees_history_temp (
                id, date_time, tab, table_name, action, record_id, 
                record_name, field, old_value, new_value, updated_by
            )
            SELECT 
                id, date_time, tab, tab as table_name, 'update' as action, record_id,
                record_name, field, old_value, new_value, updated_by
            FROM employees_history;
            DROP TABLE employees_history;
            RENAME TABLE employees_history_temp TO employees_history;
            """,
            reverse_sql="""
            DROP TABLE IF EXISTS employees_history;
            """
        ),
    ] 
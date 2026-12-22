from django.db import migrations

TABLE = "field_auditentry"


def trigger(event):
    return f"""
        CREATE TRIGGER audit_no_{event.lower()} BEFORE {event} ON {TABLE}
        BEGIN SELECT RAISE(ABORT, 'audit entries cannot be changed'); END;"""


class Migration(migrations.Migration):
    dependencies = [("field", "0001_initial")]
    operations = [
        migrations.RunSQL(trigger(event), f"DROP TRIGGER audit_no_{event.lower()}")
        for event in ("UPDATE", "DELETE")
    ]

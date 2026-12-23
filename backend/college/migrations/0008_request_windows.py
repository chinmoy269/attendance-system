"""Temporary shared counters for the PostgreSQL worker pool, outside snapshots."""
from django.db import migrations


def create(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            CREATE TABLE college_request_window (
                bucket varchar(64) PRIMARY KEY,
                expires timestamptz NOT NULL,
                hits integer NOT NULL
            )
        """)
        schema_editor.execute("CREATE INDEX college_window_expiry ON college_request_window (expires)")


def drop(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP TABLE college_request_window")


class Migration(migrations.Migration):
    dependencies = [("college", "0007_policy_contact_email_policy_contact_phone")]
    operations = [migrations.RunPython(create, drop)]

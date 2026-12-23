from django.db import migrations


def protect(apps, schema_editor):
    from college.authentication import seal
    User = apps.get_model("college", "User")
    for user in User.objects.using(schema_editor.connection.alias).exclude(otp_key=""):
        if len(user.otp_key) <= 64:
            user.otp_key = seal(user.otp_key)
            user.save(update_fields=["otp_key"])


class Migration(migrations.Migration):
    dependencies = [("college", "0003_alter_user_otp_key")]
    operations = [migrations.RunPython(protect, migrations.RunPython.noop)]

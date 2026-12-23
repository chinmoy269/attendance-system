import pyotp
from college.authentication import seal, verified_step
from django.core.management.base import BaseCommand, CommandError
from college.models import User


class Command(BaseCommand):
    help = "Pair an existing superuser with an authenticator from a private console"

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, username, **options):
        user = User.objects.get(username=username, is_superuser=True)
        if user.otp_key:
            raise CommandError("Already paired")
        key = pyotp.random_base32()
        self.stdout.write(f"Enter this time-based key in your authenticator: {key}")
        step = verified_step(key, input("Six-digit code: ").strip())
        if step is None:
            raise CommandError("Invalid code. Pairing cancelled.")
        if not User.objects.filter(pk=user.pk, otp_key="").update(otp_key=seal(key), last_step=step):
            raise CommandError("Already paired")
        self.stdout.write("Pairing complete. Use the next code to sign in.")

from getpass import getpass
import pyotp
from college.authentication import seal, verified_step
import qrcode
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from college.models import User


class Command(BaseCommand):
    help = "Create the first administrator and pair an authenticator privately"

    def handle(self, **options):
        if User.objects.filter(is_superuser=True).exists():
            raise CommandError("The first administrator already exists.")
        self.stdout.write("Review http://127.0.0.1:8010/terms/ and http://127.0.0.1:8010/privacy/")
        if input("Allow account data storage and accept the Terms and Conditions? Type YES: ").strip() != "YES":
            raise CommandError("Setup cancelled. No administrator created.")
        username = input("Administrator ID: ").strip()
        user = User(username=username, is_superuser=True, is_staff=True)
        password = getpass("New password: ")
        if password != getpass("Confirm password: "):
            raise CommandError("Passwords differ.")
        user.set_password(password)
        try:
            user.full_clean()
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        key = pyotp.random_base32()
        totp = pyotp.TOTP(key)
        qr = qrcode.QRCode(border=2)
        qr.add_data(totp.provisioning_uri(name=username, issuer_name="Campus Attendance"))
        self.stdout.write("Scan this private QR with your authenticator or enter the key below.")
        if self.stdout.isatty():
            qr.print_ascii(invert=True)
        self.stdout.write(key)
        step = verified_step(key, input("Six-digit code: ").strip())
        if step is None:
            raise CommandError("Pairing failed. No account created.")
        user.last_step = step
        user.otp_key = seal(key)
        user.accept_terms()
        user.save()
        self.stdout.write("Administrator created. Close this console to hide the key. Use the next code to sign in.")

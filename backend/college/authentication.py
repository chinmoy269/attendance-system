import base64
import time

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth import logout
from django.utils.crypto import salted_hmac

from .models import User


def cipher():
    digest = salted_hmac("college.otp", "pairing", secret=settings.SECRET_KEY, algorithm="sha256").digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def seal(key):
    return cipher().encrypt(key.encode()).decode()


def verified_step(secret, code):
    if not (len(code) == 6 and code.isascii() and code.isdigit()):
        return None
    now = time.time()
    step = int(now) // 30
    # Allow a short grace period while a submitted code rolls over.
    for candidate in (step, step - 1):
        if candidate < step and now % 30 > 5:
            break
        if pyotp.TOTP(secret).verify(code, for_time=candidate * 30):
            return candidate
    return None


def consume(user, code):
    if not (user.is_staff and user.is_superuser and user.otp_key):
        return False
    try:
        secret = cipher().decrypt(user.otp_key.encode()).decode()
    except InvalidToken:
        return False
    step = verified_step(secret, code)
    return step is not None and bool(User.objects.filter(pk=user.pk, last_step__lt=step).update(last_step=step))


class RequireAdminCode:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # This endpoint sets a browser preference only. CSRF and permission
        # validation still run. No account or session data is needed.
        if request.path_info == "/privacy/choice/":
            return self.get_response(request)
        if request.user.is_superuser and request.session.get("otp_user") != request.user.pk:
            logout(request)
        return self.get_response(request)

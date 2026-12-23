"""Student passkey enrollment and attendance authentication."""
import base64
import hashlib
import json
import secrets
import time
from datetime import timedelta
from urllib.parse import urlsplit

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from webauthn import (generate_authentication_options, generate_registration_options,
                      options_to_json, verify_authentication_response, verify_registration_response)
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
                                    ResidentKeyRequirement, UserVerificationRequirement)

from .models import Lecture, PasskeyInvitation, Student, StudentPasskey
from .office import admin_only, log


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def decode(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


def origin_for(request):
    origin = ("https" if request.is_secure() else "http") + "://" + request.get_host()
    host = urlsplit(origin).hostname
    if not host or (not request.is_secure() and host not in ("localhost", "127.0.0.1")):
        raise ValueError("Passkeys require HTTPS. Open the portal using its trusted HTTPS address.")
    return host, origin


def failure(message, status=400):
    return JsonResponse({"error": message}, status=status)


@login_required
@require_POST
@never_cache
def invite(request, pk):
    admin_only(request)
    student = get_object_or_404(Student, pk=pk, archived=False)
    code = secrets.token_urlsafe(24)
    PasskeyInvitation.objects.update_or_create(student=student, defaults={
        "code_hash": digest(code), "expires": timezone.now() + timedelta(minutes=15)})
    log(request, "Issued passkey enrollment", student.uid)
    return render(request, "passkey_invite.html", {"student": student, "code": code})


@never_cache
def enroll(request):
    return render(request, "passkey.html", {"mode": "enroll"})


def invitation(code):
    if not isinstance(code, str) or len(code) > 100:
        return None
    return PasskeyInvitation.objects.select_related("student").filter(
        code_hash=digest(code), expires__gt=timezone.now(), student__archived=False).first()


def payload(request):
    if len(request.body) > 16384:
        raise ValueError("Request too large.")
    value = json.loads(request.body)
    if not isinstance(value, dict):
        raise ValueError("Invalid request.")
    return value


def save_challenge(request, kind, student, challenge, origin, binding):
    request.session["passkey_challenge"] = [kind, student.pk, encode(challenge), origin, binding, time.time() + 120]


def take_challenge(request, kind, origin, binding):
    saved = request.session.pop("passkey_challenge", None)
    if not saved or saved[0] != kind or saved[3] != origin or saved[4] != binding or saved[5] < time.time():
        raise ValueError("Passkey request expired. Start again.")
    return saved[1], decode(saved[2])


@require_POST
@never_cache
def register_options(request):
    try:
        data = payload(request)
        if data.get("terms") is not True or data.get("termsVersion") != settings.TERMS_VERSION:
            return failure("Accept the current Terms and Conditions to register.")
        invite = invitation(data.get("code"))
        if not invite:
            return failure("Enrollment code is invalid or expired. Ask your administrator for a new code.")
        rp, origin = origin_for(request)
        student = invite.student
        options = generate_registration_options(
            rp_id=rp, rp_name="Campus Attendance", user_id=student.pk.to_bytes(8, "big"),
            user_name=student.uid, user_display_name=student.name,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED))
        save_challenge(request, "register", student, options.challenge, origin, invite.code_hash)
        return JsonResponse(json.loads(options_to_json(options)))
    except (ValueError, TypeError, KeyError):
        return failure("Check the enrollment code and use a trusted HTTPS address.")


@require_POST
@never_cache
def register_finish(request):
    try:
        data = payload(request)
        if data.get("terms") is not True or data.get("termsVersion") != settings.TERMS_VERSION:
            return failure("Accept the current Terms and Conditions to register.")
        rp, origin = origin_for(request)
        code = data.get("code")
        invite = invitation(code)
        if not invite:
            return failure("Enrollment code expired. Ask your administrator for a new code.")
        student_id, challenge = take_challenge(request, "register", origin, invite.code_hash)
        if student_id != invite.student_id:
            return failure("Enrollment changed. Start again.")
        result = verify_registration_response(credential=data["credential"], expected_challenge=challenge,
            expected_rp_id=rp, expected_origin=origin, require_user_verification=True)
        with transaction.atomic():
            locked = PasskeyInvitation.objects.select_for_update().filter(
                pk=invite.pk, code_hash=invite.code_hash, expires__gt=timezone.now(),
                student__archived=False).first()
            if not locked:
                return failure("Enrollment code was used or expired.")
            StudentPasskey.objects.update_or_create(student_id=student_id, defaults={
                "credential_id": result.credential_id, "public_key": result.credential_public_key,
                "sign_count": result.sign_count, "terms_version": settings.TERMS_VERSION,
                "terms_accepted_at": timezone.now()})
            locked.delete()
        return JsonResponse({"ok": True})
    except Exception:
        return failure("Passkey registration failed. Start again with your enrollment code.")


def attendance_binding(request):
    grant = request.session.get("grant")
    if not grant or time.time() >= grant[1]:
        raise ValueError("Scan the current classroom QR again.")
    lecture = Lecture.objects.filter(pk=grant[0], closed=None, paused=False,
                                    generation=request.session.get("generation")).first()
    if not lecture:
        raise ValueError("Attendance is no longer open.")
    return lecture, grant[2]


@never_cache
def checkin(request):
    try:
        attendance_binding(request)
    except ValueError as error:
        return render(request, "notice.html", {"title": str(error)})
    return render(request, "passkey.html", {"mode": "checkin"})


@require_POST
@never_cache
def checkin_options(request):
    from .views import limited
    if limited(request, "passkey-options", 30):
        return failure("Too many attempts. Try again in a minute.", 429)
    try:
        data = payload(request)
        lecture, binding = attendance_binding(request)
        rp, origin = origin_for(request)
        uid = data.get("uid", "")
        if not isinstance(uid, str) or len(uid) > 50:
            return failure("Enter your student ID.")
        key = StudentPasskey.objects.select_related("student").filter(student__uid=uid,
            student__archived=False, student__section_id=lecture.section_id).first()
        if not key:
            return failure("Student passkey unavailable. Contact your administrator.")
        options = generate_authentication_options(rp_id=rp,
            allow_credentials=[PublicKeyCredentialDescriptor(id=bytes(key.credential_id))],
            user_verification=UserVerificationRequirement.REQUIRED)
        save_challenge(request, "checkin", key.student, options.challenge, origin, binding)
        return JsonResponse(json.loads(options_to_json(options)))
    except (ValueError, TypeError, KeyError):
        return failure("Check the QR and use a trusted HTTPS address.")


@require_POST
@never_cache
def checkin_finish(request):
    from .views import limited
    if limited(request, "passkey-finish", 30):
        return failure("Too many attempts. Try again in a minute.", 429)
    try:
        data = payload(request)
        lecture, binding = attendance_binding(request)
        rp, origin = origin_for(request)
        student_id, challenge = take_challenge(request, "checkin", origin, binding)
        with transaction.atomic():
            key = StudentPasskey.objects.select_for_update().get(student_id=student_id,
                student__archived=False, student__section_id=lecture.section_id)
            result = verify_authentication_response(credential=data["credential"], expected_challenge=challenge,
                expected_rp_id=rp, expected_origin=origin, credential_public_key=bytes(key.public_key),
                credential_current_sign_count=key.sign_count, require_user_verification=True)
            if result.credential_id != bytes(key.credential_id):
                return failure("Passkey does not match this student.")
            key.sign_count = result.new_sign_count
            key.save(update_fields=["sign_count"])
        request.session["verified_student"] = [student_id, binding]
        return JsonResponse({"ok": True, "next": "/attendance/submit/"})
    except Exception:
        return failure("Passkey verification failed. Start again.")

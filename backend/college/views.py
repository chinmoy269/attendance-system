import secrets
import base64
import io
import time
import math
from hashlib import sha256
from django.core.exceptions import ValidationError, PermissionDenied

from .authentication import consume
import qrcode
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.models import Exists
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods
from django.views.decorators.debug import sensitive_post_parameters
from django.utils.crypto import salted_hmac

from . import consent, engine
from .filters import ClassFilters, HistoryFilters, paginate
from .models import PERIODS
from .forms import ClassroomField, LectureForm, Registration, RoutineForm, StudentForm, Submission
from .models import Policy, Event, Holiday, Substitute, Lecture, Mark, Routine, Section, Student, User


def limited(request, action, limit, *, per_address=True):
    key = f"{action}:{request.META.get('REMOTE_ADDR')}" if per_address else action
    if settings.SHARED_THROTTLES:
        from .throttling import increment
        return increment(key) > limit
    if cache.add(key, 1, 60):
        return False
    try:
        return cache.incr(key) > limit
    except ValueError:  # Expired between add and increment.
        cache.add(key, 1, 60)
        return False


@sensitive_post_parameters("password", "code")
@require_http_methods(["GET", "POST"])
def signin(request):
    if request.user.is_authenticated and request.user.is_superuser and request.session.get("needs_terms"):
        return admin_confirmation(request)
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        account = salted_hmac("staff.signin", username.casefold(), algorithm="sha256").hexdigest()
        if limited(request, "login", 30) or limited(request, f"login-account:{account}", 10, per_address=False):
            response = notice(request, "Too many attempts. Retry in a minute.")
            response.status_code = 429
            response["Retry-After"] = "60"
            return response
        user = authenticate(request, username=username, password=request.POST.get("password"))
        if user and (user.is_staff or user.is_superuser):
            code = request.POST.get("code", "")
            if not consume(user, code):
                user = None
        if user:
            login(request, user)
            request.session.set_expiry(timezone.now() + timezone.timedelta(hours=8))
            destination = consent.login_destination(request, request.GET.get("next"))
            request.session.pop("terms_next", None)
            if user.is_superuser:
                request.session["otp_user"] = user.pk
                if (request.POST.getlist("allow_terms") == ["yes"]
                        and request.POST.getlist("terms_version") == [settings.TERMS_VERSION]):
                    consent.accept_current_terms(user)
                    request.submitted_choices["terms"] = True
            if not user.current_terms:
                request.session["needs_terms"] = True
                request.session["terms_next"] = destination
                if user.is_superuser:
                    return admin_confirmation(request)
                return redirect("terms")
            request.session.pop("needs_terms", None)
            return redirect(destination)
        messages.error(request, "Check your credentials and account approval.")
    admins = User.objects.filter(is_superuser=True)
    return render(request, "login.html", {
        "first_run": settings.DEBUG and not admins.exists(),
        "admin_terms_pending": admins.filter(is_active=True).exclude(
            terms_accepted=True, terms_version=settings.TERMS_VERSION, terms_accepted_at__isnull=False).exists(),
    })


def admin_confirmation(request):
    # Keep the verified session so the one-time code is never requested twice.
    return render(request, "login.html", {
        "confirm_admin": True, "permission_boxes": [("terms", consent.CHOICES["terms"][1])],
    })


@require_POST
def signout(request):
    logout(request)
    return redirect("login")


@sensitive_post_parameters("password1", "password2")
@require_http_methods(["GET", "POST"])
def register(request):
    if request.method == "POST" and limited(request, "register", 15):
        return notice(request, "Too many registrations. Try again in a minute.")
    form = Registration(request.POST or None)
    if form.is_valid():
        user = form.save(commit=False)
        user.is_active = False
        user.accept_terms()
        user.save()
        messages.success(request, "Registration received. An administrator must approve your account.")
        return redirect("login")
    return page(request, form, "Faculty registration", "Request access")


def page(request, form, title, button="Save", **extra):
    if "locate" in extra:
        extra["accuracy_limit"] = engine.accuracy_limit(extra["locate"])
    return render(request, "form.html", dict(form=form, title=title, button=button, **extra))


def notice(request, title, success=False):
    return render(request, "notice.html", dict(title=title, success=success), status=200 if success else 400)


def managed(user):
    sections = Section.objects.select_related("course")
    return sections if user.is_superuser else sections.filter(course__department__hod=user)


def history(user):
    lectures = Lecture.objects.select_related("section__course", "subject", "faculty")
    return lectures if user.is_superuser else lectures.filter(faculty=user) | lectures.filter(section__in=managed(user))


def scheduled(user):
    day = timezone.localdate()
    if Holiday.objects.filter(day=day).exists():
        return Routine.objects.none()
    swaps = Substitute.objects.filter(day=day)
    slots = Routine.objects.filter(weekday=day.weekday())
    return (slots.filter(faculty=user).exclude(pk__in=swaps.values("slot")) |
            slots.filter(pk__in=swaps.filter(faculty=user).values("slot")))


@login_required
def dashboard(request):
    from .office import overview
    return render(request, "dashboard.html", {
        **overview(request.user),
        "active": history(request.user).filter(closed=None),
        "past": history(request.user).exclude(closed=None)[:30],
        "today": scheduled(request.user),
        "manager": managed(request.user).exists(),
    })


@login_required
def student(request, pk=None):
    sections = managed(request.user)
    if not sections.exists():
        raise PermissionDenied
    obj = get_object_or_404(Student, section__in=sections, pk=pk) if pk else None
    form = StudentForm(request.POST or None, instance=obj, sections=sections)
    if obj:
        if request.POST.get("archive"):
            Event.objects.create(actor=request.user, action="Student archived", detail=obj.uid)
            obj.archived = True
            obj.save(update_fields=["archived"])
            messages.success(request, "Student archived. Attendance history has been preserved.")
            return redirect("roster")
    if form.is_valid():
        saved = form.save()
        Event.objects.create(actor=request.user, action="Student saved", detail=str(saved))
        messages.success(request, "Student saved.")
        return redirect("dashboard")
    return page(request, form, "Edit student" if obj else "Add student", archive=bool(obj))


@login_required
def roster(request):
    from django.db.models import Q
    filters = ClassFilters(request.GET)
    term = request.GET.get("q", "").strip()
    archived = request.user.is_superuser and request.GET.get("archived") == "1"
    students = Student.objects.filter(section__in=filters.sections(), archived=archived)
    if term:
        students = students.filter(Q(uid__icontains=term) | Q(name__icontains=term))
    students = students.select_related("section__course__department").order_by(
        "section__course__department__name", "section__course__name", "section__batch",
        "section__semester", "section__letter", "uid")
    return render(request, "roster.html", dict(filters=filters, term=term, archived=archived,
        can_enroll=request.user.is_superuser and request.session.get("otp_user") == request.user.pk,
        editable=set(managed(request.user).values_list("pk", flat=True)), **paginate(request, students)))


@login_required
def attendance_history(request):
    filters = HistoryFilters(request.GET)
    items = filters.lectures(history(request.user)).exclude(closed=None)
    return render(request, "history.html", dict(filters=filters, **paginate(request, items)))


@login_required
def routine(request, pk=None):
    from django.db.models import Exists, OuterRef
    editable = managed(request.user)
    obj = get_object_or_404(Routine, section__in=editable, pk=pk) if pk else None
    filters = ClassFilters(request.GET, auto_id="filter_%s")
    groups = filters.sections().annotate(
        scheduled=Exists(Routine.objects.filter(section_id=OuterRef("pk")))
    ).order_by("-scheduled", "course__name", "batch", "semester", "letter")
    if obj:
        groups = Section.objects.select_related("course__department").filter(pk=obj.section_id)
    paging = paginate(request, groups, 1)
    group = next(iter(paging["results"]), None)
    can_edit = group and editable.filter(pk=group.pk).exists()
    initial = dict(section=group) if can_edit else {}
    if can_edit and not obj:
        for key, choices in (("period", PERIODS), ("weekday", Routine._meta.get_field("weekday").choices)):
            if request.GET.get(key) in {str(i) for i, label in choices}:
                initial[key] = request.GET[key]
    form = None
    if can_edit or (request.method == "POST" and editable.exists()):
        form = RoutineForm(request.POST or None, sections=editable, instance=obj, initial=initial)
        if form.is_valid():
            saved = form.save()
            messages.success(request, "Class assignment saved.")
            if request.GET or obj:
                return redirect(reverse("routine") + f"?section={saved.section_id}")
            return redirect("routine")
    slots = Routine.objects.filter(section=group).select_related("subject", "faculty")
    cells = {(slot.weekday, slot.period): slot for slot in slots}
    days = [(i, label, [(n, cells.get((i, n))) for n, _ in PERIODS])
            for i, label in Routine._meta.get_field("weekday").choices]
    return render(request, "routine.html", dict(filters=filters, form=form, group=group,
        periods=PERIODS, days=days, editing=obj, can_edit=can_edit, **paging))


@login_required
def start(request):
    initial = {}
    if request.GET.get("slot"):
        slot_id = request.GET["slot"]
        if not slot_id.isascii() or not slot_id.isdecimal() or len(slot_id) > 19 or int(slot_id) >= 2**63:
            return notice(request, "Invalid timetable slot.")
        slot = get_object_or_404(scheduled(request.user), pk=slot_id)
        initial = dict(section=slot.section, subject=slot.subject, period=slot.period)
    form = LectureForm(request.POST or None, actor=request.user, initial=initial)
    policy = Policy.current()
    if form.is_valid():
        lecture = form.save(commit=False)
        lecture.faculty = form.cleaned_data.get("instructor") or request.user
        # A class can only have one register per day and period. Reopen its
        # display when an authorized user requests the same active class.
        existing = Lecture.objects.filter(day=lecture.day, period=lecture.period)
        same = existing.filter(section=lecture.section).first()
        if same and same.subject_id == lecture.subject_id and not same.closed and controls(request.user, same):
            messages.info(request, "This class is paused. Select Resume to display its QR." if same.paused else
                          "This class is already open. Showing its current QR.")
            return redirect("live", same.pk)
        if same:
            form.add_error(None, "This section already has a register for this period today. "
                           + ("It is closed." if same.closed else "It is paused." if same.paused else
                              "Ask its instructor or an admin to open the existing session."))
            return page(request, form, "Create attendance", "Generate QR")
        conflict = existing.filter(faculty=lecture.faculty).first()
        if conflict:
            form.add_error(None, "The selected instructor already has a different class in this period today. "
                           "Choose the correct instructor or another period.")
            return page(request, form, "Create attendance", "Generate QR")
        try:
            lecture.radius = policy.radius
            lecture.qr_seconds = policy.qr_seconds
            lecture.form_seconds = policy.form_seconds
            with transaction.atomic():
                students = list(Student.objects.filter(section=lecture.section, archived=False))
                if not students:
                    raise ValueError("Add students to this section first.")
                lecture.save()
                Event.objects.create(actor=request.user, action="Opened attendance", detail=str(lecture))
                Mark.objects.bulk_create([Mark(lecture=lecture, student=s) for s in students])
            return redirect("live", lecture.pk)
        except ValueError as error:
            form.add_error(None, str(error))
        except IntegrityError:
            form.add_error(None, "This section or instructor already has a session for this period today.")
    return page(request, form, "Create attendance", "Generate QR")


def controls(user, lecture):
    return user.is_superuser or lecture.faculty_id == user.pk


@login_required
@never_cache
def live(request, pk):
    lecture = get_object_or_404(history(request.user), pk=pk)
    marks = lecture.mark_set.select_related("student").order_by("student__uid")
    return render(request, "live.html", dict(lecture=lecture, marks=marks,
                  control=controls(request.user, lecture), count=marks.filter(present=True).count()))


@login_required
@require_POST
@transaction.atomic
def relocate(request, pk):
    lecture = get_object_or_404(Lecture.objects.select_for_update(), pk=pk, closed=None)
    if not controls(request.user, lecture):
        raise PermissionDenied
    if lecture.latitude is None or lecture.mark_set.filter(present=True).exists():
        messages.error(request, "Cannot move a restored class or a class with recorded attendance.")
    else:
        try:
            point = ClassroomField(max_length=64).clean(request.POST.get("classroom"))
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            if point != (lecture.latitude, lecture.longitude):
                lecture.latitude, lecture.longitude = point
                lecture.generation += 1
                lecture.save(update_fields=["latitude", "longitude", "generation"])
                Event.objects.create(actor=request.user, action="Corrected classroom location", detail=str(lecture))
                messages.success(request, "Classroom updated. Students must scan the new QR.")
    return redirect("live", pk)


def qr_image(link):
    output = io.BytesIO()
    qrcode.make(link).save(output, format="PNG", optimize=True)
    return base64.b64encode(output.getvalue()).decode()


@login_required
@never_cache
def status(request, pk):
    # Keep the same access checks as the full register without loading its related objects.
    lectures = history(request.user).select_related(None).only(
        "closed", "paused", "faculty_id", "started", "qr_seconds", "generation")
    lecture = get_object_or_404(lectures, pk=pk)
    if lecture.closed:
        return JsonResponse({"closed": True})
    data = {"paused": lecture.paused, "present": list(lecture.mark_set.filter(present=True).values_list("pk", flat=True))}
    if controls(request.user, lecture) and not lecture.paused:
        index, elapsed = engine.rotation(lecture)
        data.update(seconds=lecture.qr_seconds-elapsed, index=f"{int(index)}-{lecture.generation}")
        if request.GET.get("index") != data["index"]:
            path = reverse("scan", args=[engine.token(lecture, index)])
            link = settings.QR_BASE_URL + path if settings.QR_BASE_URL else request.build_absolute_uri(path)
            data["local"] = not link.startswith("https://")
            # Only the image is reusable. The signed URL includes the host, rotation and generation.
            key = "qr-image:" + sha256(link.encode()).hexdigest()
            data["qr"] = cache.get_or_set(key, lambda: qr_image(link), math.ceil(data["seconds"]))
    return JsonResponse(data)


@login_required
@require_POST
@transaction.atomic
def close(request, pk):
    lecture = get_object_or_404(Lecture.objects.select_for_update(), pk=pk)
    if not controls(request.user, lecture):
        return notice(request, "Only the instructor or admin can close this session.")
    if not lecture.closed:
        Event.objects.create(actor=request.user, action="Closed attendance", detail=str(lecture))
        lecture.closed = timezone.now()
        lecture.latitude = lecture.longitude = None
        lecture.save()
        messages.success(request, "Attendance closed. The final register is ready.")
    return redirect("live", pk)


def class_marker(lecture, browser):
    # Save an unlinkable marker for this class instead of the shared browser token.
    return salted_hmac(f"attendance.browser.{lecture.pk}", browser, algorithm="sha256").hexdigest()


@never_cache
@require_http_methods(["GET"])
def scan(request, value):
    pk, index, generation = engine.decode(value)
    lecture = Lecture.objects.only("paused", "generation", "started", "qr_seconds", "form_seconds").filter(
        pk=pk, closed=None).first()
    if not lecture or lecture.paused or generation != lecture.generation or index != engine.rotation(lecture)[0]:
        return notice(request, "QR expired or invalid. Scan the current code.")
    browser = request.session.setdefault("browser", secrets.token_hex(24))
    if lecture.mark_set.filter(browser__in=[browser, class_marker(lecture, browser)]).exists():
        return notice(request, "This browser already submitted attendance.")
    request.session["grant"] = [pk, time.time()+lecture.form_seconds, secrets.token_urlsafe()]
    request.session["generation"] = generation
    request.session.pop("verified_student", None)
    return redirect("passkey_checkin")


def lock_open_lecture(lecture):
    """Keep pause, close and location changes out of the final write transaction."""
    if connection.vendor == "postgresql":
        # FOR SHARE permits other check-ins but conflicts with staff's FOR UPDATE.
        # Django's select_for_update(no_key=True) would serialize check-ins.
        table = connection.ops.quote_name(Lecture._meta.db_table)
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT 1 FROM {table} WHERE id = %s AND generation = %s "
                "AND closed IS NULL AND NOT paused FOR SHARE",
                [lecture.pk, lecture.generation],
            )
            return cursor.fetchone() is not None
    # SQLite uses BEGIN IMMEDIATE for the surrounding atomic block.
    return Lecture.objects.select_for_update().filter(
        pk=lecture.pk, generation=lecture.generation, closed=None, paused=False).exists()


def record_mark(lecture, uid, browser, deadline, *, student_id=None):
    marker = class_marker(lecture, browser)
    marks = Mark.objects.filter(lecture_id=lecture.pk)
    students = Student.objects.filter(uid=uid, archived=False, section_id=lecture.section_id).values("pk")
    if student_id is not None:
        students = Student.objects.filter(pk=student_id, archived=False, section_id=lecture.section_id).values("pk")
    duplicate = "Attendance already submitted for this ID or browser."
    try:
        with transaction.atomic():
            if not lock_open_lecture(lecture) or time.time() >= deadline:
                return False
            # Keep present=False on the UPDATE itself so it is rechecked after
            # waiting for another submission for the same student. Older marks
            # can still contain the unscoped browser identifier.
            target = marks.filter(student_id__in=students)
            claimed = target.filter(~Exists(marks.filter(browser__in=[browser, marker])), present=False).update(
                present=True, marked_at=timezone.now(), browser=marker)
            if not claimed:
                if not target.exists():
                    raise ValueError("Wrong unique ID for this class.")
                raise ValueError(duplicate)
    except IntegrityError as error:
        # Two different students can race using the same browser. The unique
        # (lecture, browser) constraint decides which succeeds.
        if marks.filter(browser=marker).exists():
            raise ValueError(duplicate) from error
        raise
    return True


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def submit(request):
    grant = request.session.get("grant")
    if not grant:
        return notice(request, "Scan the classroom QR to begin.")
    pk, deadline, nonce = grant
    verified = request.session.get("verified_student")
    if not verified or verified[1] != nonce:
        return redirect("passkey_checkin")
    student = Student.objects.filter(pk=verified[0], archived=False).first()
    if not student:
        return notice(request, "Student account unavailable. Contact your administrator.")
    lectures = Lecture.objects.filter(pk=pk, closed=None)
    if request.method == "GET":
        lectures = lectures.select_related("section__course", "subject")
    lecture = lectures.first()
    if (not lecture or lecture.paused or request.session.get("generation") != lecture.generation
            or time.time() >= deadline):
        request.session.pop("grant", None)
        return notice(request, "Session closed or form expired. Scan again if attendance is open.")
    submitted = request.POST.copy() if request.method == "POST" else None
    if submitted is not None:
        submitted["uid"], submitted["name"] = student.uid, student.name
    form = Submission(submitted, initial={"uid": student.uid, "name": student.name})
    if form.is_valid():
        if request.POST.get("nonce") != nonce:
            return notice(request, "Form replaced. Use the latest scan.")
        browser = request.session["browser"]
        if limited(request, f"mark:{pk}:{browser}", 10):
            return notice(request, "Too many attempts. Wait a minute and scan again.")
        try:
            if not record_mark(lecture, form.cleaned_data["uid"], browser, deadline, student_id=student.pk):
                request.session.pop("grant", None)
                return notice(request, "Session closed or form expired. Scan again if attendance is open.")
            del request.session["grant"]
            request.session.pop("verified_student", None)
            return notice(request, "Attendance submitted", True)
        except ValueError as error:
            form.add_error(None, str(error))
    return page(request, form, "Mark attendance", "Submit attendance",
                seconds=max(0, int(deadline-time.time()+0.999)), nonce=nonce, lecture=lecture,
                verified_student=student)

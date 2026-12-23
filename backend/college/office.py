import secrets
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.admin.models import LogEntry
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import (Correction, Department, Event, Holiday, Lecture, Mark, Policy,
                     Promotion, Section, Student, User)
from .views import controls, history, managed, notice, page


def admin_only(request):
    if not (request.user.is_superuser and request.session.get("otp_user") == request.user.pk):
        raise PermissionDenied


def log(request, action, detail):
    Event.objects.create(actor=request.user, action=action, detail=str(detail))


def overview(user):
    day = timezone.localdate()
    today = Mark.objects.filter(lecture__in=history(user), lecture__day=day,
                                lecture__closed__isnull=False)
    totals = today.aggregate(total=Count("pk"), present=Count("pk", filter=Q(present=True)))
    result = dict(policy=Policy.current(), totals=totals, report_day=day.isoformat(),
                  holiday=Holiday.objects.filter(day=day).first())
    records = Mark.objects.filter(lecture__in=history(user), lecture__closed__isnull=False,
                                  lecture__day__range=(day-timedelta(days=6), day))
    counts = records.values("lecture__day").annotate(total=Count("pk"),
        yes=Count("pk", filter=Q(present=True)))
    daily = {r["lecture__day"]: round(100*r["yes"]/r["total"]) for r in counts}
    dates = [day-timedelta(days=i) for i in reversed(range(7))]
    result["week"] = [(d, daily.get(d)) for d in dates]
    if user.is_superuser:
        faculty = User.objects.filter(is_staff=False, is_superuser=False)
        result.update(students=Student.objects.filter(archived=False).count(),
                      faculty=faculty.filter(is_active=True).count(),
                      departments=Department.objects.count(),
                      pending=faculty.filter(is_active=False),
                      requests=Correction.objects.filter(resolved=None).count(),
                      events=Event.objects.select_related("actor")[:5])
    return result


@login_required
@require_POST
@transaction.atomic
def approve(request, pk):
    admin_only(request)
    user = get_object_or_404(User, pk=pk, is_staff=False, is_superuser=False, is_active=False)
    user.is_active = True
    user.save(update_fields=["is_active"])
    log(request, "Faculty approved", user)
    messages.success(request, f"Access approved for {user.full_name or user.username}.")
    return redirect("dashboard")


class SettingsForm(forms.ModelForm):
    contact_phone = forms.RegexField(
        label="Public phone number", regex=r"^\+?[0-9 ()-]+$", required=False, max_length=32,
        help_text="Optional. This number will appear in the footer.",
        error_messages={"invalid": "Use digits with an optional country code, spaces, parentheses or hyphens."})

    def clean_contact_phone(self):
        value = self.cleaned_data["contact_phone"]
        if value and not 3 <= sum(c.isdigit() for c in value) <= 15:
            raise forms.ValidationError("Enter a phone number with 3 to 15 digits.")
        return value

    class Meta:
        model = Policy
        help_texts = {"contact_email": "Optional. This email address will appear in the footer."}
        fields = ["institution", "contact_email", "contact_phone", "radius", "qr_seconds", "form_seconds", "shortage"]
        labels = {"radius": "Radius in metres", "shortage": "Low attendance threshold (%)"}

    def clean(self):
        data = super().clean()
        for key, maximum in [("radius", 5000), ("qr_seconds", 600), ("form_seconds", 600),
                             ("shortage", 100)]:
            if key in data and not 1 <= data[key] <= maximum:
                self.add_error(key, f"Choose a value between 1 and {maximum}.")
        return data


@login_required
def settings(request):
    admin_only(request)
    form = SettingsForm(request.POST or None, instance=Policy.current())
    if form.is_valid():
        form.save()
        log(request, "Settings updated", form.cleaned_data)
        messages.success(request, "Settings saved. New timing and location rules apply to future sessions.")
        return redirect("dashboard")
    return page(request, form, "Institution settings")


@login_required
def audit(request):
    admin_only(request)
    return render(request, "audit.html", dict(events=Event.objects.select_related("actor")[:250],
        logs=LogEntry.objects.select_related("user")[:250],
        promotions=Promotion.objects.select_related("student", "previous__course", "destination__course")[:250]))


class PromotionForm(forms.Form):
    def __init__(self, *args, **kwargs):
        from .filters import selectors
        super().__init__(*args, **kwargs)
        selectors(self, Section.objects.all(), "source")

    source = forms.ModelChoiceField(Section.objects.select_related("course"), label="Current section")
    letter = forms.CharField(label="Next semester section letter", max_length=8)


@login_required
@transaction.atomic
def promote(request):
    admin_only(request)
    form = PromotionForm(request.POST or None)
    if form.is_valid():
        source = form.cleaned_data["source"]
        group = Student.objects.select_for_update().filter(section=source, archived=False)
        ids = list(group.values_list("pk", flat=True))
        if not ids:
            form.add_error(None, "No active students to promote.")
        elif Lecture.objects.filter(section=source, closed=None).exists():
            form.add_error(None, "Close all sessions for this section first.")
        else:
            letter = form.cleaned_data["letter"].upper()
            snapshot = [source.pk, letter, sorted(ids)]
            if request.POST.get("confirm") and request.session.pop("promotion", None) == snapshot:
                target, _ = Section.objects.get_or_create(course=source.course, batch=source.batch,
                    semester=source.semester+1, letter=letter)
                if Lecture.objects.filter(section=target, closed=None).exists():
                    return notice(request, "Close attendance in the destination section first.")
                Promotion.objects.bulk_create([Promotion(student_id=i, previous=source,
                    destination=target, actor=request.user) for i in ids])
                group.update(section=target)
                log(request, "Semester promotion", f"{source} → {target} ({len(ids)} students)")
                messages.success(request, f"Moved {len(ids)} students to {target}.")
                return redirect("dashboard")
            request.session["promotion"] = snapshot
            return page(request, form, "Confirm promotion", "Promote students", confirm=True,
                        summary=f"{len(ids)} students from {source} to semester {source.semester+1}, section {letter}.")
    return page(request, form, "Semester promotion", "Preview promotion")


@login_required
@require_POST
@transaction.atomic
def pause(request, pk):
    item = get_object_or_404(Lecture.objects.select_for_update(), pk=pk, closed=None)
    if not controls(request.user, item):
        raise PermissionDenied
    if item.latitude is None:
        return notice(request, "This restored session must be closed.")
    state = request.POST.get("state")
    if state not in ("pause", "resume"):
        return notice(request, "Choose Pause or Resume.")
    if item.paused == (state == "pause"):
        return redirect("live", pk)
    item.paused = state == "pause"
    item.generation += 1
    item.save(update_fields=["paused", "generation"])
    log(request, "Paused" if item.paused else "Resumed", item)
    messages.success(request, "Attendance paused." if item.paused else "Attendance resumed. Students can scan again.")
    return redirect("live", pk)


@login_required
@require_POST
def spot(request, pk):
    lecture = get_object_or_404(history(request.user), pk=pk, closed=None)
    if not controls(request.user, lecture):
        raise PermissionDenied
    names = [str(m.student) for m in lecture.mark_set.filter(present=True).select_related("student")]
    sample = secrets.SystemRandom().sample(names, min(3, len(names)))
    messages.info(request, "Verify in person — " + ", ".join(sample) if sample else "No submissions yet.")
    return redirect("live", pk)


class Reason(forms.Form):
    reason = forms.CharField(max_length=500, widget=forms.Textarea(attrs={"rows": 3}))


@login_required
@transaction.atomic
def correct(request, pk):
    mark = get_object_or_404(Mark.objects.select_for_update(), pk=pk,
                             lecture__in=history(request.user), lecture__closed__isnull=False)
    form = Reason(request.POST or None)
    if form.is_valid():
        if Correction.objects.filter(mark=mark, resolved=None).exists():
            form.add_error(None, "A request for this record is already pending.")
        else:
            Correction.objects.create(requester=request.user, mark=mark,
                requested_present=not mark.present, reason=form.cleaned_data["reason"])
            log(request, "Correction requested", mark)
            messages.success(request, "Correction request sent for review.")
            return redirect("corrections")
    return page(request, form, "Request correction", "Send for review",
                summary=f"{mark} → {'Absent' if mark.present else 'Present'}")


@login_required
def corrections(request):
    items = Correction.objects.select_related("mark__student", "mark__lecture__subject",
            "mark__lecture__section__course", "requester", "reviewer").order_by("-created")
    if not request.user.is_superuser:
        items = items.filter(requester=request.user, mark__lecture__in=history(request.user))
    pending_only = request.GET.get("status") == "pending"
    if pending_only:
        items = items.filter(resolved=None)
    return render(request, "corrections.html", {"items": items, "pending_only": pending_only})


@login_required
@require_POST
@transaction.atomic
def review(request, pk):
    admin_only(request)
    item = get_object_or_404(Correction.objects.select_for_update(), pk=pk, resolved=None)
    if request.POST.get("decision") not in ("accept", "reject"):
        return notice(request, "Choose Approve or Decline.")
    item.accepted = request.POST.get("decision") == "accept"
    if item.accepted:
        Mark.objects.filter(pk=item.mark_id).update(present=item.requested_present)
    item.reviewer = request.user
    item.resolved = timezone.now()
    item.save()
    log(request, "Correction approved" if item.accepted else "Correction declined", item.mark)
    messages.success(request, "Correction approved." if item.accepted else "Correction declined.")
    if request.GET.get("status") == "pending":
        return redirect(reverse("corrections") + "?status=pending")
    return redirect("corrections")

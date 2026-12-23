"""Administration in the same portal as attendance and academic records."""
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.db import transaction
from django.db.models import Count, ProtectedError, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST, require_safe

from .filters import paginate
from .models import (Course, Department, Holiday, Mark, Routine, Section, Student,
                     Subject, Substitute, User)
from .office import admin_only, log


def administrator(view):
    @login_required
    @wraps(view)
    def checked(request, *args, **kwargs):
        admin_only(request)
        return view(request, *args, **kwargs)
    return checked


def faculty_accounts():
    return User.objects.filter(is_staff=False, is_superuser=False)


def department_filter(request):
    key = request.GET.get("department", "")
    if key.isascii() and key.isdecimal() and len(key) < 19:
        return get_object_or_404(Department.objects.select_related("hod"), pk=key)
    if key:
        raise Http404
    return None


def query(request):
    return request.GET.get("q", "").strip()[:150]


def directory_url(request):
    url = reverse("faculty")
    params = request.GET.urlencode()
    return url + "?" + params if params else url


@administrator
@require_safe
def faculty(request):
    term = query(request)
    state = request.GET.get("status", "")
    department = department_filter(request)
    people = faculty_accounts().select_related("faculty_department__hod").order_by("full_name", "username")
    if department:
        people = people.filter(faculty_department=department)
    if state == "inactive":
        people = people.filter(is_active=False)
    elif state == "active":
        people = people.filter(is_active=True)
    elif state == "heads":
        people = people.filter(department__isnull=False).distinct()
    elif state == "unassigned":
        people = people.filter(faculty_department=None)
    if term:
        people = people.filter(Q(username__icontains=term) | Q(full_name__icontains=term))
    departments = Department.objects.select_related("hod").order_by("name")
    heads = {}
    for dept in departments:
        if dept.hod_id:
            heads.setdefault(dept.hod_id, []).append(dept)
    paging = paginate(request, people, 20)
    for person in paging["results"]:
        person.leads = heads.get(person.pk, [])
    return render(request, "faculty.html", dict(
        title="Faculty", catalog_keys=CATALOG, departments=departments, department=department,
        state=state, term=term, filters=request.GET.urlencode(), **paging))


@administrator
@require_POST
@transaction.atomic
def head(request, pk):
    """Compare the displayed appointment under a lock before replacing it."""
    department = get_object_or_404(Department.objects.select_for_update(), pk=pk)
    if request.POST.get("previous") != str(department.hod_id or ""):
        messages.error(request, "The HOD changed while this page was open. Check the current appointment.")
        return redirect(directory_url(request))
    previous = department.hod
    action = request.POST.get("action")
    if action == "appoint":
        identifier = request.POST.get("faculty", "")
        if not identifier.isascii() or not identifier.isdecimal() or len(identifier) > 18:
            messages.error(request, "Select an active faculty member from this department.")
            return redirect(directory_url(request))
        member = get_object_or_404(faculty_accounts().select_for_update(), pk=identifier,
                                   is_active=True, faculty_department=department)
        if member == previous:
            return redirect(directory_url(request))
    elif action == "remove" and previous:
        member = None
    else:
        messages.error(request, "Select a faculty member or remove the current HOD.")
        return redirect(directory_url(request))
    department.hod = member
    department.save(update_fields=["hod"])
    log(request, "HOD changed", f"{department.name} · {previous or 'Vacant'} → {member or 'Vacant'}")
    if member:
        messages.success(request, f"{member.full_name or member.username} is now HOD of {department}.")
    else:
        messages.success(request, f"The HOD position for {department} is now vacant.")
    return redirect(directory_url(request))


class FacultyForm(forms.ModelForm):
    is_active = forms.TypedChoiceField(label="Account access", choices=[(True, "Active"), (False, "Inactive")],
                                       coerce=lambda value: value == "True")

    class Meta:
        model = User
        fields = ("full_name", "faculty_department", "is_active")
        labels = {"faculty_department": "Department"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["full_name"].required = True
        self.fields["faculty_department"].queryset = Department.objects.order_by("name")
        self.fields["faculty_department"].empty_label = "Unassigned"

    def clean(self):
        data = super().clean()
        if Department.objects.filter(hod=self.instance).exists() and (
                not data.get("is_active") or data.get("faculty_department") != self.instance.faculty_department):
            raise forms.ValidationError("Remove or replace this HOD before disabling or transferring the account.")
        return data


@administrator
@transaction.atomic
def faculty_edit(request, pk):
    member = get_object_or_404(faculty_accounts().select_for_update(), pk=pk)
    form = FacultyForm(request.POST or None, instance=member)
    if form.is_valid():
        form.save()
        log(request, "Faculty updated", f"{member.username} · {member.faculty_department or 'Unassigned'} · "
            + ("Active" if member.is_active else "Inactive"))
        messages.success(request, f"Saved {member.full_name}.")
        return redirect(directory_url(request))
    return render(request, "manage_form.html", dict(title="Faculty profile", form=form, member=member,
        back=directory_url(request), leads=Department.objects.filter(hod=member)))


# Only the listed fields can be changed through academic administration.
CATALOG = {
    "departments": (Department, "department", ("name",), "name"),
    "courses": (Course, "course", ("department", "name"), "name"),
    "sections": (Section, "section", ("course", "batch", "semester", "letter"), "course__name"),
    "subjects": (Subject, "subject", ("course", "semester", "name"), "name"),
    "holidays": (Holiday, "holiday", ("name", "day"), "-day"),
    "substitutions": (Substitute, "substitution", ("day", "slot", "faculty"), "-day"),
}


def resource(kind):
    if kind not in CATALOG:
        raise Http404
    return CATALOG[kind]


@administrator
@require_safe
def catalog(request, kind):
    model, label, fields, ordering = resource(kind)
    rows = model.objects.order_by(ordering, "pk")
    term = query(request)
    departments = None
    department = None
    if kind == "departments":
        rows = rows.select_related("hod").annotate(size=Count("faculty"))
    if kind in ("sections", "subjects", "courses"):
        departments = Department.objects.order_by("name")
        department = department_filter(request)
        relation = "department" if kind == "courses" else "course__department"
        rows = rows.select_related(relation)
        if department:
            rows = rows.filter(**{relation: department})
    if kind == "substitutions":
        rows = rows.select_related("slot__subject", "slot__section__course", "slot__faculty", "faculty")
    if term:
        if kind == "sections":
            rows = rows.filter(Q(course__name__icontains=term) | Q(letter__iexact=term)
                               | Q(batch__icontains=term) | Q(semester__icontains=term))
        elif kind == "substitutions":
            rows = rows.filter(Q(faculty__full_name__icontains=term) | Q(faculty__username__icontains=term)
                               | Q(slot__subject__name__icontains=term))
        else:
            rows = rows.filter(name__icontains=term)
    return render(request, "catalog.html", dict(title=kind.title(), label=label, catalog_keys=CATALOG,
        description=f"Find, add and update {kind} for your institution.",
        kind=kind, term=term, departments=departments, department=department,
        filters=request.GET.urlencode(), **paginate(request, rows, 25)))


class AcademicForm(forms.ModelForm):
    def clean(self):
        data = super().clean()
        item = self.instance
        if (not item.pk or not isinstance(item, (Section, Subject))
                or not {"course", "semester"}.issubset(data)
                or not {"course", "semester"}.intersection(self.changed_data)):
            return data
        # ClassSlot.clean() checks the pair when a class is saved. Check the
        # other side here too, since an edit to the catalog skips that method.
        other = "subject" if isinstance(item, Section) else "section"
        pair = {f"{other}__course": data["course"], f"{other}__semester": data["semester"]}
        if item.routine_set.exclude(**pair).exists() or item.lecture_set.exclude(**pair).exists():
            raise forms.ValidationError(
                "This course or semester would conflict with a scheduled class or attendance record. "
                "Create a separate section or subject instead.")
        return data


def academic_form(model, fields, data, instance):
    widgets = {"day": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})}
    form_class = forms.modelform_factory(model, form=AcademicForm, fields=fields, widgets=widgets,
                                          labels={"letter": "Section", "slot": "Scheduled class"})
    form = form_class(data, instance=instance)
    if model == Substitute:
        slots = form.fields["slot"]
        slots.queryset = Routine.objects.select_related("section__course", "subject", "faculty")
        slots.label_from_instance = lambda r: f"{r.get_weekday_display()} · {r} · {r.faculty}"
        teachers = form.fields["faculty"]
        teachers.queryset = faculty_accounts().filter(is_active=True).order_by("full_name")
        teachers.label_from_instance = lambda t: f"{t.full_name} ({t.username})"
    return form


@administrator
@transaction.atomic
def academic_edit(request, kind, pk=None):
    model, label, fields, _ = resource(kind)
    item = get_object_or_404(model.objects.select_for_update(), pk=pk) if pk else None
    back = reverse("catalog", args=[kind]) + ("?" + request.GET.urlencode() if request.GET else "")
    if request.method == "POST" and item and request.POST.get("remove") == "yes":
        if isinstance(item, Department) and item.hod_id:
            messages.error(request, "Remove the department’s HOD first.")
            return redirect(back)
        return remove_item(request, item, label, back)
    form = academic_form(model, fields, request.POST or None, item)
    if not item and kind == "courses" and request.GET.get("department"):
        form.initial["department"] = department_filter(request)
    if form.is_valid():
        saved = form.save()
        log(request, ("Edited " if item else "Added ") + label, str(saved))
        messages.success(request, f"{label.capitalize()} saved.")
        return redirect(back)
    return render(request, "manage_form.html", dict(form=form, title=("Edit " if item else "Add ") + label,
                  back=back, remove=label if item else None))


def remove_item(request, item, label, back):
    description = str(item)
    try:
        with transaction.atomic():
            item.delete()
    except ProtectedError:
        messages.error(request, "This record is still in use. Review its linked records before removing it.")
    else:
        log(request, "Removed " + label, description)
        messages.success(request, f"{label.capitalize()} removed.")
    return redirect(back)


@administrator
@require_POST
def routine_remove(request, pk):
    item = get_object_or_404(Routine, pk=pk)
    return remove_item(request, item, "assignment", reverse("routine") + f"?section={item.section_id}")


@administrator
@require_POST
def restore(request, pk):
    student = get_object_or_404(Student, pk=pk, archived=True)
    student.archived = False
    student.save(update_fields=["archived"])
    log(request, "Student restored", student.uid)
    messages.success(request, "Student restored to the active directory.")
    return redirect("roster")


class MarkForm(forms.ModelForm):
    present = forms.TypedChoiceField(label="Attendance", choices=[(True, "Present"), (False, "Absent")],
                                     coerce=lambda value: value == "True")

    class Meta:
        model = Mark
        fields = ("present",)


@administrator
@transaction.atomic
def mark_edit(request, pk):
    mark = get_object_or_404(Mark.objects.select_for_update(), pk=pk, lecture__closed__isnull=False)
    back = reverse("live", args=[mark.lecture_id])
    if request.method == "POST" and request.POST.get("remove") == "yes":
        return remove_item(request, mark, "attendance record", back)
    form = MarkForm(request.POST or None, instance=mark)
    if form.is_valid():
        form.save()
        log(request, "Attendance updated", f"{mark} · {'Present' if mark.present else 'Absent'}")
        messages.success(request, "Attendance updated.")
        return redirect(back)
    return render(request, "manage_form.html", dict(title="Edit attendance", summary=f"{mark} · {mark.lecture.day}",
                  form=form, back=back, remove="attendance record"))


@administrator
@sensitive_post_parameters()
def password(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if form.is_valid():
        update_session_auth_hash(request, form.save())
        messages.success(request, "Your password has been changed.")
        return redirect("faculty")
    return render(request, "manage_form.html", dict(form=form, title="Change password", back=reverse("faculty")))


@administrator
@require_safe
def legacy(request, model, rest=""):
    destinations = {"user":"faculty", "student":"roster", "routine":"routine",
                    "mark":"attendance_history", "lecture":"attendance_history"}
    if model in destinations:
        return redirect(destinations[model])
    kinds = {item[0]._meta.model_name: key for key, item in CATALOG.items()}
    return redirect("catalog", kind=kinds[model]) if model in kinds else redirect("faculty")


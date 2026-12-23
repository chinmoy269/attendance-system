"""Shared academic selectors for staff screens."""
from django import forms
from django.core.paginator import Paginator

from .models import Course, Department, Section, Subject


class AcademicSelect(forms.Select):
    def create_option(self, name, value, *args, **kwargs):
        option = super().create_option(name, value, *args, **kwargs)
        obj = getattr(value, "instance", None)
        if obj:
            attrs = option["attrs"]
            attrs.update({"data-course": obj.course_id, "data-semester": obj.semester,
                          "data-department": obj.course.department_id})
            if isinstance(obj, Section):
                attrs.update({"data-batch": obj.batch, "data-letter": obj.letter})
        return option


def selectors(form, sections, field="section"):
    sections = sections.select_related("course__department")
    form.fields[field].queryset = sections
    form.fields[field].widget = AcademicSelect(choices=form.fields[field].choices,
                                               attrs={"data-academic": "section"})
    if "subject" in form.fields:
        subject = form.fields["subject"]
        subject.queryset = Subject.objects.select_related("course").order_by("course__name", "semester", "name")
        subject.widget = AcademicSelect(choices=subject.choices, attrs={"data-academic": "subject"})
    form.fields["department"] = forms.ModelChoiceField(
        Department.objects.filter(pk__in=sections.values("course__department")).order_by("name"),
        required=False, empty_label="All departments")
    form.fields["course"] = forms.ModelChoiceField(
        Course.objects.filter(pk__in=sections.values("course")).order_by("name"),
        required=False, empty_label="All courses")
    for key in ("batch", "semester"):
        values = sections.order_by(key).values_list(key, flat=True).distinct()
        form.fields[key] = forms.ChoiceField(required=False, choices=[("", "All batches" if key == "batch"
                                                                        else "All semesters"),
                                                                    *((v, v) for v in values)])
    form.order_fields(["department", "course", "batch", "semester", field])


def matches(section, data):
    return ((not data.get("department") or data["department"].pk == section.course.department_id)
            and (not data.get("course") or data["course"].pk == section.course_id)
            and (not data.get("batch") or data["batch"] == str(section.batch))
            and (not data.get("semester") or data["semester"] == str(section.semester)))


class ClassFilters(forms.Form):
    section = forms.ModelChoiceField(Section.objects.all(), required=False, empty_label="All sections")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        selectors(self, Section.objects.all())

    def sections(self):
        groups = self.fields["section"].queryset
        if not self.is_valid():
            return groups.none()
        for key, lookup in (("department", "course__department"), ("course", "course"),
                            ("batch", "batch"), ("semester", "semester"), ("section", "pk")):
            value = self.cleaned_data[key]
            if value:
                groups = groups.filter(**{lookup: value.pk if key == "section" else value})
        return groups


class ClassEditor(forms.ModelForm):
    def __init__(self, *args, sections=None, **kwargs):
        super().__init__(*args, **kwargs)
        selectors(self, Section.objects.all() if sections is None else sections)

    def clean(self):
        data = super().clean()
        if data.get("section") and not matches(data["section"], data):
            raise forms.ValidationError("Choose a section matching the selected filters.")
        return data


class HistoryFilters(ClassFilters):
    subject = forms.ModelChoiceField(Subject.objects.all(), required=False, empty_label="All subjects")
    start = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        data = super().clean()
        if data.get("start") and data.get("end") and data["start"] > data["end"]:
            self.add_error("end", "Choose a date on or after the start date.")
        return data

    def lectures(self, items):
        items = items.filter(section__in=self.sections())
        for key, field in (("subject", "subject"), ("start", "day__gte"), ("end", "day__lte")):
            if self.cleaned_data.get(key):
                items = items.filter(**{field: self.cleaned_data[key]})
        return items


def paginate(request, queryset, size=50):
    params = request.GET.copy()
    params.pop("page", None)
    return dict(results=Paginator(queryset, size).get_page(request.GET.get("page")), params=params.urlencode())

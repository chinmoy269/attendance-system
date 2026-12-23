from functools import lru_cache
from django import forms
from django.utils.translation import get_language
from .filters import ClassEditor
from django.contrib.auth.forms import UserCreationForm
from .models import Lecture, Routine, Section, Student, User


class Registration(UserCreationForm):
    full_name = forms.CharField(max_length=150)

    class Meta:
        model = User
        fields = ("full_name", "username")
        labels = {"username": "Faculty ID"}
        help_texts = {"username": ""}


class StudentForm(ClassEditor):
    class Meta:
        model = Student
        fields = ("section", "uid", "name")


class ClassroomField(forms.CharField):
    def clean(self, value):
        value = super().clean(value)
        if not value:
            return None
        try:
            lat, lon = map(float, value.split(","))
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return lat, lon
        except ValueError:
            pass
        raise forms.ValidationError("Enter latitude and longitude as two decimal numbers separated by a comma.")


class LectureForm(ClassEditor):
    instructor = forms.ModelChoiceField(queryset=User.objects.none(), required=False,
        label="Instructor", help_text="Choose the faculty member taking this class.")
    classroom = ClassroomField(
        label="Classroom latitude, longitude (optional)", required=False, max_length=64,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
        help_text="If GPS is inaccurate, right-click your classroom on Google Maps and copy the coordinates here. Leave blank to use this device’s location.",
    )

    class Meta:
        model = Lecture
        fields = ("section", "subject", "period")

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields.pop("classroom")
        if actor.is_superuser:
            from django.db.models import Q
            self.fields["instructor"].queryset = User.objects.filter(
                Q(is_staff=False, is_superuser=False) | Q(pk=actor.pk), is_active=True
            ).order_by("full_name", "username")
            self.fields["instructor"].initial = actor
            self.order_fields(["department", "course", "batch", "semester", "section", "subject",
                               "period", "instructor"])
        else:
            self.fields.pop("instructor")


class RoutineForm(ClassEditor):
    class Meta:
        model = Routine
        fields = ("weekday", "period", "section", "subject", "faculty")

    def __init__(self, *args, sections, **kwargs):
        super().__init__(*args, sections=sections, **kwargs)
        self.fields["faculty"].queryset = User.objects.filter(is_active=True, is_staff=False)


class Submission(forms.Form):
    uid = forms.CharField(label="Unique ID", max_length=50)
    name = forms.CharField(label="Full name", max_length=150)

    def as_p(self):
        if self.is_bound or self.initial or self.prefix:
            return super().as_p()
        return empty_submission_fields(get_language())


@lru_cache(maxsize=8)
def empty_submission_fields(language):
    # Only the two blank student fields. CSRF, nonce and permissions are
    # rendered outside this fragment on every request.
    return forms.Form.as_p(Submission())

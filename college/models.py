from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models as m
from django.utils import timezone


class User(AbstractUser):
    terms_accepted = m.BooleanField(default=False, editable=False)
    terms_version = m.CharField(max_length=32, blank=True, editable=False)
    terms_accepted_at = m.DateTimeField(null=True, blank=True, editable=False)

    @property
    def current_terms(self):
        return self.terms_accepted and self.terms_version == settings.TERMS_VERSION and bool(self.terms_accepted_at)

    def accept_terms(self):
        self.terms_accepted = True
        self.terms_version = settings.TERMS_VERSION
        self.terms_accepted_at = timezone.now()

    faculty_department = m.ForeignKey("Department", verbose_name="department", null=True, blank=True, on_delete=m.PROTECT,
                              related_name="faculty")
    full_name = m.CharField(max_length=150, blank=True)
    otp_key = m.CharField(max_length=256, blank=True, editable=False)
    last_step = m.BigIntegerField(default=-1, editable=False)


class Department(m.Model):
    name = m.CharField(max_length=100, unique=True)
    hod = m.ForeignKey(User, null=True, blank=True, on_delete=m.SET_NULL,
                       limit_choices_to={"is_active": True, "is_staff": False})

    def __str__(self):
        return self.name


class Course(m.Model):
    department = m.ForeignKey(Department, on_delete=m.PROTECT)
    name = m.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.name


class Section(m.Model):
    course = m.ForeignKey(Course, on_delete=m.PROTECT)
    batch = m.PositiveIntegerField()
    semester = m.PositiveSmallIntegerField()
    letter = m.CharField(max_length=8)

    class Meta:
        unique_together = ("course", "batch", "semester", "letter")
        ordering = ["course__name", "batch", "semester", "letter"]

    def __str__(self):
        return f"{self.course} · {self.batch} · Sem {self.semester} · {self.letter}"


class Student(m.Model):
    uid = m.CharField("Unique ID", max_length=50, unique=True)
    name = m.CharField(max_length=150)
    section = m.ForeignKey(Section, on_delete=m.PROTECT)
    archived = m.BooleanField(default=False)

    def __str__(self):
        return f"{self.uid} · {self.name}"


class StudentPasskey(m.Model):
    student = m.OneToOneField(Student, on_delete=m.CASCADE, related_name="passkey")
    credential_id = m.BinaryField(unique=True)
    public_key = m.BinaryField()
    sign_count = m.PositiveBigIntegerField(default=0)
    terms_version = m.CharField(max_length=32)
    terms_accepted_at = m.DateTimeField()


class PasskeyInvitation(m.Model):
    student = m.OneToOneField(Student, on_delete=m.CASCADE)
    code_hash = m.CharField(max_length=64, unique=True)
    expires = m.DateTimeField()


class Subject(m.Model):
    course = m.ForeignKey(Course, on_delete=m.PROTECT)
    semester = m.PositiveSmallIntegerField()
    name = m.CharField(max_length=100)

    class Meta:
        unique_together = ("course", "semester", "name")

    def __str__(self):
        return f"{self.course} · Sem {self.semester} · {self.name}"


PERIODS = list(enumerate(["09:30–10:20", "10:20–11:10", "11:10–12:00",
                          "12:00–12:50", "13:40–14:30", "14:30–15:20", "15:20–16:10"], 1))


class ClassSlot(m.Model):
    section = m.ForeignKey(Section, on_delete=m.PROTECT)
    subject = m.ForeignKey(Subject, on_delete=m.PROTECT)
    period = m.PositiveSmallIntegerField(choices=PERIODS)
    faculty = m.ForeignKey(User, on_delete=m.PROTECT)

    class Meta:
        abstract = True

    def clean(self):
        if self.section_id and self.subject_id and (
            self.section.course_id != self.subject.course_id or
            self.section.semester != self.subject.semester
        ):
            raise ValidationError("Choose a subject for this course and semester.")

    def __str__(self):
        return f"{self.section} · {self.subject.name} · P{self.period}"


class Routine(ClassSlot):
    weekday = m.PositiveSmallIntegerField(choices=list(enumerate(
        ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])))

    class Meta:
        unique_together = [("weekday", "period", "section"), ("weekday", "period", "faculty")]
        ordering = ["weekday", "period"]


class Lecture(ClassSlot):
    day = m.DateField(default=timezone.localdate)
    paused = m.BooleanField(default=False)
    generation = m.PositiveIntegerField(default=0)
    radius = m.PositiveIntegerField(default=75)
    qr_seconds = m.PositiveIntegerField(default=90)
    form_seconds = m.PositiveIntegerField(default=60)
    started = m.DateTimeField(default=timezone.now)
    closed = m.DateTimeField(null=True, blank=True)
    latitude = m.FloatField(null=True)
    longitude = m.FloatField(null=True)

    class Meta:
        unique_together = [("day", "period", "section"), ("day", "period", "faculty")]
        ordering = ["-started"]


class Mark(m.Model):
    lecture = m.ForeignKey(Lecture, on_delete=m.PROTECT)
    student = m.ForeignKey(Student, on_delete=m.PROTECT)
    present = m.BooleanField(default=False)
    marked_at = m.DateTimeField(null=True, blank=True)
    browser = m.CharField(max_length=64, null=True, editable=False)

    class Meta:
        unique_together = [("lecture", "student"), ("lecture", "browser")]

    def __str__(self):
        return f"{self.lecture} · {self.student}"


class Policy(m.Model):
    contact_email = m.EmailField("Public contact email", blank=True, default="")
    contact_phone = m.CharField("Public phone number", max_length=32, blank=True, default="")
    institution = m.CharField(max_length=100, default="Campus Attendance")
    radius = m.PositiveIntegerField(default=75)
    qr_seconds = m.PositiveIntegerField(default=90)
    form_seconds = m.PositiveIntegerField(default=60)
    shortage = m.PositiveIntegerField(default=75)

    @classmethod
    def current(cls):
        from django.conf import settings
        return cls.objects.get_or_create(pk=1, defaults=dict(
            radius=settings.RADIUS_METRES, qr_seconds=settings.QR_SECONDS,
            form_seconds=settings.FORM_SECONDS))[0]


class Promotion(m.Model):
    student = m.ForeignKey(Student, on_delete=m.PROTECT)
    previous = m.ForeignKey(Section, on_delete=m.PROTECT, related_name="+")
    destination = m.ForeignKey(Section, on_delete=m.PROTECT, related_name="+")
    created = m.DateTimeField(auto_now_add=True)
    actor = m.ForeignKey(User, on_delete=m.PROTECT)


class Correction(m.Model):
    mark = m.ForeignKey(Mark, on_delete=m.PROTECT)
    requester = m.ForeignKey(User, on_delete=m.PROTECT)
    requested_present = m.BooleanField()
    reason = m.CharField(max_length=500)
    created = m.DateTimeField(auto_now_add=True)
    resolved = m.DateTimeField(null=True)
    reviewer = m.ForeignKey(User, null=True, on_delete=m.PROTECT, related_name="+")
    accepted = m.BooleanField(null=True)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["mark"], condition=m.Q(resolved=None),
                                          name="one_pending_per_mark")]


class Event(m.Model):
    actor = m.ForeignKey(User, null=True, on_delete=m.SET_NULL)
    created = m.DateTimeField(auto_now_add=True)
    action = m.CharField(max_length=80)
    detail = m.TextField()

    class Meta:
        ordering = ["-created"]


class Holiday(m.Model):
    day = m.DateField(unique=True)
    name = m.CharField(max_length=100)

    def __str__(self):
        return f"{self.day} · {self.name}"


class Substitute(m.Model):
    day = m.DateField()
    slot = m.ForeignKey(Routine, on_delete=m.CASCADE)
    faculty = m.ForeignKey(User, on_delete=m.PROTECT, limit_choices_to={"is_active": True})

    class Meta:
        unique_together = ("day", "slot")

    def clean(self):
        if not self.day or not self.slot_id or not self.faculty_id:
            return
        if self.day.weekday() != self.slot.weekday or Holiday.objects.filter(day=self.day).exists():
            raise ValidationError("Choose a teaching day matching the weekday.")
        if (Routine.objects.filter(weekday=self.slot.weekday, period=self.slot.period,
                                   faculty=self.faculty).exists() or
                Substitute.objects.filter(day=self.day, slot__period=self.slot.period,
                                          faculty=self.faculty).exclude(pk=self.pk).exists()):
            raise ValidationError("The substitute already has a class in that period.")

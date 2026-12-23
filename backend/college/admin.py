from django.contrib import admin
from django.shortcuts import redirect
from .models import Holiday, Substitute, Course, Department, Lecture, Mark, Routine, Section, Student, Subject, User


class Portal(admin.AdminSite):
    site_header = "Attendance administration"

    def login(self, request, extra_context=None):
        return redirect("login")

    def has_permission(self, request):
        return super().has_permission(request) and request.user.is_superuser and request.session.get("otp_user") == request.user.pk


portal = Portal(name="admin")


@admin.register(User, site=portal)
class FacultyAdmin(admin.ModelAdmin):
    change_form_template = "admin/permission_form.html"
    list_display = ("username", "full_name", "faculty_department", "is_active")
    list_filter = ("faculty_department", "is_active")
    search_fields = ("username", "full_name")
    readonly_fields = ("username", "terms_accepted", "terms_version", "terms_accepted_at")
    fields = ("username", "full_name", "faculty_department", "is_active", *readonly_fields[1:])

    def get_queryset(self, request):
        return super().get_queryset(request).filter(is_staff=False, is_superuser=False)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Student, site=portal)
class StudentAdmin(admin.ModelAdmin):
    change_form_template = "admin/permission_form.html"
    list_display = ("uid", "name", "section", "archived")
    search_fields = ("uid", "name")
    list_filter = ("archived", "section__course__department", "section__course", "section__batch", "section__semester", "section__letter")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Mark, site=portal)
class MarkAdmin(admin.ModelAdmin):
    list_display = ("student", "lecture", "present", "marked_at")
    readonly_fields = ("student", "lecture", "marked_at")
    search_fields = ("student__uid",)

    def has_add_permission(self, request):
        return False


@admin.register(Lecture, site=portal)
class LectureAdmin(admin.ModelAdmin):
    list_display = ("section", "day", "period", "subject", "faculty", "closed")
    list_filter = ("day", "section__course__department", "section__semester", "section__letter", "subject")
    exclude = ("latitude", "longitude")

    def has_change_permission(self, request, obj=None):
        return False

    has_add_permission = has_change_permission
    has_delete_permission = has_change_permission


@admin.register(Routine, site=portal)
class RoutineAdmin(admin.ModelAdmin):
    def changelist_view(self, request, extra_context=None):
        return redirect("routine")


portal.register([Course, Department, Section, Subject, Holiday, Substitute])

"""Record browser choices separately from account-level acceptance."""
from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse, resolve, Resolver404
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST


# Labels are kept next to their purposes so the server and UI share the same keys.
CHOICES = {
    "login": ("Sign-in", "I allow the portal to use my sign-in details to verify my identity and start a session."),
    "registration": ("Account registration", "I allow the institution to store my name and staff ID to review and manage this account."),
    "terms": ("Terms and Conditions", "I agree to the"),
    "roster": ("Student record", "I am authorized to enter and save this student’s information."),
    "staff": ("Faculty record", "I am authorized to update this faculty member’s account information."),
    "upload": ("Roster upload", "I am authorized to upload this student list for validation and preview."),
    "import": ("Roster import", "I am authorized to save these student records in the register."),
    "correction": ("Correction request", "I authorize the administrator to review this reason with the attendance record."),
    "classroom": ("Classroom location", "I allow the portal to use my device location or the point I enter for this class until attendance closes."),
    "relocate": ("Classroom update", "I authorize saving this new classroom point until attendance closes."),
    "attendance": ("Attendance details", "I allow the portal to use my ID and name to process my attendance for this class."),
    "location": ("Student location", "I allow location readings for this check-in only. My coordinates won’t be saved in the register."),
    "maps": ("Google Maps", "I allow this classroom point to be shared with Google Maps when I open the map."),
}

SCOPES = {
    "login": ("login",),
    "register": ("registration", "terms"),
    "student": ("roster",),
    "edit": ("roster",),
    "faculty_edit": ("staff",),
    "correct": ("correction",),
    "start": (),
    "relocate": ("relocate",),
    "submit": ("attendance",),
    "terms": ("terms",),
}
AGE = 30 * 24 * 3600
PREFIX = "campus_choice_"


def scopes(request):
    name = request.resolver_match.view_name
    if name == "upload":
        return ("import",) if request.POST.get("confirm") else ("upload",)
    if name == "edit" and request.POST.get("archive"):
        return ()
    return SCOPES.get(name, ())


def context(request):
    if not request.resolver_match:
        return {}
    return {
        "terms_version": settings.TERMS_VERSION,
        "permission_boxes": [(key, CHOICES[key][1]) for key in scopes(request)],
        "maps_label": CHOICES["maps"][1],
        "import_label": CHOICES["import"][1],
    }


def record(request, response, key, allowed):
    response.set_signed_cookie(
        PREFIX + key, "yes" if allowed else "no", max_age=AGE,
        httponly=True, secure=request.is_secure() or settings.SESSION_COOKIE_SECURE,
        samesite="Lax", salt="permissions.v1",
    )


@require_POST
def choice(request):
    # This endpoint only updates a preference on the requesting browser.
    # A cookie never authorizes a submission or changes an account.
    key, value = request.POST.get("key"), request.POST.get("value")
    if key not in CHOICES or value not in ("yes", "no"):
        return HttpResponse(status=400)
    response = HttpResponse(status=204)
    record(request, response, key, value == "yes")
    return response


@require_POST
def clear(request):
    response = redirect("privacy")
    for key in CHOICES:
        response.delete_cookie(PREFIX + key, samesite="Lax")
    messages.success(request, "Saved permission choices cleared from this browser.")
    return response


def privacy(request):
    saved = []
    for key, (label, _) in CHOICES.items():
        value = request.get_signed_cookie(PREFIX + key, default="", salt="permissions.v1", max_age=AGE)
        if value in ("yes", "no"):
            saved.append((label, value == "yes"))
    return render(request, "privacy.html", {"saved_choices": saved})


def login_destination(request, target):
    """Return only a local portal page the signed-in user can open."""
    if (target and target.startswith("/") and not target.startswith("//")
            and url_has_allowed_host_and_scheme(target, allowed_hosts=set())):
        path = target.partition("?")[0]
        try:
            name = resolve(path).url_name
        except Resolver404:
            pass
        else:
            shared = {"dashboard", "roster", "student", "edit", "upload", "attendance_history",
                      "reports", "corrections", "correct", "routine", "slot", "start", "live"}
            administration = {"faculty", "faculty_edit", "admin_password", "catalog", "academic_add",
                              "academic_edit", "mark_edit", "settings", "audit", "promote"}
            if name in shared or (request.user.is_superuser and name in administration):
                return target
    return reverse("dashboard")


def accept_current_terms(user):
    if not user.current_terms:
        user.accept_terms()
        user.save(update_fields=["terms_accepted", "terms_version", "terms_accepted_at"])


def terms(request):
    if request.method == "POST":
        if not request.user.is_authenticated:
            return redirect("login")
        accept_current_terms(request.user)
        request.session.pop("needs_terms", None)
        return redirect(login_destination(request, request.session.pop("terms_next", None)))
    return render(request, "terms.html")


class Permissions:
    """Check submitted fields before a view processes the corresponding data."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        for key, allowed in getattr(request, "submitted_choices", {}).items():
            record(request, response, key, allowed)
        return response

    def process_view(self, request, view_func, view_args, view_kwargs):
        name = request.resolver_match.view_name
        if name == "choice":
            return
        public = {"login", "logout", "register", "privacy", "terms", "choice", "clear_choices", "scan", "submit"}
        if request.session.get("needs_terms") and request.user.is_authenticated:
            if request.user.current_terms:
                request.session.pop("needs_terms", None)
                request.session.pop("terms_next", None)
            elif name not in public:
                return redirect("login" if request.user.is_superuser else "terms")
        if request.method != "POST" or (name not in public and not request.user.is_authenticated):
            return
        required = scopes(request)
        if not required:
            return
        request.submitted_choices = {key: request.POST.getlist("allow_" + key) == ["yes"]
                                     for key in required}
        if "terms" in required and request.POST.get("terms_version") != settings.TERMS_VERSION:
            return render(request, "notice.html", {"title": "Reload the form and review the current terms."}, status=400)
        if not all(request.submitted_choices.values()):
            text = "Please review and check the required permissions before continuing."
            if name == "submit" and request.POST.get("check_location") == "1":
                return JsonResponse({"error": text}, status=400)
            return render(request, "notice.html", {"title": text}, status=400)


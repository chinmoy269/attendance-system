from .models import Policy

# Include related detail and edit screens in their parent navigation item.
LINKS = (
    ("dashboard", "Dashboard", {"dashboard", "start", "live"}),
    ("roster", "Students", {"roster", "student", "edit", "upload", "promote"}),
    ("attendance_history", "History", {"attendance_history"}),
    ("routine", "Routine", {"routine", "slot"}),
    ("reports", "Reports", {"reports"}),
    ("corrections", "Corrections", {"corrections", "correct"}),
    ("faculty", "Administration", {"settings", "audit", "faculty", "faculty_edit", "catalog", "academic_add", "academic_edit", "admin_password", "mark_edit"}),
)


PAGE_DETAILS = {
    "login": ("Staff sign in", "Sign in to manage classes, student records and attendance."),
    "register": ("Faculty registration", "Request a faculty account for your institution."),
    "dashboard": ("Dashboard", "See your schedule, open attendance sessions and recent classes."),
    "roster": ("Students", "Find student records by name, ID, department or section."),
    "student": ("Add student", "Add a student to a class roster."),
    "edit": ("Edit student", "Update a student’s class assignment or profile."),
    "upload": ("Import students", "Preview and import student lists from CSV or Excel."),
    "routine": ("Weekly routine", "Check the weekly timetable by department, course and section."),
    "slot": ("Edit assignment", "Update a period in the weekly timetable."),
    "start": ("Create attendance", "Select a class and confirm its classroom point to generate a QR code."),
    "live": ("Class register", "View attendance and check-ins for this class."),
    "submit": ("Mark attendance", "Check in for the current class using your student ID."),
    "attendance_history": ("Attendance history", "Find a closed class register by subject, date or section."),
    "reports": ("Attendance reports", "Filter attendance summaries and export class reports."),
    "corrections": ("Correction requests", "Review attendance correction requests and their outcomes."),
    "correct": ("Request correction", "Request a change to a closed attendance record."),
    "faculty": ("Faculty", "Browse faculty by department and manage department heads."),
    "faculty_edit": ("Faculty profile", "Manage department membership and account access."),
    "privacy": ("Privacy Policy", "Learn how account, attendance and location details are used."),
    "terms": ("Terms and Conditions", "Review the terms of use for the attendance portal."),
    "audit": ("Activity log", "Review administrative changes and student promotions."),
    "settings": ("Institution settings", "Manage contact details, attendance rules and QR settings."),
    "promote": ("Promote students", "Preview a section’s move to the next semester."),
    "admin_password": ("Change password", "Change your administrator account password."),
    "mark_edit": ("Edit attendance", "Update a student’s mark in a closed class."),
}


def shell(request):
    policy = Policy.objects.filter(pk=1).first() or Policy()
    number = "".join(c for c in policy.contact_phone if c in "+0123456789")
    match = request.resolver_match
    current = match.url_name if match else ""
    links = []
    if request.user.is_authenticated:
        links = [(route, label, current in pages) for route, label, pages in LINKS
                 if route != "faculty" or request.user.is_superuser]
    page_title, description = PAGE_DETAILS.get(current, ("Attendance portal", "Manage academic records and attendance."))
    from django.conf import settings
    return {"campus_name": policy.institution, "portal_links": links,
            "student_gateway": getattr(settings, "STUDENT_GATEWAY", False),
            "site_phone": policy.contact_phone, "phone_number": number, "site_email": policy.contact_email,
            "page_title": page_title, "description": description}


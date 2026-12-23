from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from college.models import Course, Department, Section


class Command(BaseCommand):
    help = "Create initial courses and first-semester sections"

    def add_arguments(self, parser):
        parser.add_argument("--batch", type=int, default=timezone.localdate().year)

    @transaction.atomic
    def handle(self, batch, **options):
        for name in ("BCA", "BBA", "MBA", "MCA", "B.Tech CSE", "B.Tech ECE",
                     "B.Tech Electrical", "B.Tech Mechanical", "B.Tech Civil",
                     "Hotel Management", "Hospitality Management"):
            dept, _ = Department.objects.get_or_create(name=name)
            course, _ = Course.objects.get_or_create(name=name, defaults={"department": dept})
            for letter in "ABCDE":
                Section.objects.get_or_create(course=course, semester=1, letter=letter, batch=batch)

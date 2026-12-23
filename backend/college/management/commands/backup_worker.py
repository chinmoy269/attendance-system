import time
from pathlib import Path
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone


class Command(BaseCommand):
    help = "Run a single backup worker. Take a snapshot daily after 02:00 IST."

    def handle(self, **options):
        folder = Path("backups")
        while True:
            close_old_connections()
            now = timezone.localtime()
            marker = folder / f"{now.date()}.done"
            if now.hour >= 2 and not marker.exists():
                call_command("snapshot", directory=folder)
                marker.touch()
                call_command("clearsessions")
            time.sleep(300)

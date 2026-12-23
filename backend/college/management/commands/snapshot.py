"""Encrypted application-data snapshots. Restore only into a fresh migrated database."""
import os
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.fernet import Fernet, InvalidToken
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from college.models import Event, Lecture, User, Department


class Command(BaseCommand):
    help = "Backup all college records and admin logs, or restore into an empty database"

    def add_arguments(self, parser):
        parser.add_argument("--restore", type=Path)
        parser.add_argument("--directory", type=Path, default=Path("backups"))

    def handle(self, restore, directory, **kwargs):
        if not os.getenv("ATTENDANCE_BACKUP_KEY"):
            raise CommandError("Supply ATTENDANCE_BACKUP_KEY separately from the backup.")
        cipher = Fernet(os.environ["ATTENDANCE_BACKUP_KEY"])
        if restore:
            try:
                data = cipher.decrypt(restore.read_bytes())
            except InvalidToken as exc:
                raise CommandError("Wrong key or damaged snapshot.") from exc
            with transaction.atomic():
                if User.objects.exists() or Department.objects.exists() or Event.objects.exists():
                    raise CommandError("Restore requires a fresh, unseeded database.")
                with TemporaryDirectory() as tmp:
                    path = Path(tmp) / "data.json"
                    path.write_bytes(data)
                    call_command("loaddata", str(path), verbosity=0)
                Lecture.objects.filter(closed=None).update(paused=True, latitude=None, longitude=None)
                Event.objects.create(action="Backup restored", detail=restore.name)
            self.stdout.write("Restored. Close interrupted classes before restarting attendance.")
            return
        out = io.StringIO()
        with transaction.atomic():
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            call_command("dumpdata", "college", "admin.logentry", use_natural_foreign_keys=True,
                         stdout=out, verbosity=0)
        records = json.loads(out.getvalue())
        for record in records:
            if record["model"] == "college.lecture":
                record["fields"].update(latitude=None, longitude=None)
        directory.mkdir(parents=True, exist_ok=True)
        stamp = timezone.now().strftime("%Y%m%d-%H%M%S-%f")
        target = directory / f"attendance-{stamp}.backup"
        temp = target.with_suffix(".partial")
        temp.write_bytes(cipher.encrypt(json.dumps(records).encode()))
        temp.replace(target)
        self.stdout.write(str(target))

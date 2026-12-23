import csv
import io
import secrets
import zipfile
from xml.parsers import expat
from xml.etree.ElementTree import ParseError

import openpyxl
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render

from .models import Section, Student
from .office import log
from .views import managed

HEADER = ["Unique ID", "Full Name", "Course", "Batch", "Semester", "Section"]


@login_required
def template(request):
    return HttpResponse(",".join(HEADER)+"\r\n", content_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="students.csv"'})


class Upload(forms.Form):
    file = forms.FileField(label="CSV or Excel workbook (.xlsx)")


class InvalidRoster(ValueError):
    """Message suitable for showing to the uploading staff member."""


def reject_dtd(*_):
    raise InvalidRoster("Use a plain workbook without XML document types.")


def check_workbook(archive):
    entries = archive.infolist()
    names = set(archive.namelist())
    if len(entries) > 256 or len(names) != len(entries) or sum(e.file_size for e in entries) > 12_000_000:
        raise InvalidRoster("Workbook exceeds the allowed size or complexity.")
    if not {"[Content_Types].xml", "xl/workbook.xml"} <= names:
        raise InvalidRoster("Choose an Excel workbook saved as .xlsx.")
    for entry in entries:
        name = entry.filename.lower()
        if entry.flag_bits & 1 or name.endswith(".bin") or name.startswith(("xl/embeddings/", "xl/externallinks/")):
            raise InvalidRoster("Use a plain workbook without encryption, macros or linked files.")
        if name.endswith((".xml", ".rels")):
            parser = expat.ParserCreate()
            parser.StartDoctypeDeclHandler = reject_dtd
            with archive.open(entry) as part:
                parser.ParseFile(part)


def rows(upload):
    if upload.size > 2_000_000:
        raise InvalidRoster("File exceeds 2 MB.")
    if upload.name.lower().endswith(".csv"):
        yield from csv.reader(io.StringIO(upload.read().decode("utf-8-sig")), strict=True)
    elif upload.name.lower().endswith(".xlsx"):
        with zipfile.ZipFile(upload) as archive:
            check_workbook(archive)
        upload.seek(0)
        book = openpyxl.load_workbook(upload, read_only=True, keep_links=False)
        try:
            sheet = book.active
            if not sheet or (sheet.max_column or 0) > len(HEADER) or (sheet.max_row or 0) > 1001:
                raise InvalidRoster("Use six columns and up to 1,000 student rows.")
            sheet.reset_dimensions()
            for row in sheet.iter_rows(max_col=len(HEADER)+1, values_only=True):
                if row[-1] is not None:
                    raise InvalidRoster("Use the six columns in the template.")
                yield row[:-1]
        finally:
            book.close()
    else:
        raise InvalidRoster("Choose a CSV or .xlsx file.")


def validate(upload, allowed_sections):
    source = rows(upload)
    if list(next(source, [])) != HEADER:
        raise InvalidRoster("Use the supplied template headers in order.")
    sections = {(s.course.name, str(s.batch), str(s.semester), s.letter): s.pk
                for s in allowed_sections.select_related("course")}
    seen = set()
    result = []
    for i, row in enumerate(source, 2):
        if i > 1001:
            raise InvalidRoster("Import up to 1,000 rows per file.")
        cells = [str(v).strip() if v is not None else "" for v in row]
        if not any(cells):
            continue
        if len(cells) != 6 or not all(cells) or any(v.startswith("=") or any(ord(c) < 32 for c in v) for v in cells):
            raise InvalidRoster(f"Row {i} needs six non-empty values without formulas.")
        uid, name, *key = cells
        if len(uid) > 50 or len(name) > 150 or uid in seen:
            raise InvalidRoster(f"Row {i} has a repeated ID or an overlong ID or name.")
        section = sections.get(tuple(key))
        if not section:
            raise InvalidRoster(f"Row {i} does not match an existing section.")
        seen.add(uid)
        result.append([uid, name, section, " · ".join(key)])
    if not result:
        raise InvalidRoster("No student records found.")
    if Student.objects.filter(uid__in=seen).exists():
        raise InvalidRoster("One or more IDs already exist. Check archived students too.")
    return result


@login_required
def upload(request):
    allowed_sections = managed(request.user)
    if not allowed_sections.exists():
        raise PermissionDenied
    form = Upload(request.POST or None, request.FILES or None)
    preview = []
    preview_id = None
    if request.method == "POST":
        if request.POST.get("confirm"):
            pending = request.session.get("students_preview")
            if not isinstance(pending, dict) or request.POST["confirm"] != pending.get("id"):
                messages.error(request, "This preview has expired. Review the latest roster before confirming.")
                return redirect("upload")
            del request.session["students_preview"]
            pending = pending["rows"]
            section_ids = {row[2] for row in pending}
            if allowed_sections.filter(pk__in=section_ids).count() != len(section_ids):
                raise PermissionDenied
            try:
                with transaction.atomic():
                    Student.objects.bulk_create([Student(uid=u, name=n, section_id=s)
                                                 for u, n, s, _ in pending])
                    log(request, "Imported students", len(pending))
                messages.success(request, f"Imported {len(pending)} students.")
                return redirect("dashboard")
            except IntegrityError:
                messages.error(request, "Records changed. No students imported. Preview again.")
                return redirect("upload")
        request.session.pop("students_preview", None)
        if form.is_valid():
            try:
                preview = validate(form.cleaned_data["file"], allowed_sections)
                preview_id = secrets.token_urlsafe()
                request.session["students_preview"] = {"id": preview_id, "rows": preview}
            except InvalidRoster as error:
                form.add_error("file", str(error))
            except (ValueError, csv.Error, zipfile.BadZipFile, KeyError, ParseError,
                    TypeError, OSError, RuntimeError, IndexError, AttributeError, expat.ExpatError,
                    openpyxl.utils.exceptions.InvalidFileException, OverflowError, EOFError):
                form.add_error("file", "Cannot read this file. Use a UTF-8 CSV or a plain .xlsx workbook.")
    return render(request, "import.html", dict(form=form, preview=preview, preview_id=preview_id))

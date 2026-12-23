import io
from itertools import chain, islice
from xml.sax.saxutils import escape

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.http import HttpResponse
from django.shortcuts import render
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, LongTable

from .models import Mark, Policy
from .filters import HistoryFilters
from .views import history


class Filters(HistoryFilters):
    uid = forms.CharField(label="Student ID", max_length=50, required=False)
    group = forms.ChoiceField(choices=[("", "Class register"), ("student", "By student"),
        ("shortage", "Low attendance"), ("subject", "By subject"), ("day", "Daily"),
        ("month", "Monthly"), ("department", "By department")], required=False)


def register_row(record):
    day, period, course, batch, semester, letter, subject, uid, name, present = record
    section = f"{course} · {batch} · Sem {semester} · {letter}"
    return [str(day), period, section, subject, uid, name, "Present" if present else "Absent"]


def summary_row(record):
    *labels, present, total = record
    return [" · ".join(map(str, labels)), present, total, f"{100 * present / total:.1f}%"]


def build(marks, data, threshold):
    """Keep the report lazy until the caller selects a page or starts an export."""
    if data["uid"]:
        marks = marks.filter(student__uid=data["uid"])
    group = data["group"]
    if not group:
        records = marks.order_by("-lecture__day", "lecture__period", "student__uid", "pk").values_list(
            "lecture__day", "lecture__period", "lecture__section__course__name",
            "lecture__section__batch", "lecture__section__semester", "lecture__section__letter",
            "lecture__subject__name", "student__uid", "student__name", "present")
        return ["Date", "Period", "Class", "Subject", "ID", "Name", "Status"], records, register_row
    fields = {"student": ["student__uid", "student__name"], "subject": ["lecture__subject__course__name",
              "lecture__subject__semester", "lecture__subject__name"], "day": ["lecture__day"],
              "month": ["lecture__day__year", "lecture__day__month"],
              "department": ["lecture__section__course__department__name"]}
    keys = fields["student" if group == "shortage" else group]
    counts = marks.values(*keys).annotate(total=Count("id"), yes=Count("id", filter=Q(present=True))).order_by(*keys)
    if group == "shortage":
        # Compare integer products to avoid rounding or integer division in SQL.
        counts = counts.alias(scaled=F("yes") * 100).filter(scaled__lt=F("total") * threshold)
    records = counts.values_list(*keys, "yes", "total")
    return ["Group", "Present", "Total", "Attendance"], records, summary_row


def excel_cell(sheet, value):
    if not isinstance(value, str):
        return value
    cell = WriteOnlyCell(sheet, value=value)
    cell.data_type = "s"  # Preserve IDs and names as literal text, including leading '='.
    return cell


def export(kind, headers, rows, title):
    output = io.BytesIO()
    if kind == "xlsx":
        book = Workbook(write_only=True)
        sheet = book.create_sheet("Attendance")
        sheet.freeze_panes = "A2"
        # A write-only worksheet needs its widths before the first row.
        rows = iter(rows)
        sample = list(islice(rows, 100))
        for number, column in enumerate(zip(headers, *sample), 1):
            width = min(55, max(len(str(value)) for value in column) + 3)
            sheet.column_dimensions[get_column_letter(number)].width = width
        sheet.append(headers)
        for row in chain(sample, rows):
            sheet.append(excel_cell(sheet, value) for value in row)
        book.save(output)
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        styles = getSampleStyleSheet()
        doc = SimpleDocTemplate(output, pagesize=landscape(A4), leftMargin=30, rightMargin=30)
        table = LongTable([headers] + [[Paragraph(escape(str(c)), styles["BodyText"]) for c in r]
                          for r in rows], repeatRows=1, colWidths=[760/len(headers)]*len(headers),
                          style=[("BACKGROUND", (0,0), (-1,0), colors.HexColor("#124b42")),
                                 ("TEXTCOLOR", (0,0), (-1,0), colors.white),
                                 ("VALIGN", (0,0), (-1,-1), "TOP"),
                                 ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.whitesmoke])])
        doc.build([Paragraph(escape(title), styles["Title"]), table])
        mime = "application/pdf"
    return HttpResponse(output.getvalue(), content_type=mime,
        headers={"Content-Disposition": f'attachment; filename="attendance.{kind}"'})


@login_required
def reports(request):
    form = Filters(request.GET)
    policy = Policy.current()
    headers, records = [], []
    if form.is_valid():
        marks = Mark.objects.filter(lecture__in=form.lectures(history(request.user)), lecture__closed__isnull=False)
        headers, records, format_row = build(marks, form.cleaned_data, policy.shortage)
        if request.GET.get("export") in ("xlsx", "pdf"):
            rows = map(format_row, records.iterator(chunk_size=1000))
            return export(request.GET["export"], headers, rows, policy.institution + " · Attendance")
    page = Paginator(records, 50).get_page(request.GET.get("page"))
    if headers:
        page.object_list = list(map(format_row, page.object_list))
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "reports.html", dict(form=form, headers=headers, threshold=policy.shortage,
        rows=page, params=params.urlencode()))

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.contrib.auth.decorators import login_required

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from students.models import StudentProfile
from .models import ReportCard


@login_required
def DownloadReportCardPDF(request, student_id):
    student = get_object_or_404(
        StudentProfile,
        id=student_id
    )

    # Admin qofatu report card barataa kamiyyuu ilaaluu danda'a.
    is_admin = (
        request.user.is_superuser
        or getattr(request.user, "role", None) == "ADMIN"
    )

    # Barataan report card isaa qofa ilaaluu danda'a.
    if not is_admin and student.user_id != request.user.id:
        return HttpResponse("Access denied", status=403)

    # Bu'aan barsiisaan/Admin mirkaneesse qofa mul'ata.
    report = ReportCard.objects.filter(
        student=student.user,
        approved=True
    ).order_by("-created_at").first()

    if report is None:
        return HttpResponse(
            "Approved report card not found",
            status=404
        )

    response = HttpResponse(
        content_type="application/pdf"
    )
    response["Content-Disposition"] = (
        f'attachment; filename="report_card_{student_id}.pdf"'
    )

    pdf = canvas.Canvas(
        response,
        pagesize=A4
    )

    width, height = A4

    # Header
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawCentredString(
        width / 2,
        height - 70,
        "Oro Smart Exam School"
    )

    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawCentredString(
        width / 2,
        height - 110,
        "Student Report Card"
    )

    # Student Information
    pdf.setFont("Helvetica", 12)
    y = height - 170

    pdf.drawString(
        70,
        y,
        f"Student ID: {student.student_id}"
    )
    pdf.drawString(
        70,
        y - 25,
        f"Student Name: {student.user.get_full_name()}"
    )
    pdf.drawString(
        70,
        y - 50,
        f"Class: {student.classroom}"
    )
    pdf.drawString(
        70,
        y - 75,
        f"Academic Year: {report.academic_year}"
    )

    # Report Result
    y -= 140

    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(70, y, "Total Mark")
    pdf.drawString(220, y, "Average")
    pdf.drawString(350, y, "Grade")

    pdf.setFont("Helvetica", 12)
    pdf.drawString(70, y - 30, str(report.total_mark))
    pdf.drawString(220, y - 30, str(report.average))
    pdf.drawString(350, y - 30, report.grade)

    pdf.drawString(
        70,
        y - 80,
        f"Status: {report.status}"
    )
    pdf.drawString(
        70,
        y - 120,
        f"Teacher Comment: {report.teacher_comment}"
    )
    pdf.drawString(
        70,
        y - 150,
        f"Principal Comment: {report.principal_comment}"
    )
    pdf.drawString(
        70,
        y - 200,
        "Generated successfully."
    )

    pdf.showPage()
    pdf.save()

    return response

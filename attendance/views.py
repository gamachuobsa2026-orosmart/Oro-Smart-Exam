from datetime import date
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from rest_framework.views import APIView
from rest_framework.response import Response
from accounts.permissions import IsAdmin, IsTeacher, IsStudent
from students.models import StudentProfile
from school.models import ClassRoom
from teachers.models import TeacherAssignment
from .models import Attendance
from .serializers import AttendanceSerializer


def _teacher_profile(request):
    if not hasattr(request.user, "teacher_profile"):
        raise PermissionDenied("Teacher profile hin argamne.")
    return request.user.teacher_profile


class TeacherAttendanceView(APIView):
    permission_classes = [IsTeacher]
    def get(self, request):
        return Response(AttendanceSerializer(Attendance.objects.filter(marked_by=request.user), many=True).data)
    def post(self, request):
        serializer = AttendanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        obj = serializer.save(marked_by=request.user)
        return Response(AttendanceSerializer(obj).data, status=201)


class StudentAttendanceView(APIView):
    permission_classes = [IsStudent]
    def get(self, request):
        return Response(AttendanceSerializer(Attendance.objects.filter(student=request.user), many=True).data)


class AdminAttendanceView(APIView):
    permission_classes = [IsAdmin]
    def get(self, request):
        return Response(AttendanceSerializer(Attendance.objects.all(), many=True).data)


@login_required
def attendance_home(request):
    today = timezone.localdate()
    is_teacher = hasattr(request.user, "teacher_profile")
    if is_teacher:
        teacher = request.user.teacher_profile
        assignments = TeacherAssignment.objects.filter(teacher=teacher, is_active=True).select_related("classroom", "subject")
        classrooms = {a.classroom_id: a.classroom for a in assignments}
        records = Attendance.objects.filter(marked_by=request.user, date=today).select_related("student", "classroom")
    else:
        classrooms = {}
        records = Attendance.objects.filter(date=today).select_related("student", "classroom")
    return render(request, "attendance/attendance_home.html", {"records": records, "today": today, "is_teacher": is_teacher, "classrooms": classrooms})


@login_required
def mark_attendance(request):
    teacher = _teacher_profile(request)
    assignments = TeacherAssignment.objects.filter(teacher=teacher, is_active=True).select_related("classroom", "subject")
    classroom_id = request.GET.get("classroom") or request.POST.get("classroom")
    selected = None
    students = StudentProfile.objects.none()
    if classroom_id:
        selected = get_object_or_404(ClassRoom, id=classroom_id)
        if not assignments.filter(classroom_id=selected.id).exists():
            raise PermissionDenied("Ati kutaa kana irratti attendance galchuu hin dandeessu.")
        students = StudentProfile.objects.filter(classroom=selected, is_active=True).select_related("user").order_by("user__first_name", "user__last_name", "student_id")
    if request.method == "POST" and selected:
        day = request.POST.get("date") or str(timezone.localdate())
        for student in students:
            status = request.POST.get(f"status_{student.user_id}", "PRESENT")
            Attendance.objects.update_or_create(student=student.user, date=day, defaults={"classroom": selected, "status": status, "marked_by": request.user})
        messages.success(request, "Attendance saved successfully.")
        return redirect(f"/attendance/mark/?classroom={selected.id}")
    return render(request, "attendance/mark_attendance.html", {"assignments": assignments, "students": students, "selected": selected, "today": timezone.localdate()})


@login_required
def attendance_report(request):
    if hasattr(request.user, "teacher_profile"):
        records = Attendance.objects.filter(marked_by=request.user)
    elif getattr(request.user, "role", "") == "ADMIN" or request.user.is_superuser:
        records = Attendance.objects.all()
    elif getattr(request.user, "role", "") == "STUDENT":
        records = Attendance.objects.filter(student=request.user)
    else:
        raise PermissionDenied
    return render(request, "attendance/report.html", {"records": records.select_related("student", "classroom")[:1000]})


@login_required
def attendance_pdf(request):
    if hasattr(request.user, "teacher_profile"):
        records = Attendance.objects.filter(marked_by=request.user).select_related("student", "classroom")
    elif getattr(request.user, "role", "") == "ADMIN" or request.user.is_superuser:
        records = Attendance.objects.all().select_related("student", "classroom")
    else:
        records = Attendance.objects.filter(student=request.user).select_related("student", "classroom")
    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="Attendance_Report.pdf"'
    pdf = canvas.Canvas(response, pagesize=A4)
    y = 800
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(50, y, "Attendance Report")
    y -= 30
    pdf.setFont("Helvetica", 9)
    for r in records[:70]:
        line = f"{r.date} | {r.student.username} | {r.classroom} | {r.status}"
        pdf.drawString(40, y, line[:110])
        y -= 14
        if y < 40:
            pdf.showPage(); y = 800
    pdf.save()
    return response


@login_required
def delete_attendance(request, pk):
    record = get_object_or_404(Attendance, id=pk)
    allowed = request.user.is_superuser or getattr(request.user, "role", "") == "ADMIN" or record.marked_by_id == request.user.id
    if not allowed:
        raise PermissionDenied
    if request.method == "POST":
        record.delete()
        messages.success(request, "Attendance record deleted.")
    return redirect("attendance-report")

@login_required
def edit_attendance(request, pk):
    record = get_object_or_404(Attendance, id=pk)
    allowed = request.user.is_superuser or getattr(request.user, "role", "") == "ADMIN" or record.marked_by_id == request.user.id
    if not allowed:
        raise PermissionDenied
    if request.method == "POST":
        record.status = request.POST.get("status", record.status)
        record.date = request.POST.get("date", record.date)
        record.save(update_fields=["status", "date"])
        messages.success(request, "Attendance updated.")
        return redirect("attendance-report")
    return render(request, "attendance/edit_attendance.html", {"record": record})

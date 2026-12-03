from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied as DRFPermissionDenied

from accounts.permissions import IsAdmin, IsTeacher, IsStudent
from students.models import StudentProfile
from school.models import School, ClassRoom
from teachers.models import TeacherAssignment
from .models import Attendance
from .serializers import AttendanceSerializer


def _role(user):
    return getattr(user, "role", None)


def _approved_school(school_id):
    return School.objects.filter(
        pk=school_id,
        approval_status="APPROVED",
    ).first()


def _school_admin_school(request):
    user = request.user

    if _role(user) != "SCHOOL_ADMIN" or not user.school_id:
        raise PermissionDenied

    school = _approved_school(user.school_id)

    if not school:
        raise PermissionDenied("School is not approved.")

    return school


def _teacher_profile(request):
    user = request.user

    if _role(user) != "TEACHER" or not user.is_active:
        raise PermissionDenied

    try:
        teacher = user.teacher_profile
    except Exception:
        raise PermissionDenied("Teacher profile not found.")

    if not teacher.is_active or not teacher.school_id:
        raise PermissionDenied

    if not _approved_school(teacher.school_id):
        raise PermissionDenied("School is not approved.")

    if user.school_id and user.school_id != teacher.school_id:
        raise PermissionDenied

    return teacher


def _teacher_assignments(teacher):
    return TeacherAssignment.objects.filter(
        teacher=teacher,
        is_active=True,
        classroom__school_id=teacher.school_id,
        classroom__school__approval_status="APPROVED",
    )


def _teacher_records(user):
    request_teacher = _teacher_profile_for_user(user)

    return Attendance.objects.filter(
        marked_by=user,
        classroom_id__in=_teacher_assignments(
            request_teacher
        ).values("classroom_id"),
        classroom__school_id=request_teacher.school_id,
        classroom__school__approval_status="APPROVED",
    )


def _teacher_profile_for_user(user):
    if _role(user) != "TEACHER" or not user.is_active:
        raise PermissionDenied

    try:
        teacher = user.teacher_profile
    except Exception:
        raise PermissionDenied

    if (
        not teacher.is_active
        or not teacher.school_id
        or not _approved_school(teacher.school_id)
        or (
            user.school_id
            and user.school_id != teacher.school_id
        )
    ):
        raise PermissionDenied

    return teacher


def _school_records(school):
    return Attendance.objects.filter(
        classroom__school_id=school.id,
        classroom__school__approval_status="APPROVED",
    )


def _attendance_records_for_user(request):
    user = request.user
    role = _role(user)

    if role == "SUPERADMIN":
        raise PermissionDenied

    if role == "ADMIN":
        return Attendance.objects.filter(
            classroom__school__approval_status="APPROVED"
        )

    if role == "SCHOOL_ADMIN":
        return _school_records(_school_admin_school(request))

    if role == "TEACHER":
        return _teacher_records(user)

    if role == "STUDENT":
        if not StudentProfile.objects.filter(
            user=user,
            is_active=True,
            user__is_active=True,
        ).exists():
            raise PermissionDenied

        return Attendance.objects.filter(
            student=user,
            classroom__school__approval_status="APPROVED",
        )

    raise PermissionDenied


def _can_manage_record(request, record):
    user = request.user
    role = _role(user)

    if role == "SCHOOL_ADMIN":
        school = _school_admin_school(request)
        return record.classroom.school_id == school.id

    if role == "TEACHER":
        teacher = _teacher_profile(request)

        return (
            record.marked_by_id == user.id
            and record.classroom.school_id == teacher.school_id
            and _teacher_assignments(teacher).filter(
                classroom_id=record.classroom_id
            ).exists()
        )

    return False


def _validate_date(value):
    parsed = parse_date(value)

    if not parsed:
        raise ValueError("Invalid date.")

    if parsed > timezone.localdate():
        raise ValueError("Future dates are not allowed.")

    return parsed


class TeacherAttendanceView(APIView):
    permission_classes = [IsTeacher]

    def get(self, request):
        records = _teacher_records(request.user).select_related(
            "student", "classroom", "marked_by"
        )

        return Response(
            AttendanceSerializer(records, many=True).data
        )

    def post(self, request):
        teacher = _teacher_profile(request)

        serializer = AttendanceSerializer(
            data=request.data,
            context={
                "request": request,
                "teacher": teacher,
            },
        )

        serializer.is_valid(raise_exception=True)

        record = serializer.save(marked_by=request.user)

        return Response(
            AttendanceSerializer(record).data,
            status=201,
        )


class StudentAttendanceView(APIView):
    permission_classes = [IsStudent]

    def get(self, request):
        if not StudentProfile.objects.filter(
            user=request.user,
            is_active=True,
        ).exists():
            raise DRFPermissionDenied(
                "Student profile not found."
            )

        profile = StudentProfile.objects.filter(
            user=request.user,
            is_active=True,
            user__is_active=True,
            user__role="STUDENT",
        ).select_related("school", "classroom").first()

        if (
            not profile
            or not profile.school_id
            or not profile.classroom_id
            or profile.classroom.school_id != profile.school_id
            or profile.school.approval_status != "APPROVED"
        ):
            raise DRFPermissionDenied(
                "Student school or classroom information is invalid."
            )

        records = Attendance.objects.filter(
            student=request.user,
            classroom=profile.classroom,
            classroom__school_id=profile.school_id,
            classroom__school__approval_status="APPROVED",
        ).select_related("student", "classroom")

        return Response(
            AttendanceSerializer(records, many=True).data
        )


class AdminAttendanceView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        records = Attendance.objects.filter(
            classroom__school__approval_status="APPROVED"
        ).select_related("student", "classroom", "marked_by")

        return Response(
            AttendanceSerializer(records, many=True).data
        )


@login_required
def attendance_home(request):
    records = _attendance_records_for_user(request)

    today = timezone.localdate()

    records = records.filter(
        date=today
    ).select_related("student", "classroom")

    role = _role(request.user)

    return render(
        request,
        "attendance/attendance_home.html",
        {
            "records": records,
            "today": today,
            "is_teacher": role == "TEACHER",
            "can_mark_attendance": role == "TEACHER",
            "can_manage_attendance": role == "SCHOOL_ADMIN",
            "can_view_report": True,
        },
    )


@login_required
def mark_attendance(request):
    teacher = _teacher_profile(request)

    assignments = _teacher_assignments(
        teacher
    ).select_related("classroom", "subject")

    classroom_id = (
        request.GET.get("classroom")
        or request.POST.get("classroom")
    )

    selected = None
    students = StudentProfile.objects.none()

    if classroom_id:
        selected = get_object_or_404(
            ClassRoom.objects.filter(
                school_id=teacher.school_id,
                school__approval_status="APPROVED",
            ),
            pk=classroom_id,
        )

        if not assignments.filter(
            classroom_id=selected.id
        ).exists():
            raise PermissionDenied(
                "You are not assigned to this classroom."
            )

        students = StudentProfile.objects.filter(
            classroom=selected,
            school_id=teacher.school_id,
            is_active=True,
            user__is_active=True,
            user__role="STUDENT",
        ).select_related("user").order_by(
            "user__first_name",
            "user__last_name",
        )

    if request.method == "POST":
        if not selected:
            raise PermissionDenied

        try:
            day = _validate_date(
                request.POST.get("date", "")
            )

            updates = []

            valid_statuses = dict(
                Attendance.STATUS_CHOICES
            )

            for student in students:
                field_name = f"status_{student.user_id}"

                if field_name not in request.POST:
                    raise ValueError(
                        "Attendance status is missing for a student."
                    )

                status = request.POST.get(field_name)

                if status not in valid_statuses:
                    raise ValueError(
                        "Invalid attendance status."
                    )

                updates.append((student, status))

            with transaction.atomic():
                for student, status in updates:
                    existing = Attendance.objects.select_for_update().filter(
                        student=student.user,
                        date=day,
                    ).first()

                    if existing:
                        if existing.marked_by_id != request.user.id:
                            raise ValueError(
                                "This student's attendance was already "
                                "recorded by another teacher."
                            )

                        existing.classroom = selected
                        existing.status = status
                        existing.save(
                            update_fields=["classroom", "status"]
                        )
                    else:
                        Attendance.objects.create(
                            student=student.user,
                            classroom=selected,
                            date=day,
                            status=status,
                            marked_by=request.user,
                        )

        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect(
                f"/attendance/mark/?classroom={selected.id}"
            )

        except IntegrityError:
            messages.error(
                request,
                "Attendance could not be saved because of a duplicate record.",
            )
            return redirect(
                f"/attendance/mark/?classroom={selected.id}"
            )

        messages.success(
            request,
            "Attendance saved successfully.",
        )

        return redirect(
            f"/attendance/mark/?classroom={selected.id}"
        )

    return render(
        request,
        "attendance/mark_attendance.html",
        {
            "assignments": assignments,
            "students": students,
            "selected": selected,
            "today": timezone.localdate(),
        },
    )


@login_required
def attendance_report(request):
    records = _attendance_records_for_user(
        request
    ).select_related(
        "student",
        "classroom",
        "marked_by",
    ).order_by("-date")[:1000]

    rows = []

    for record in records:
        allowed = _can_manage_record(
            request,
            record,
        )

        rows.append({
            "record": record,
            "can_edit": allowed,
            "can_delete": allowed,
        })

    return render(
        request,
        "attendance/report.html",
        {
            "records": records,
            "rows": rows,
        },
    )


@login_required
def attendance_pdf(request):
    records = _attendance_records_for_user(
        request
    ).select_related(
        "student",
        "classroom",
    ).order_by("-date")[:1000]

    response = HttpResponse(
        content_type="application/pdf"
    )

    response["Content-Disposition"] = (
        'attachment; filename="Attendance_Report.pdf"'
    )

    pdf = canvas.Canvas(response, pagesize=A4)

    width, height = A4
    y = height - 45

    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawString(40, y, "Attendance Report")

    y -= 30

    pdf.setFont("Helvetica", 9)

    for record in records:
        line = (
            f"{record.date} | "
            f"{record.student.username} | "
            f"{record.classroom} | "
            f"{record.status}"
        )

        pdf.drawString(35, y, line[:120])

        y -= 15

        if y < 40:
            pdf.showPage()
            y = height - 40
            pdf.setFont("Helvetica", 9)

    pdf.save()

    return response


@login_required
def delete_attendance(request, pk):
    if request.method != "POST":
        raise PermissionDenied

    records = _attendance_records_for_user(request)

    record = get_object_or_404(
        records,
        pk=pk,
    )

    if not _can_manage_record(request, record):
        raise PermissionDenied

    record.delete()

    messages.success(
        request,
        "Attendance record deleted.",
    )

    return redirect("attendance-report")


@login_required
def edit_attendance(request, pk):
    records = _attendance_records_for_user(request)

    record = get_object_or_404(
        records,
        pk=pk,
    )

    if not _can_manage_record(request, record):
        raise PermissionDenied

    if request.method == "POST":
        try:
            day = _validate_date(
                request.POST.get("date", "")
            )

            status = request.POST.get("status")

            if status not in dict(
                Attendance.STATUS_CHOICES
            ):
                raise ValueError(
                    "Invalid attendance status."
                )

            duplicate = Attendance.objects.filter(
                student=record.student,
                date=day,
            ).exclude(pk=record.pk).exists()

            if duplicate:
                raise ValueError(
                    "This student already has attendance for that date."
                )

            record.date = day
            record.status = status

            record.save(
                update_fields=["date", "status"]
            )

        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect(
                "attendance-edit",
                pk=record.pk,
            )

        messages.success(
            request,
            "Attendance updated successfully.",
        )

        return redirect("attendance-report")

    return render(
        request,
        "attendance/edit_attendance.html",
        {
            "record": record,
        },
    )

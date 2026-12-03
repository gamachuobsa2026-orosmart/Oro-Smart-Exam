from django.shortcuts import render, redirect
from django.http import HttpResponseForbidden
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Q
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import BasePermission, IsAuthenticated

from accounts.models import User, RegistrationApplication
from students.models import StudentProfile
from teachers.models import Teacher, TeacherAssignment
from exams.models import Exam, ExamResult
from reports.models import ReportCard
from professional.models import LessonPlan
from results.models import StudentResult, MarkList
from school.models import ClassRoom, School, AcademicYear


# ============================================================
# ROLE AND DATA ACCESS HELPERS
# ============================================================

def get_approved_school(user):
    if not user.school_id:
        return None

    return School.objects.filter(
        pk=user.school_id,
        approval_status="APPROVED"
    ).first()


def get_teacher_scope(user):
    try:
        teacher = Teacher.objects.select_related(
            "school", "user"
        ).get(user=user, is_active=True)
    except Teacher.DoesNotExist:
        return None, TeacherAssignment.objects.none()

    if not teacher.school_id:
        return None, TeacherAssignment.objects.none()

    school = School.objects.filter(
        pk=teacher.school_id,
        approval_status="APPROVED"
    ).first()

    if not school:
        return None, TeacherAssignment.objects.none()

    assignments = TeacherAssignment.objects.filter(
        teacher=teacher,
        is_active=True,
        classroom__school_id=school.id,
        subject__school_id=school.id,
    ).select_related(
        "classroom", "subject", "teacher"
    )

    return teacher, assignments


def get_teacher_marklists_count(teacher, assignments):
    assignment_pairs = assignments.values_list(
        "classroom_id", "subject_id"
    ).distinct()

    marklist_filter = Q()
    has_assignments = False

    for classroom_id, subject_id in assignment_pairs:
        marklist_filter |= Q(
            classroom_id=classroom_id,
            subject_id=subject_id,
        )
        has_assignments = True

    if not has_assignments:
        return 0

    return (
        MarkList.objects.filter(
            marklist_filter,
            submitted=True,
            classroom__school_id=teacher.school_id,
            subject__school_id=teacher.school_id,
        )
        .values(
            "classroom_id",
            "subject_id",
            "academic_year_id",
            "semester",
        )
        .distinct()
        .count()
    )


def get_student_scope(user):
    try:
        student = StudentProfile.objects.select_related(
            "classroom", "school", "user"
        ).get(user=user)
    except StudentProfile.DoesNotExist:
        return None

    if not student.school_id or not student.classroom_id:
        return None

    if student.classroom.school_id != student.school_id:
        return None

    if not School.objects.filter(
        pk=student.school_id,
        approval_status="APPROVED"
    ).exists():
        return None

    return student



def get_student_exams(student):
    if not student or not student.classroom_id:
        return Exam.objects.none()

    return Exam.objects.filter(
        classroom_id=student.classroom_id,
        classroom__school_id=student.school_id,
        subject__school_id=student.school_id,
        is_published=True,
    ).select_related(
        "subject", "classroom", "academic_year"
    ).order_by("-created_at")



def get_student_reports(student):
    return ReportCard.objects.filter(
        student_id=student.user_id,
        approved=True,
        academic_year__school_id=student.school_id,
    ).order_by("-id")


def get_student_completed_exams(student):
    return ExamResult.objects.filter(
        student_id=student.user_id,
        result_status="APPROVED",
        exam__classroom_id=student.classroom_id,
        exam__classroom__school_id=student.school_id,
        exam__subject__school_id=student.school_id,
    ).count()


def get_teacher_exams(teacher, assignments):
    if not teacher or not teacher.school_id:
        return Exam.objects.none()

    return Exam.objects.filter(
        assignment__in=assignments,
        assignment__is_active=True,
        classroom__school_id=teacher.school_id,
        subject__school_id=teacher.school_id,
    ).select_related(
        "assignment",
        "assignment__teacher",
        "assignment__subject",
        "assignment__classroom",
        "subject",
        "classroom",
        "academic_year",
    ).prefetch_related(
        "questions"
    ).order_by("-created_at").distinct()


# ============================================================
# API ROLE PERMISSIONS
# ============================================================

class DashboardRolePermission(BasePermission):
    role = None

    def has_permission(self, request, view):
        user = request.user

        if not user or not user.is_authenticated or not user.is_active:
            return False

        if self.role == "SUPERADMIN":
            return user.is_superuser and user.role == "SUPERADMIN"

        if self.role == "ADMIN":
            return user.is_superuser and user.role == "ADMIN"

        if self.role == "SCHOOL_ADMIN":
            return (
                not user.is_superuser
                and user.role == "SCHOOL_ADMIN"
                and get_approved_school(user) is not None
            )

        if self.role == "TEACHER":
            if user.role != "TEACHER" or user.is_superuser:
                return False

            teacher, assignments = get_teacher_scope(user)
            return teacher is not None

        if self.role == "STUDENT":
            if user.role != "STUDENT" or user.is_superuser:
                return False

            return get_student_scope(user) is not None

        return False


class IsSuperadminDashboard(DashboardRolePermission):
    role = "SUPERADMIN"


class IsAdminDashboard(DashboardRolePermission):
    role = "ADMIN"


class IsSchoolAdminDashboard(DashboardRolePermission):
    role = "SCHOOL_ADMIN"


class IsTeacherDashboard(DashboardRolePermission):
    role = "TEACHER"


class IsStudentDashboard(DashboardRolePermission):
    role = "STUDENT"


# ============================================================
# SUPERADMIN HTML DASHBOARD
# ============================================================

@login_required(login_url="web-login")
def superadmin_dashboard(request):
    if not (
        request.user.is_active
        and request.user.is_superuser
        and request.user.role == "SUPERADMIN"
    ):
        return HttpResponseForbidden("Superadmin access only.")

    context = get_superadmin_statistics()
    return render(
        request,
        "dashboard/superadmin_dashboard.html",
        context
    )


def get_superadmin_statistics():
    return {
        "total_users": User.objects.count(),
        "total_schools": School.objects.count(),
        "pending_schools": School.objects.filter(
            approval_status="PENDING"
        ).count(),
        "approved_schools": School.objects.filter(
            approval_status="APPROVED"
        ).count(),
        "rejected_schools": School.objects.filter(
            approval_status="REJECTED"
        ).count(),
        "total_admins": User.objects.filter(
            role="ADMIN",
            is_superuser=True
        ).count(),
        "total_school_admins": User.objects.filter(
            role="SCHOOL_ADMIN",
            is_superuser=False,
        ).count(),
        "total_teachers": Teacher.objects.count(),
        "total_students": StudentProfile.objects.count(),
        "pending_school_list": School.objects.filter(
            approval_status="PENDING"
        ).order_by("-created_at")[:10],
    }


# ============================================================
# ADMIN STATISTICS
# ============================================================

def get_admin_statistics():
    results = StudentResult.objects.all()

    total_results = results.count()
    average_mark = results.aggregate(
        value=Avg("total")
    )["value"] or 0

    passed = results.filter(total__gte=50).count()
    failed = results.filter(total__lt=50).count()

    if total_results:
        pass_rate = round((passed / total_results) * 100, 2)
        fail_rate = round((failed / total_results) * 100, 2)
    else:
        pass_rate = 0
        fail_rate = 0

    top_students = (
        StudentResult.objects
        .select_related("student", "student__user")
        .order_by("-total")[:10]
    )

    return {
        "total_students": StudentProfile.objects.count(),
        "total_teachers": Teacher.objects.count(),
        "total_classes": ClassRoom.objects.count(),
        "total_exams": Exam.objects.count(),
        "total_results": total_results,
        "average_mark": round(average_mark, 2),
        "pass_rate": pass_rate,
        "fail_rate": fail_rate,
        "top_students": top_students,
        "recent_logs": [],
        "school": None,
        "academic_year": AcademicYear.objects.filter(
            is_active=True
        ).order_by("-id").first(),
    }


@login_required(login_url="web-login")
def admin_dashboard(request):
    if not (
        request.user.is_active
        and request.user.is_superuser
        and request.user.role == "ADMIN"
    ):
        return HttpResponseForbidden("Admin access only.")

    return render(
        request,
        "dashboard/admin_dashboard.html",
        get_admin_statistics()
    )


# ============================================================
# SCHOOL ADMIN STATISTICS
# ============================================================

def get_school_admin_statistics(user):
    school = get_approved_school(user)

    if not school:
        return None

    pending_applications = RegistrationApplication.objects.filter(
        school=school,
        role__in=["TEACHER", "STUDENT"],
        status="PENDING",
        user__school=school,
        user__is_active=False,
    )

    return {
        "school": school,
        "pending_applications_count": pending_applications.count(),
        "total_teachers": Teacher.objects.filter(
            school=school
        ).count(),
        "total_students": StudentProfile.objects.filter(
            school=school
        ).count(),
        "total_classes": ClassRoom.objects.filter(
            school=school
        ).count(),
        "total_exams": Exam.objects.filter(
            classroom__school=school,
            subject__school=school,
        ).count(),
    }


# ============================================================
# MAIN HTML DASHBOARD CONTROLLER
# ============================================================

@login_required(login_url="web-login")
def home_dashboard(request):
    user = request.user

    if not user.is_active:
        return HttpResponseForbidden("Inactive account.")

    if user.role == "SUPERADMIN" and user.is_superuser:
        return redirect("superadmin-dashboard")

    if user.role == "ADMIN" and user.is_superuser:
        return redirect("admin-dashboard")

    if user.is_superuser:
        return HttpResponseForbidden("Role mismatch.")

    if user.role == "SCHOOL_ADMIN":
        context = get_school_admin_statistics(user)

        if not context:
            return HttpResponseForbidden(
                "Your account is not assigned to an approved school."
            )

        return render(
            request,
            "dashboard/school_admin_dashboard.html",
            context
        )

    if user.role == "TEACHER":
        teacher, assignments = get_teacher_scope(user)

        if not teacher:
            return HttpResponseForbidden(
                "Teacher profile or approved school not found."
            )

        exams = get_teacher_exams(teacher, assignments)

        classrooms = ClassRoom.objects.filter(
            id__in=assignments.values_list(
                "classroom_id", flat=True
            ),
            school_id=teacher.school_id,
        ).distinct()

        students_count = StudentProfile.objects.filter(
            classroom__in=classrooms,
            school_id=teacher.school_id,
            classroom__school_id=teacher.school_id,
        ).distinct().count()

        context = {
            "my_students": students_count,
            "my_exams": exams.count(),
            "marklists": get_teacher_marklists_count(teacher, assignments),
            "exams": exams[:20],
        }

        return render(
            request,
            "dashboard/teacher_dashboard.html",
            context
        )

    if user.role == "STUDENT":
        student = get_student_scope(user)

        if not student:
            return HttpResponseForbidden(
                "Student profile or approved classroom not found."
            )

        exams = get_student_exams(student)

        reports = get_student_reports(student)

        latest_report = reports.first()

        context = {
            "available_exams": exams.count(),
            "completed_exams": get_student_completed_exams(student),
            "average": (
                latest_report.average if latest_report else 0
            ),
            "rank": (
                latest_report.rank if latest_report else "-"
            ),
            "exams": exams,
        }

        return render(
            request,
            "dashboard/student_dashboard.html",
            context
        )

    return redirect("web-login")


# ============================================================
# SUPERADMIN API
# ============================================================

class SuperadminDashboardView(APIView):
    permission_classes = [
        IsAuthenticated,
        IsSuperadminDashboard
    ]

    def get(self, request):
        data = get_superadmin_statistics()

        pending_schools = [
            {
                "id": school.id,
                "school_name": school.school_name,
                "city": school.city or "-",
                "country": school.country or "-",
                "approval_status": school.approval_status,
            }
            for school in data["pending_school_list"]
        ]

        data.pop("pending_school_list")

        return Response({
            "role": "SUPERADMIN",
            "statistics": data,
            "pending_schools": pending_schools,
        })


# ============================================================
# ADMIN API
# ============================================================

class AdminDashboardView(APIView):
    permission_classes = [
        IsAuthenticated,
        IsAdminDashboard
    ]

    def get(self, request):
        data = get_admin_statistics()

        top_students = [
            {
                "student_name": (
                    item.student.user.get_full_name()
                    or item.student.user.username
                ),
                "total": item.total,
            }
            for item in data["top_students"]
        ]

        data.pop("top_students")
        data.pop("school")
        data.pop("academic_year")
        data.pop("recent_logs")

        return Response({
            "role": "ADMIN",
            "statistics": data,
            "top_students": top_students,
        })


# ============================================================
# SCHOOL ADMIN API
# ============================================================

class SchoolAdminDashboardView(APIView):
    permission_classes = [
        IsAuthenticated,
        IsSchoolAdminDashboard
    ]

    def get(self, request):
        data = get_school_admin_statistics(request.user)

        if not data:
            return Response(
                {"detail": "Approved school not found."},
                status=403
            )

        school = data.pop("school")

        return Response({
            "role": "SCHOOL_ADMIN",
            "school": {
                "id": school.id,
                "school_name": school.school_name,
                "approval_status": school.approval_status,
            },
            "statistics": data,
        })


# ============================================================
# TEACHER API
# ============================================================

class TeacherDashboardView(APIView):
    permission_classes = [
        IsAuthenticated,
        IsTeacherDashboard
    ]

    def get(self, request):
        teacher, assignments = get_teacher_scope(request.user)

        if not teacher:
            return Response(
                {"detail": "Active teacher profile not found."},
                status=403
            )

        exams = get_teacher_exams(teacher, assignments)

        classrooms = ClassRoom.objects.filter(
            id__in=assignments.values_list(
                "classroom_id", flat=True
            ),
            school_id=teacher.school_id,
        ).distinct()

        students_count = StudentProfile.objects.filter(
            classroom__in=classrooms,
            school_id=teacher.school_id,
            classroom__school_id=teacher.school_id,
        ).distinct().count()

        lesson_plans = LessonPlan.objects.filter(
            teacher=request.user
        ).count()

        return Response({
            "role": "TEACHER",
            "statistics": {
                "my_exams": exams.count(),
                "my_students": students_count,
                "marklists": get_teacher_marklists_count(teacher, assignments),
                "my_lesson_plans": lesson_plans,
            },
        })


# ============================================================
# STUDENT API
# ============================================================

class StudentDashboardView(APIView):
    permission_classes = [
        IsAuthenticated,
        IsStudentDashboard
    ]

    def get(self, request):
        student = get_student_scope(request.user)

        if not student:
            return Response(
                {"detail": "Student profile not found."},
                status=404
            )

        exams = get_student_exams(student)

        reports = get_student_reports(student)

        latest_report = reports.first()

        available_exams = [
            {
                "id": exam.id,
                "title": exam.title,
                "subject": str(exam.subject),
                "start_time": (
                    exam.start_time.isoformat()
                    if exam.start_time else None
                ),
            }
            for exam in exams
        ]

        return Response({
            "role": "STUDENT",
            "statistics": {
                "available_exams": exams.count(),
                "completed_exams": get_student_completed_exams(student),
                "my_results": reports.count(),
                "average": (
                    latest_report.average if latest_report else 0
                ),
                "rank": (
                    latest_report.rank if latest_report else "-"
                ),
            },
            "exams": available_exams,
        })

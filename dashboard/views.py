from django.shortcuts import render, redirect
from django.http import HttpResponseForbidden
from django.contrib.auth.decorators import login_required
from accounts.decorators import admin_required

from rest_framework.views import APIView
from rest_framework.response import Response

from accounts.permissions import (
    IsAdmin,
    IsTeacher,
    IsStudent,
)

from accounts.models import User
from students.models import StudentProfile
from teachers.models import Teacher
from exams.models import Exam
from reports.models import ReportCard
from professional.models import LessonPlan, CPD
from results.models import StudentResult
from school.models import ClassRoom, School, AcademicYear


# ============================================================
# ADMIN HTML DASHBOARD
# ============================================================

@admin_required
def admin_dashboard(request):

    total_students = StudentProfile.objects.count()
    total_teachers = Teacher.objects.count()
    total_classes = ClassRoom.objects.count()
    total_exams = Exam.objects.count()
    total_results = StudentResult.objects.count()

    school = School.objects.first()

    academic_year = (
        AcademicYear.objects
        .filter(is_active=True)
        .first()
    )

    context = {
        "total_students": total_students,
        "total_teachers": total_teachers,
        "total_classes": total_classes,
        "total_exams": total_exams,
        "total_results": total_results,

        "average_mark": 0,
        "pass_rate": 0,
        "fail_rate": 0,

        "top_students": (
            StudentResult.objects
            .order_by("-total")[:10]
        ),

        "recent_logs": [],

        "school": school,
        "academic_year": academic_year,
    }

    return render(
        request,
        "dashboard/admin_dashboard.html",
        context
    )


# ============================================================
# MAIN DASHBOARD CONTROLLER
# ============================================================

@login_required(login_url="web-login")
def home_dashboard(request):

    user = request.user

    # ========================================================
    # ADMIN
    # ========================================================

    if user.is_superuser or user.role == "ADMIN":
        return admin_dashboard(request)

    # ========================================================
    # TEACHER
    # ========================================================

    elif user.role == "SCHOOL_ADMIN":

        school = School.objects.filter(
            pk=user.school_id,
            approval_status="APPROVED"
        ).first()

        if not school:
            return HttpResponseForbidden(
                "Your account is not assigned to an approved school."
            )

        return render(
            request,
            "dashboard/school_admin_dashboard.html",
            {"school": school}
        )

    elif user.role == "TEACHER":

        try:
            teacher = user.teacher_profile

            # ------------------------------------------------
            # TEACHER'S EXAMS
            # ------------------------------------------------

            my_exams = (
                Exam.objects
                .filter(
                    assignment__teacher=teacher
                )
                .select_related(
                    "assignment",
                    "assignment__teacher",
                    "assignment__subject",
                    "assignment__classroom",
                    "subject",
                    "classroom",
                    "academic_year",
                )
                .prefetch_related("questions")
                .order_by("-created_at")
                .distinct()
            )

            # ------------------------------------------------
            # TEACHER'S CLASSROOMS
            #
            # Teacher.classrooms is ManyToMany.
            # Do NOT use:
            #
            # classroom__teacher=teacher
            #
            # ------------------------------------------------

            try:
                teacher_classrooms = teacher.classrooms.all()

                students_count = (
                    StudentProfile.objects
                    .filter(
                        classroom__in=teacher_classrooms
                    )
                    .distinct()
                    .count()
                )

            except AttributeError:
                # Fallback if classrooms relation is unavailable
                students_count = 0

            # ------------------------------------------------
            # MARKLIST COUNT
            #
            # Keep this as 0 until a dedicated submitted
            # marklist model/status is connected.
            # ------------------------------------------------

            marklists_count = 0

        except Teacher.DoesNotExist:

            students_count = 0
            my_exams = Exam.objects.none()
            marklists_count = 0

        except AttributeError:

            students_count = 0
            my_exams = Exam.objects.none()
            marklists_count = 0

        context = {
            "my_students": students_count,

            "my_exams": my_exams.count(),

            "marklists": marklists_count,

            # Full exam objects for the table
            "exams": my_exams[:20],
        }

        return render(
            request,
            "dashboard/teacher_dashboard.html",
            context
        )

    # ========================================================
    # STUDENT
    # ========================================================

    elif user.role == "STUDENT":

        try:
            student = user.student_profile

        except StudentProfile.DoesNotExist:
            return redirect("web-login")

        reports = (
            ReportCard.objects
            .filter(student=user)
            .order_by("-id")
        )

        latest_report = reports.first()

        context = {
            "available_exams": (
                Exam.objects
                .filter(
                    classroom=student.classroom,
                    is_published=True
                )
                .count()
            ),

            "completed_exams": reports.count(),

            "average": (
                latest_report.average
                if latest_report
                else 0
            ),

            "rank": (
                latest_report.rank
                if latest_report
                else "-"
            ),

            "exams": (
                Exam.objects
                .filter(
                    classroom=student.classroom,
                    is_published=True
                )
                .order_by("-created_at")
            ),
        }

        return render(
            request,
            "dashboard/student_dashboard.html",
            context
        )

    # ========================================================
    # UNKNOWN ROLE
    # ========================================================

    return redirect("web-login")


# ============================================================
# ADMIN API DASHBOARD
# ============================================================

class AdminDashboardView(APIView):

    permission_classes = [
        IsAdmin
    ]

    def get(self, request):

        return Response({
            "role": "ADMIN",

            "statistics": {
                "total_users": User.objects.count(),

                "total_students": (
                    StudentProfile.objects.count()
                ),

                "total_teachers": (
                    Teacher.objects.count()
                ),

                "total_exams": (
                    Exam.objects.count()
                ),

                "total_reports": (
                    ReportCard.objects.count()
                ),
            }
        })


# ============================================================
# TEACHER API DASHBOARD
# ============================================================

class TeacherDashboardView(APIView):

    permission_classes = [
        IsTeacher
    ]

    def get(self, request):

        try:
            teacher = Teacher.objects.get(
                user=request.user
            )

        except Teacher.DoesNotExist:

            return Response({
                "role": "TEACHER",

                "statistics": {
                    "my_exams": 0,
                    "my_students": 0,
                    "my_lesson_plans": 0,
                    "my_cpd": 0,
                }
            })

        # ----------------------------------------------------
        # Teacher exams
        # ----------------------------------------------------

        my_exams = (
            Exam.objects
            .filter(
                assignment__teacher=teacher
            )
            .distinct()
        )

        # ----------------------------------------------------
        # Teacher classrooms / students
        # ----------------------------------------------------

        try:
            teacher_classrooms = teacher.classrooms.all()

            my_students = (
                StudentProfile.objects
                .filter(
                    classroom__in=teacher_classrooms
                )
                .distinct()
                .count()
            )

        except AttributeError:
            my_students = 0

        # ----------------------------------------------------
        # Lesson plans
        # ----------------------------------------------------

        my_lesson_plans = (
            LessonPlan.objects
            .filter(
                teacher=request.user
            )
            .count()
        )

        # ----------------------------------------------------
        # CPD
        # ----------------------------------------------------

        my_cpd = (
            CPD.objects
            .filter(
                teacher=request.user
            )
            .count()
        )

        return Response({

            "role": "TEACHER",

            "statistics": {

                "my_exams": my_exams.count(),

                "my_students": my_students,

                "my_lesson_plans": my_lesson_plans,

                "my_cpd": my_cpd,
            }
        })


# ============================================================
# STUDENT API DASHBOARD
# ============================================================

class StudentDashboardView(APIView):
    permission_classes = [
        IsStudent
    ]

    def get(self, request):
        try:
            student = StudentProfile.objects.get(
                user=request.user
            )
        except StudentProfile.DoesNotExist:
            return Response(
                {"message": "Student profile not found"},
                status=404,
            )

        # Barataan qormaata kutaa isaa qofa argata.
        if student.classroom_id:
            available_exams = Exam.objects.filter(
                classroom_id=student.classroom_id,
                is_published=True,
            ).count()
        else:
            available_exams = 0

        return Response({
            "role": "STUDENT",
            "statistics": {
                "available_exams": available_exams,
                "my_results": ReportCard.objects.filter(
                    student=request.user
                ).count(),
            }
        })

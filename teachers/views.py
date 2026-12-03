from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, BasePermission, SAFE_METHODS


from .models import Teacher, TeacherAssignment

from .serializers import TeacherSerializer


from accounts.permissions import (
    IsAdmin,
    IsTeacher
)

from django.db import transaction, IntegrityError
from school.models import School, Department, ClassRoom, Subject
from django.shortcuts import render

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.contrib.auth.decorators import login_required
from accounts.decorators import admin_required

from django.contrib.auth import get_user_model

User = get_user_model()

from django.shortcuts import render, redirect, get_object_or_404


# =========================
# TEACHER PROFILE
# =========================

class TeacherProfileView(APIView):


    permission_classes = [

        IsTeacher

    ]


    def get(self, request):

        try:

            teacher = Teacher.objects.get(

                user=request.user

            )


            serializer = TeacherSerializer(

                teacher

            )


            return Response(

                serializer.data

            )


        except Teacher.DoesNotExist:


            return Response(

                {
                    "message":
                    "Teacher profile not found"
                },

                status=404

            )





# =========================
# ADMIN VIEW ALL TEACHERS
# =========================

class TeacherAdminReadOnlyPermission(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return (
            user
            and user.is_authenticated
            and user.is_active
            and getattr(user, "role", None) == "ADMIN"
            and request.method in SAFE_METHODS
        )


class TeacherListView(APIView):


    permission_classes = [TeacherAdminReadOnlyPermission]


    def get(self, request):

        teachers = Teacher.objects.all()


        serializer = TeacherSerializer(

            teachers,

            many=True

        )


        return Response(

            serializer.data

        )





# =========================
# ADMIN CREATE TEACHER PROFILE
# =========================

class CreateTeacherView(APIView):


    permission_classes = [

        IsAdmin

    ]


    def post(self, request):

        serializer = TeacherSerializer(

            data=request.data

        )


        if serializer.is_valid():

            serializer.save()


            return Response(

                serializer.data,

                status=201

            )


        return Response(

            serializer.errors,

            status=400

        )





# =========================
# TEACHER DASHBOARD INFO
# =========================

class TeacherDashboardView(APIView):


    permission_classes = [

        IsTeacher

    ]


    def get(self, request):

        return Response(

            {

                "message":
                "Teacher Dashboard",

                "features":[

                    "Create Exam",

                    "Manage Questions",

                    "View Students",

                    "View Results",

                    "Manage Lesson Plans"

                ]

            }

        )



@login_required
def teachers_page(request):
    user = request.user

    if not user.is_active:
        raise PermissionDenied

    role = getattr(user, "role", None)

    if role == "ADMIN":
        teachers = Teacher.objects.all()

    elif role == "SCHOOL_ADMIN":
        if not user.school_id:
            raise PermissionDenied

        school = School.objects.filter(
            pk=user.school_id,
            approval_status="APPROVED",
        ).first()

        if school is None:
            raise PermissionDenied

        teachers = Teacher.objects.filter(school=school)

    else:
        raise PermissionDenied

    teachers = teachers.select_related(
        "user", "department", "school"
    ).prefetch_related(
        "subjects", "classrooms"
    ).order_by("user__first_name")

    can_manage = role == "SCHOOL_ADMIN"

    return render(
        request,
        "teachers/teachers.html",
        {
            "teachers": teachers,
            "can_manage": can_manage,
        },
    )
@login_required
def create_teacher_page(request):
    user = request.user
    role = getattr(user, "role", None)

    if not user.is_active or role != "SCHOOL_ADMIN":
        raise PermissionDenied(
            "Only SCHOOL_ADMIN can create teachers."
        )

    if not user.school_id:
        raise PermissionDenied

    school = School.objects.filter(
        pk=user.school_id,
        approval_status="APPROVED",
    ).first()

    if school is None:
        raise PermissionDenied

    departments = Department.objects.filter(school=school).order_by("name")
    classrooms = ClassRoom.objects.filter(
        school=school, grade__isnull=False
    ).select_related("grade").order_by("grade__name", "name")
    subjects = Subject.objects.filter(school=school).order_by("name")

    context = {
        "departments": departments,
        "classrooms": classrooms,
        "subjects": subjects,
    }

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        first_name = request.POST.get("first_name", "").strip()
        last_name = request.POST.get("last_name", "").strip()
        password = request.POST.get("password", "")
        employee_id = request.POST.get("employee_id", "").strip()
        email = request.POST.get("email", "").strip()
        phone = request.POST.get("phone", "").strip()
        qualification = request.POST.get("qualification", "").strip()
        experience_value = request.POST.get("experience_years", "0").strip()
        department_id = request.POST.get("department", "").strip()

        def show_error(message):
            messages.error(request, message)
            return render(
                request, "teachers/create_teacher.html", context, status=400
            )

        if not username or not password or not employee_id:
            return show_error("Username, password and employee ID are required.")

        if User.objects.filter(username=username).exists():
            return show_error("Username already exists.")

        try:
            experience_years = int(experience_value or 0)
            if experience_years < 0:
                raise ValueError
        except ValueError:
            return show_error("Experience years must be a non-negative number.")

        department = None
        if department_id:
            department = departments.filter(pk=department_id).first()
            if department is None:
                return show_error("Selected department is not in this school.")

        classroom_ids = request.POST.getlist("assignment_classroom[]")
        subject_ids = request.POST.getlist("assignment_subject[]")

        if len(classroom_ids) != len(subject_ids):
            return show_error("Classroom and subject assignments do not match.")

        assignments = []
        for classroom_id, subject_id in zip(classroom_ids, subject_ids):
            if not classroom_id and not subject_id:
                continue
            if not classroom_id or not subject_id:
                return show_error("Select both classroom and subject.")

            classroom = classrooms.filter(pk=classroom_id).first()
            subject = subjects.filter(pk=subject_id).first()
            if classroom is None or subject is None:
                return show_error("Selected classroom or subject is not in this school.")

            assignments.append((classroom, subject))

        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    username=username,
                    first_name=first_name,
                    last_name=last_name,
                    email=email,
                    password=password,
                    role="TEACHER",
                    school=school,
                )

                teacher = Teacher.objects.create(
                    user=user,
                    school=school,
                    department=department,
                    employee_id=employee_id,
                    phone=phone,
                    qualification=qualification,
                    experience_years=experience_years,
                )

                for classroom, subject in assignments:
                    TeacherAssignment.objects.create(
                        teacher=teacher,
                        classroom=classroom,
                        subject=subject,
                    )
                    teacher.classrooms.add(classroom)
                    teacher.subjects.add(subject)

        except IntegrityError:
            return show_error(
                "Employee ID already exists in this school or the data conflicts."
            )

        messages.success(request, "Teacher created successfully.")
        return redirect("teachers-page")

    return render(request, "teachers/create_teacher.html", context)

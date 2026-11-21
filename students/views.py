import openpyxl

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import BasePermission

from school.models import School, ClassRoom
from teachers.models import Teacher

from .models import StudentProfile
from .utils.credentials import generate_student_password
from .serializers import StudentSerializer

from accounts.permissions import IsStudent, IsTeacher


User = get_user_model()


class StudentManagementPermission(BasePermission):
    """
    Global ADMIN: all schools.
    SCHOOL_ADMIN: approved assigned school only.
    """

    def has_permission(self, request, view):
        user = request.user

        if not user or not user.is_authenticated:
            return False

        if user.is_superuser or user.role == "ADMIN":
            return True

        if user.role == "SCHOOL_ADMIN" and user.school_id:
            return School.objects.filter(
                pk=user.school_id,
                approval_status="APPROVED",
            ).exists()

        return False


def get_management_school(request, school_id=None):
    user = request.user

    if user.is_superuser or user.role == "ADMIN":
        if not school_id:
            return None

        return get_object_or_404(
            School,
            pk=school_id,
            approval_status="APPROVED",
        )

    if user.role == "SCHOOL_ADMIN" and user.school_id:
        return get_object_or_404(
            School,
            pk=user.school_id,
            approval_status="APPROVED",
        )

    return None


class StudentListCreateView(APIView):
    permission_classes = [StudentManagementPermission]

    def get(self, request):
        students = StudentProfile.objects.select_related(
            "user",
            "school",
            "classroom",
        )

        if not (
            request.user.is_superuser
            or request.user.role == "ADMIN"
        ):
            students = students.filter(
                school_id=request.user.school_id
            )

        serializer = StudentSerializer(
            students,
            many=True,
        )

        return Response(serializer.data)

    def post(self, request):
        data = request.data

        school = get_management_school(
            request,
            data.get("school_id"),
        )

        if school is None:
            return Response(
                {"error": "Valid school is required."},
                status=400,
            )

        username = str(data.get("username", "")).strip()
        password = data.get("password", "")
        student_id = str(data.get("student_id", "")).strip()

        if not username or not password or not student_id:
            return Response(
                {
                    "error": (
                        "username, password and student_id "
                        "are required."
                    )
                },
                status=400,
            )

        if User.objects.filter(username=username).exists():
            return Response(
                {"error": "Username already exists."},
                status=400,
            )

        classroom_id = data.get("classroom")

        classroom = None

        if classroom_id:
            classroom = get_object_or_404(
                ClassRoom,
                pk=classroom_id,
                school=school,
                grade__school=school,
            )

        profile_data = {
            key: data.get(key)
            for key in [
                "student_id",
                "parent_name",
                "parent_phone",
                "parent_email",
                "emergency_contact",
                "address",
                "date_of_birth",
                "gender",
                "blood_group",
                "remark",
                "is_active",
            ]
            if key in data
        }

        profile_data["classroom"] = classroom.pk if classroom else None

        serializer = StudentSerializer(data=profile_data)

        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=400,
            )

        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    username=username,
                    password=password,
                    email=data.get("email", ""),
                    first_name=data.get("first_name", ""),
                    last_name=data.get("last_name", ""),
                    role="STUDENT",
                    school=school,
                )

                student = serializer.save(
                    user=user,
                    school=school,
                    classroom=classroom,
                )

        except IntegrityError:
            return Response(
                {
                    "error": (
                        "Student ID already exists in this school."
                    )
                },
                status=400,
            )

        return Response(
            StudentSerializer(student).data,
            status=201,
        )


class StudentProfileView(APIView):
    permission_classes = [IsStudent]

    def get(self, request):
        try:
            student = StudentProfile.objects.select_related(
                "user",
                "school",
                "classroom",
            ).get(
                user=request.user,
                school_id=request.user.school_id,
            )

        except StudentProfile.DoesNotExist:
            return Response(
                {"message": "Student profile not found."},
                status=404,
            )

        return Response(
            StudentSerializer(student).data
        )


class ClassRosterView(APIView):
    permission_classes = [IsTeacher]

    def get(self, request, classroom_id):
        try:
            teacher = Teacher.objects.get(
                user=request.user,
            )
        except Teacher.DoesNotExist:
            return Response(
                {"message": "Teacher profile not found."},
                status=404,
            )

        if (
            not teacher.school_id
            or teacher.school_id != request.user.school_id
        ):
            return Response(
                {"message": "Teacher school mismatch."},
                status=403,
            )

        classroom = get_object_or_404(
            ClassRoom,
            pk=classroom_id,
            school_id=teacher.school_id,
        )

        if not teacher.classrooms.filter(
            pk=classroom.pk,
            school_id=teacher.school_id,
        ).exists():
            return Response(
                {
                    "message": (
                        "You do not have access to this classroom."
                    )
                },
                status=403,
            )

        students = StudentProfile.objects.filter(
            school_id=teacher.school_id,
            classroom=classroom,
        ).select_related(
            "user",
            "classroom",
        )

        return Response(
            StudentSerializer(
                students,
                many=True,
            ).data
        )


class StudentExcelImportView(APIView):
    permission_classes = [StudentManagementPermission]

    def post(self, request):
        excel_file = request.FILES.get("file")

        if not excel_file:
            return Response(
                {"error": "Excel file required."},
                status=400,
            )

        try:
            workbook = openpyxl.load_workbook(
                excel_file,
                data_only=True,
            )
        except Exception:
            return Response(
                {"error": "Invalid Excel file."},
                status=400,
            )

        sheet = workbook.active
        created = 0
        skipped = 0
        errors = []
        credentials = []

        global_admin = (
            request.user.is_superuser
            or request.user.role == "ADMIN"
        )

        for row_number, row in enumerate(
            sheet.iter_rows(min_row=2, values_only=True),
            start=2,
        ):
            if not row or not row[0]:
                continue

            username = str(row[0]).strip()

            student_id = (
                str(row[1]).strip()
                if len(row) > 1 and row[1] is not None
                else ""
            )

            classroom_id = row[2] if len(row) > 2 else None
            parent_name = row[3] if len(row) > 3 else ""
            parent_phone = row[4] if len(row) > 4 else ""

            school_id = (
                row[5]
                if global_admin and len(row) > 5
                else None
            )

            if not username or not student_id or not classroom_id:
                skipped += 1
                errors.append(
                    f"Row {row_number}: username, student ID or classroom missing."
                )
                continue

            school = get_management_school(
                request,
                school_id,
            )

            if school is None:
                skipped += 1
                errors.append(
                    f"Row {row_number}: valid approved school required."
                )
                continue

            if User.objects.filter(username=username).exists():
                skipped += 1
                errors.append(
                    f"Row {row_number}: username already exists."
                )
                continue

            if StudentProfile.objects.filter(
                school=school,
                student_id=student_id,
            ).exists():
                skipped += 1
                errors.append(
                    f"Row {row_number}: student ID already exists in this school."
                )
                continue

            classroom = ClassRoom.objects.filter(
                pk=classroom_id,
                school=school,
                grade__school=school,
            ).first()

            if classroom is None:
                skipped += 1
                errors.append(
                    f"Row {row_number}: classroom not in selected school."
                )
                continue

            password = generate_student_password()

            try:
                with transaction.atomic():
                    user = User.objects.create_user(
                        username=username,
                        password=password,
                        role="STUDENT",
                        school=school,
                    )

                    StudentProfile.objects.create(
                        user=user,
                        school=school,
                        student_id=student_id,
                        classroom=classroom,
                        parent_name=parent_name or "",
                        parent_phone=parent_phone or "",
                    )

                created += 1

                credentials.append({
                    "username": username,
                    "student_id": student_id,
                    "password": password,
                })

            except IntegrityError:
                skipped += 1
                errors.append(
                    f"Row {row_number}: duplicate or invalid data."
                )

        return Response(
            {
                "message": "Import completed.",
                "created": created,
                "skipped": skipped,
                "errors": errors,
                "credentials": credentials,
            },
            status=200,
        )


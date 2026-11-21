import openpyxl

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction, IntegrityError
from django.db.models import Q
from django.http import HttpResponse
from django.contrib.auth import get_user_model
from django.views.decorators.http import require_POST

from .models import StudentProfile
from .utils.credentials import (
    generate_student_password,
    credentials_excel_response,
)
from .forms import UserForm, StudentProfileForm
from .access import (
    student_admin_required,
    is_global_admin,
    resolve_management_school,
)

from school.models import School, Grade, ClassRoom


User = get_user_model()


def school_students_queryset(user):
    students = StudentProfile.objects.select_related(
        "user",
        "school",
        "classroom",
        "classroom__grade",
    )

    if is_global_admin(user):
        return students

    return students.filter(school_id=user.school_id)


@student_admin_required
def students_page(request):
    search = request.GET.get("search", "").strip()

    students = school_students_queryset(request.user)

    if search:
        students = students.filter(
            Q(user__first_name__icontains=search)
            | Q(user__last_name__icontains=search)
            | Q(student_id__icontains=search)
            | Q(user__username__icontains=search)
        )

    paginator = Paginator(
        students.order_by("student_id"),
        20,
    )

    page = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "students/students.html",
        {
            "students": page,
            "search": search,
            "global_admin": is_global_admin(request.user),
        },
    )


@student_admin_required
def student_add(request):
    global_admin = is_global_admin(request.user)

    requested_school_id = (
        request.POST.get("school_id")
        if request.method == "POST"
        else request.GET.get("school_id")
    )

    school = resolve_management_school(
        request.user,
        requested_school_id,
    )

    schools = (
        School.objects.filter(approval_status="APPROVED").order_by("school_name")
        if global_admin
        else School.objects.none()
    )

    grades = Grade.objects.none()
    classrooms = ClassRoom.objects.none()

    if school:
        grades = Grade.objects.filter(
            school=school
        ).order_by("name")

        classrooms = ClassRoom.objects.filter(
            school=school,
            grade__school=school,
        ).select_related(
            "grade"
        ).order_by(
            "grade__name",
            "name",
        )

    if request.method == "POST":
        user_form = UserForm(request.POST)

        student_form = StudentProfileForm(
            request.POST,
            request.FILES,
            school=school,
        )
        password = request.POST.get("password", "")

        if school is None:
            messages.error(
                request,
                "Please select a school first.",
            )

        elif len(password) < 12:
            messages.error(
                request,
                "Password must contain at least 12 characters.",
            )

        elif user_form.is_valid() and student_form.is_valid():
            classroom = student_form.cleaned_data.get("classroom")

            if classroom and classroom.school_id != school.pk:
                student_form.add_error(
                    "classroom",
                    "Selected classroom does not belong to this school.",
                )

            elif User.objects.filter(
                username=user_form.cleaned_data["username"]
            ).exists():
                user_form.add_error(
                    "username",
                    "This username already exists.",
                )

            elif StudentProfile.objects.filter(
                school=school,
                student_id=student_form.cleaned_data["student_id"],
            ).exists():
                student_form.add_error(
                    "student_id",
                    "This Student ID already exists in this school.",
                )

            else:
                try:
                    with transaction.atomic():
                        user = user_form.save(commit=False)

                        user.set_password(password)

                        user.role = "STUDENT"
                        user.school = school
                        user.save()

                        student = student_form.save(commit=False)
                        student.user = user
                        student.school = school
                        student.save()

                    messages.success(
                        request,
                        "Student successfully added.",
                    )

                    return redirect("students-page")

                except IntegrityError:
                    messages.error(
                        request,
                        "Student could not be saved. Check duplicate information.",
                    )

        else:
            messages.error(
                request,
                "Please correct the errors below.",
            )

    else:
        user_form = UserForm()
        student_form = StudentProfileForm(school=school)

    return render(
        request,
        "students/student_add.html",
        {
            "user_form": user_form,
            "student_form": student_form,
            "grades": grades,
            "classrooms": classrooms,
            "schools": schools,
            "school": school,
            "global_admin": global_admin,
            "selected_school_id": school.pk if school else "",
        },
    )


@student_admin_required
def student_import_page(request):
    global_admin = is_global_admin(request.user)

    if request.method == "POST":
        excel = request.FILES.get("file")

        if not excel:
            messages.error(request, "Please select an Excel file.")
            return redirect(request.path)

        if not excel.name.lower().endswith(".xlsx"):
            messages.error(request, "Only .xlsx Excel files are supported.")
            return redirect(request.path)

        try:
            workbook = openpyxl.load_workbook(excel, data_only=True)
            sheet = workbook.active

            imported = 0
            skipped = 0
            errors = []
            credentials = []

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
                parent_name = row[3] if len(row) > 3 and row[3] else ""
                parent_phone = row[4] if len(row) > 4 and row[4] else ""

                requested_school_id = (
                    row[5]
                    if global_admin and len(row) > 5
                    else None
                )

                if not username or not student_id or not classroom_id:
                    skipped += 1
                    errors.append(
                        f"Row {row_number}: username, student ID or classroom is missing."
                    )
                    continue

                school = resolve_management_school(
                    request.user,
                    requested_school_id,
                )

                if school is None:
                    skipped += 1
                    errors.append(
                        f"Row {row_number}: approved school_id is required."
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
                        f"Row {row_number}: classroom does not belong to selected school."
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
                        f"Row {row_number}: Student ID already exists in this school."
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
                            parent_name=parent_name,
                            parent_phone=parent_phone,
                        )

                    imported += 1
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

            if imported:
                response = credentials_excel_response(
                    credentials,
                    filename="student_credentials.xlsx",
                )
                response["X-Students-Imported"] = str(imported)
                response["X-Students-Skipped"] = str(skipped)
                return response

            messages.warning(
                request,
                "No students were imported. Please check the Excel rows.",
            )

            for error in errors[:10]:
                messages.warning(request, error)

            return redirect(request.path)

        except Exception as error:
            messages.error(
                request,
                f"Excel could not be processed: {error}",
            )
            return redirect(request.path)

    return render(
        request,
        "students/import_excel.html",
        {"global_admin": global_admin},
    )


@student_admin_required
def student_edit(request, pk):
    students = school_students_queryset(request.user)

    student = get_object_or_404(
        students,
        pk=pk,
    )

    school = student.school

    grades = Grade.objects.filter(
        school=school
    ).order_by("name")

    classrooms = ClassRoom.objects.filter(
        school=school,
        grade__school=school,
    ).select_related(
        "grade"
    ).order_by(
        "grade__name",
        "name",
    )

    if request.method == "POST":
        user_form = UserForm(
            request.POST,
            instance=student.user,
        )

        student_form = StudentProfileForm(
            request.POST,
            request.FILES,
            instance=student,
            school=school,
        )

        if user_form.is_valid() and student_form.is_valid():
            classroom = student_form.cleaned_data.get("classroom")

            if classroom and classroom.school_id != school.pk:
                student_form.add_error(
                    "classroom",
                    "Classroom must belong to this student's school.",
                )

            else:
                try:
                    with transaction.atomic():
                        user = user_form.save(commit=False)
                        user.school = school
                        user.role = "STUDENT"
                        user.save()

                        updated_student = student_form.save(commit=False)
                        updated_student.school = school
                        updated_student.user = user
                        updated_student.save()

                    messages.success(
                        request,
                        "Student updated successfully.",
                    )

                    return redirect("students-page")

                except IntegrityError:
                    messages.error(
                        request,
                        "Student could not be updated.",
                    )

    else:
        user_form = UserForm(instance=student.user)

        student_form = StudentProfileForm(
            instance=student,
            school=school,
        )

    return render(
        request,
        "students/student_add.html",
        {
            "user_form": user_form,
            "student_form": student_form,
            "grades": grades,
            "classrooms": classrooms,
            "school": school,
            "edit": True,
            "global_admin": is_global_admin(request.user),
        },
    )


@student_admin_required
@require_POST
def student_delete(request, pk):
    students = school_students_queryset(request.user)

    student = get_object_or_404(
        students,
        pk=pk,
    )

    student.user.delete()

    messages.success(
        request,
        "Student deleted successfully.",
    )

    return redirect("students-page")


@student_admin_required
def download_student_template(request):
    workbook = openpyxl.Workbook()
    sheet = workbook.active

    sheet.title = "Students"

    sheet.append([
        "username",
        "student_id",
        "classroom_id",
        "parent_name",
        "parent_phone",
        "school_id",
    ])

    response = HttpResponse(
        content_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        )
    )

    response["Content-Disposition"] = (
        'attachment; filename="student_template.xlsx"'
    )

    workbook.save(response)

    return response


from accounts.decorators import role_required


@role_required("STUDENT")
def student_profile(request):
    student = getattr(request.user, "student_profile", None)

    if student and student.school_id != request.user.school_id:
        student = None

    if not student:
        return render(
            request,
            "students/profile.html",
            {
                "student": None,
                "message": "Student profile not found",
            },
        )

    return render(
        request,
        "students/profile.html",
        {"student": student},
    )

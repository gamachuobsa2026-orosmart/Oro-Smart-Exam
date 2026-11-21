from openpyxl import load_workbook

from django.contrib.auth import get_user_model
from django.db import transaction, IntegrityError

from students.models import StudentProfile
from school.models import School, ClassRoom

from .credentials import generate_student_password

User = get_user_model()


def import_students_excel(file, school, classroom):
    if not School.objects.filter(
        pk=school.pk,
        approval_status="APPROVED",
    ).exists():
        raise ValueError("Selected school is not approved.")

    if not ClassRoom.objects.filter(
        pk=classroom.pk,
        school=school,
        grade__school=school,
    ).exists():
        raise ValueError("Classroom does not belong to selected school.")

    workbook = load_workbook(file, data_only=True)
    sheet = workbook.active

    credentials = []
    skipped = 0
    errors = []

    for row_number, row in enumerate(
        sheet.iter_rows(values_only=True),
        start=1,
    ):
        if not row or not row[0]:
            continue

        raw_id = row[0]

        if not str(raw_id).strip().replace(".", "", 1).isdigit():
            continue

        student_id = str(raw_id).strip()

        if student_id.endswith(".0"):
            student_id = student_id[:-2]

        first = str(row[1] or "").strip() if len(row) > 1 else ""
        middle = str(row[2] or "").strip() if len(row) > 2 else ""
        last = str(row[3] or "").strip() if len(row) > 3 else ""
        gender = str(row[4] or "").strip() if len(row) > 4 else ""

        if not first:
            skipped += 1
            errors.append(f"Row {row_number}: first name is missing.")
            continue

        username = student_id

        if User.objects.filter(username=username).exists():
            skipped += 1
            errors.append(f"Row {row_number}: username already exists.")
            continue

        if StudentProfile.objects.filter(
            school=school,
            student_id=student_id,
        ).exists():
            skipped += 1
            errors.append(f"Row {row_number}: Student ID already exists.")
            continue

        password = generate_student_password()

        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    username=username,
                    password=password,
                    first_name=first,
                    last_name=f"{middle} {last}".strip(),
                    role="STUDENT",
                    school=school,
                )

                StudentProfile.objects.create(
                    user=user,
                    school=school,
                    student_id=student_id,
                    classroom=classroom,
                    gender=gender,
                    is_active=True,
                )

            credentials.append({
                "username": username,
                "student_id": student_id,
                "password": password,
            })

        except IntegrityError:
            skipped += 1
            errors.append(f"Row {row_number}: duplicate or invalid data.")

    return {
        "credentials": credentials,
        "skipped": skipped,
        "errors": errors,
    }

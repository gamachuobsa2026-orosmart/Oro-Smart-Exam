import openpyxl

from accounts.models import User
from students.models import StudentProfile
from school.models import Subject, AcademicYear
from reports.models import StudentMark, Semester


def import_marks_excel(file):

    wb = openpyxl.load_workbook(file, data_only=True)
    ws = wb.active

    academic_year = AcademicYear.objects.first()
    semester, _ = Semester.objects.get_or_create(name="Annual")

    # Subject headers (row 1)
    subjects = {}
    for col in range(2, ws.max_column + 1):
        header = ws.cell(1, col).value
        if not header:
            continue

        subject, _ = Subject.objects.get_or_create(
            code=str(header).strip().upper()[:20],
            defaults={
                "name": str(header).strip()
            }
        )
        subjects[col] = subject

    count = 0

    # Student rows (row 2 onward)
    for row in range(2, ws.max_row + 1):

        student_id = ws.cell(row, 1).value

        if student_id is None:
            continue

        student_id = int(student_id)

        username = f"student{student_id}"

        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "first_name": f"Student {student_id}"
            }
        )

        if created:
            user.set_password("123456")
            user.save()

        StudentProfile.objects.update_or_create(
            user=user,
            defaults={
                "student_id": f"ST{student_id:04d}"
            }
        )

        for col, subject in subjects.items():

            mark = ws.cell(row, col).value

            if isinstance(mark, (int, float)):

                StudentMark.objects.update_or_create(
                    student=user,
                    subject=subject,
                    semester=semester,
                    academic_year=academic_year,
                    defaults={
                        "mark": float(mark)
                    }
                )

        count += 1

    return count

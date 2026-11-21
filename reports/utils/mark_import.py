import openpyxl

from accounts.models import User
from school.models import Subject, AcademicYear
from reports.models import StudentMark, Semester


def import_marks_excel(file):

    workbook = openpyxl.load_workbook(
        file,
        data_only=True
    )

    sheet = workbook.active

    academic_year = AcademicYear.objects.filter(
        is_current=True
    ).first()

    semester1 = Semester.objects.get(
        name="Semester I"
    )

    semester2 = Semester.objects.get(
        name="Semester II"
    )


    count = 0


    for row in sheet.iter_rows(
        min_row=5,
        values_only=True
    ):

        student_id = row[0]

        if not student_id:
            continue


        try:
            user = User.objects.get(
                student_profile__student_id=str(int(student_id))
            )

        except User.DoesNotExist:
            continue


        subjects = [
            ("A/Oromo",7),
            ("Amharic",8),
            ("English",9),
            ("Mathematics",10),
            ("Biology",11),
            ("Chemistry",12),
            ("Physics",13),
            ("Geography",14),
            ("History",15),
            ("Citizenship",16),
            ("ICT",17),
            ("Economics",18),
            ("HPE",19),
        ]


        for subject_name, column in subjects:

            mark = row[column]


            if mark is None:
                continue


            subject, created = Subject.objects.get_or_create(

                name=subject_name,

                defaults={
                    "code": subject_name[:3].upper()
                }

            )


            StudentMark.objects.update_or_create(

                student=user,

                subject=subject,

                semester=semester1,

                academic_year=academic_year,

                defaults={
                    "mark": float(mark)
                }

            )


            count += 1


    return count

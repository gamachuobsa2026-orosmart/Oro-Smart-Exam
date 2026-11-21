from .models import StudentResult
from school.models import Subject

from .models import Roster


def get_student_annual_report(student, academic_year):
    """
    Annual report using Semester I and II from the same academic year,
    classroom, student and school.
    """

    empty = {
        "results": [],
        "sem1_total": 0,
        "sem2_total": 0,
        "sem1_average": 0,
        "sem2_average": 0,
        "average": 0,
    }

    if not academic_year or not student.classroom_id:
        return empty

    school_id = student.classroom.school_id
    if not school_id:
        return empty

    rows = Roster.objects.filter(
        student=student,
        classroom_id=student.classroom_id,
        academic_year=academic_year,
        subject__isnull=False,
        subject__school_id=school_id,
        semester__in=("I", "II"),
    )

    subjects = rows.values_list(
        "subject_id",
        "subject__name",
    ).distinct().order_by("subject__name")

    report = []
    sem1_total = 0
    sem2_total = 0
    subject_count = 0

    for subject_id, subject_name in subjects:
        sem1_obj = rows.filter(
            subject_id=subject_id,
            semester="I",
        ).first()

        sem2_obj = rows.filter(
            subject_id=subject_id,
            semester="II",
        ).first()

        mark1 = float(sem1_obj.total) if sem1_obj else 0
        mark2 = float(sem2_obj.total) if sem2_obj else 0

        report.append({
            "subject": subject_name,
            "sem1": mark1,
            "sem2": mark2,
            "average": round((mark1 + mark2) / 2, 2),
        })

        sem1_total += mark1
        sem2_total += mark2
        subject_count += 1

    if subject_count:
        sem1_average = round(sem1_total / subject_count, 2)
        sem2_average = round(sem2_total / subject_count, 2)
    else:
        sem1_average = 0
        sem2_average = 0

    return {
        "results": report,
        "sem1_total": round(sem1_total, 2),
        "sem2_total": round(sem2_total, 2),
        "sem1_average": sem1_average,
        "sem2_average": sem2_average,
        "average": round((sem1_average + sem2_average) / 2, 2),
    }


def get_recommendation(average):

    if average >= 90:
        return "Baay'ee baay'ee gaarii"

    elif average >= 80:
        return "Baay'ee gaarii"

    elif average >= 70:
        return "Gaarii"

    elif average >= 50:
        return "Gahaa"

    else:
        return "Gahaa miti"
def get_promotion_text(student, status):

    if status == "Promoted":

        if student.classroom and student.classroom.grade:

            current_grade = student.classroom.grade.name

            try:
                grade_number = int(
                    current_grade.split()[-1]
                )

                next_grade = grade_number + 1

                if student.gender == "M":
                    return f"Gara kutaa {next_grade}tti darbeera"

                elif student.gender == "F":
                    return f"Gara kutaa {next_grade}tti darbiteetti"

                else:
                    return f"Gara kutaa {next_grade}tti darbeera/darbiteetti"

            except:
                return "Gara kutaa itti aanu tti darbeera/darbiteetti"


    elif status == "Detained":

        if student.gender == "M":
            return "Kutaa kana irra deebi'a"

        elif student.gender == "F":
            return "Kutaa kana irra deebiti"

        else:
            return "Kutaa kana irra deebi'a/deebiti"


    else:
        return "Murtee hin kennamne"

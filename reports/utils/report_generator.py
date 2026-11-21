from reports.models import StudentMark, ReportCard


def generate_report_card(student, academic_year, semester):

    marks = StudentMark.objects.filter(
        student=student,
        academic_year=academic_year,
        semester=semester
    )

    total = 0
    count = 0

    for mark in marks:
        total += mark.mark
        count += 1

    average = total / count if count else 0

    report, created = ReportCard.objects.update_or_create(
        student=student,
        academic_year=academic_year,
        semester=semester,
        defaults={
            "total_mark": total,
            "average": average,
        }
    )

    reports = ReportCard.objects.filter(
        academic_year=academic_year,
        semester=semester
    ).order_by("-average", "-total_mark")

    rank = 1

    for r in reports:
        if r.id == report.id:
            report.rank = rank
            report.save()
            break
        rank += 1

    return report

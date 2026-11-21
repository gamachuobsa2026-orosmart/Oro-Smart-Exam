from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, A4
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
from reportlab.lib.units import mm

from reports.models import StudentMark, ReportCard
from students.models import StudentProfile


def create_annual_roster(pdf_file, academic_year, semester):

    headers = [
        "R.No",
        "Full Name",
        "Sex",
        "Age",
        "Afaan Oromo",
        "Amharic",
        "English",
        "Maths",
        "Biology",
        "Chemistry",
        "Physics",
        "Geography",
        "History",
        "Citizenship",
        "ICT",
        "Economics",
        "HPE",
        "Total",
        "Average",
        "Rank",
        "Status",
    ]

    data = [headers]


    reports = ReportCard.objects.filter(
        academic_year=academic_year,
        semester=semester
    ).order_by("-average")


    rank = 1


    for index, report in enumerate(reports, start=1):

        profile = StudentProfile.objects.filter(
            user=report.student
        ).first()


        marks = {
            m.subject.name.upper(): m.mark
            for m in StudentMark.objects.filter(
                student=report.student,
                academic_year=academic_year,
                semester=semester
            )
        }


        row = [

            index,

            report.student.get_full_name()
            or report.student.username,

            getattr(profile, "sex", ""),

            getattr(profile, "age", ""),


            marks.get("AFAN_OROMO", ""),

            marks.get("AFAN_AMHARA", ""),

            marks.get("ENGLISH", ""),

            marks.get("MATHS", ""),

            marks.get("BIOLOGY", ""),

            marks.get("CHEMISTRY", ""),

            marks.get("PHYSICS", ""),

            marks.get("GEOGRAPHY", ""),

            marks.get("HISTORY", ""),

            marks.get("CITIZENSHIP", ""),

            marks.get("ICT", ""),

            marks.get("ECONOMICS", ""),

            marks.get("HPE", ""),


            report.total_mark,

            round(report.average,2),

            rank,

            report.status,

        ]


        data.append(row)

        rank += 1



    doc = SimpleDocTemplate(
        pdf_file,
        pagesize=landscape(A4),
        rightMargin=5*mm,
        leftMargin=5*mm,
        topMargin=5*mm,
        bottomMargin=5*mm
    )


    table = Table(
        data,
        repeatRows=1
    )


    table.setStyle(
        TableStyle([

            ("BACKGROUND",(0,0),(-1,0),colors.grey),

            ("TEXTCOLOR",(0,0),(-1,0),colors.white),

            ("GRID",(0,0),(-1,-1),0.25,colors.black),

            ("FONTSIZE",(0,0),(-1,-1),5),

            ("ALIGN",(0,0),(-1,-1),"CENTER"),

            ("VALIGN",(0,0),(-1,-1),"MIDDLE"),

        ])
    )


    doc.build([table])


    return pdf_file

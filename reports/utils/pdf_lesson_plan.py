from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)


def build_lesson_plan_pdf(lesson, school_name="Oro Smart School"):
    """
    Create a complete Daily Lesson Plan PDF with:
    - Header
    - School / teacher information
    - Official-style lesson-plan table
    - Teacher and learner activities
    - Assessment, homework and reflection
    - Footer/signature section
    """

    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=15 * mm,
        bottomMargin=18 * mm,
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "LessonTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=18,
        alignment=TA_CENTER,
        spaceAfter=4,
    )

    center_style = ParagraphStyle(
        "Center",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
    )

    normal_style = ParagraphStyle(
        "NormalSmall",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=11,
    )

    label_style = ParagraphStyle(
        "Label",
        parent=normal_style,
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=11,
    )

    story = []

    # =========================================================
    # HEADER
    # =========================================================

    story.append(
        Paragraph(
            school_name.upper(),
            title_style,
        )
    )

    story.append(
        Paragraph(
            "DAILY LESSON PLAN",
            ParagraphStyle(
                "Subtitle",
                parent=title_style,
                fontSize=12,
                leading=15,
            ),
        )
    )

    story.append(Spacer(1, 4 * mm))

    # =========================================================
    # BASIC INFORMATION TABLE
    # =========================================================

    basic_data = [
        [
            Paragraph("<b>Subject</b>", normal_style),
            Paragraph(str(getattr(lesson, "subject", "") or ""), normal_style),
            Paragraph("<b>Grade / Class</b>", normal_style),
            Paragraph(str(getattr(lesson, "classroom", "") or ""), normal_style),
        ],
        [
            Paragraph("<b>Academic Year</b>", normal_style),
            Paragraph(str(getattr(lesson, "academic_year", "") or ""), normal_style),
            Paragraph("<b>Date</b>", normal_style),
            Paragraph(str(getattr(lesson, "date", "") or ""), normal_style),
        ],
        [
            Paragraph("<b>Period</b>", normal_style),
            Paragraph(str(getattr(lesson, "period", "") or ""), normal_style),
            Paragraph("<b>Duration</b>", normal_style),
            Paragraph(
                f"{getattr(lesson, 'period_duration', '') or ''} minutes",
                normal_style,
            ),
        ],
        [
            Paragraph("<b>Unit / Topic</b>", normal_style),
            Paragraph(str(getattr(lesson, "topic", "") or ""), normal_style),
            Paragraph("<b>Sub-topic</b>", normal_style),
            Paragraph(str(getattr(lesson, "sub_topic", "") or ""), normal_style),
        ],
    ]

    basic_table = Table(
        basic_data,
        colWidths=[
            30 * mm,
            58 * mm,
            30 * mm,
            58 * mm,
        ],
    )

    basic_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (0, 0), (0, -1), colors.lightgrey),
                ("BACKGROUND", (2, 0), (2, -1), colors.lightgrey),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )

    story.append(basic_table)
    story.append(Spacer(1, 5 * mm))

    # =========================================================
    # MAIN LESSON PLAN TABLE
    # =========================================================

    rows = [
        (
            "Competency / Learning Outcome",
            getattr(lesson, "competency", ""),
        ),
        (
            "Specific Objectives",
            getattr(lesson, "objective", ""),
        ),
        (
            "Prior Knowledge",
            getattr(lesson, "prior_knowledge", ""),
        ),
        (
            "Teaching Aids / Resources",
            getattr(lesson, "teaching_aids", ""),
        ),
        (
            "Lesson Phases & Time",
            getattr(lesson, "phases", ""),
        ),
        (
            "Teacher Activity",
            getattr(lesson, "teacher_activity", ""),
        ),
        (
            "Learner / Student Activity",
            getattr(lesson, "student_activity", ""),
        ),
        (
            "Assessment / Evidence",
            getattr(lesson, "assessment", ""),
        ),
        (
            "Homework / Assignment",
            getattr(lesson, "homework", ""),
        ),
        (
            "Reflection / Remedial / Enrichment",
            getattr(lesson, "reflection", ""),
        ),
    ]

    lesson_rows = [
        [
            Paragraph("<b>LESSON PLAN COMPONENT</b>", center_style),
            Paragraph("<b>CONTENT / ACTIVITY</b>", center_style),
        ]
    ]

    for label, value in rows:
        lesson_rows.append(
            [
                Paragraph(label, label_style),
                Paragraph(
                    str(value or "").replace("\n", "<br/>"),
                    normal_style,
                ),
            ]
        )

    lesson_table = Table(
        lesson_rows,
        colWidths=[58 * mm, 118 * mm],
        repeatRows=1,
    )

    lesson_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )

    story.append(lesson_table)

    story.append(Spacer(1, 8 * mm))

    # =========================================================
    # SIGNATURE / APPROVAL SECTION
    # =========================================================

    signature_data = [
        [
            Paragraph("<b>Teacher's Name</b>", center_style),
            Paragraph("<b>Teacher's Signature</b>", center_style),
            Paragraph("<b>Academic Coordinator</b>", center_style),
            Paragraph("<b>Principal / Head</b>", center_style),
        ],
        [
            "",
            "",
            "",
            "",
        ],
        [
            "________________________",
            "________________________",
            "________________________",
            "________________________",
        ],
        [
            Paragraph("<b>Date:</b> __________________", center_style),
            Paragraph("<b>Date:</b> __________________", center_style),
            Paragraph("<b>Date:</b> __________________", center_style),
            Paragraph("<b>Date:</b> __________________", center_style),
        ],
    ]

    signature_table = Table(
        signature_data,
        colWidths=[44 * mm, 44 * mm, 44 * mm, 44 * mm],
        rowHeights=[8 * mm, 10 * mm, 8 * mm, 8 * mm],
    )

    signature_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )

    story.append(signature_table)

    # =========================================================
    # FOOTER
    # =========================================================

    def footer(canvas, doc):
        canvas.saveState()

        canvas.setFont("Helvetica", 7.5)

        canvas.drawString(
            12 * mm,
            9 * mm,
            f"{school_name} — Daily Lesson Plan",
        )

        canvas.drawRightString(
            A4[0] - 12 * mm,
            9 * mm,
            f"Page {doc.page}",
        )

        canvas.restoreState()

    doc.build(
        story,
        onFirstPage=footer,
        onLaterPages=footer,
    )

    pdf = buffer.getvalue()
    buffer.close()

    return pdf

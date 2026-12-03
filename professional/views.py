from datetime import date
from django.db import models
import json
import os
import re
import urllib.request
import urllib.error
from io import BytesIO
from pathlib import Path

from django.contrib import messages
from django.db.models import Q
from django.conf import settings as django_settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, JsonResponse, FileResponse
from django.urls import reverse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from reportlab.lib.pagesizes import A4, A3, landscape
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether, PageBreak
from reportlab.lib.units import mm
P = Paragraph
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.utils import ImageReader

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsTeacher, IsAdmin
from accounts.decorators import role_required
from school.models import (
    Subject,
    ClassRoom,
    School,
    SchoolSetting,
    AcademicYear,
    Department,
    Grade,
)

from teachers.models import Teacher, TeacherAssignment
from .models import (
    TeacherAssistant, LessonPlan, AnnualLessonPlan, DOWPlan, DOWActivity,
    DOWMonthlyImplementation,
    TeacherMonthlyWork,
    CPD,
    CPDReport,
    AcademicCalendar,
    Textbook,
    TeacherGuide,
)
from .serializers import TeacherAssistantSerializer, LessonPlanSerializer, CPDSerializer, CPDReportSerializer
from .pdf_formats import (
    build_annual,
    build_weekly,
    extract_material_text,
    extract_curriculum_rows,
    enrich_rows_with_ai,
)

class TeacherAssistantView(APIView):
    permission_classes = [IsAdmin]
    def get(self, request):
        return Response(TeacherAssistantSerializer(TeacherAssistant.objects.select_related("teacher"), many=True).data)
    def post(self, request):
        serializer = TeacherAssistantSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(TeacherAssistantSerializer(serializer.save()).data, status=201)

def _document_school_setting():
    return SchoolSetting.objects.select_related("school").order_by("-updated_at").first()

def _pdf_escape(value):
    """Escape text safely for ReportLab Paragraph/XML while preserving <br>."""
    import html
    text = str(value or "")
    text = text.replace("\\r\\n", "\\n").replace("\\r", "\\n")
    text = html.escape(text, quote=False)
    text = text.replace("&lt;br&gt;", "<br/>").replace("&lt;br/&gt;", "<br/>")
    return text






def _pdf_paragraph(value, style):
    """
    Safely convert text to a ReportLab Paragraph.
    Preserves line breaks and escapes XML characters.
    """
    from reportlab.platypus import Paragraph

    if value is None:
        value = ""

    text = _pdf_escape(value)
    text = text.replace("\\r\\n", "\\n").replace("\\r", "\\n")
    text = text.replace("\\n", "<br/>")

    return Paragraph(text, style)
def _teacher(request):
    """
    Return the authenticated Django user for professional teacher views.

    This is a shared compatibility helper used by the existing
    Lesson Plan, Annual Lesson Plan, DOW and source-management views.
    It does not alter the request user or any database data.
    """
    return request.user


def _ai_generate(prompt):
    """
    Generate AI content through the OpenAI Responses API.

    Returns:
        str | None: generated text on success, None on failure.

    Important:
        API errors are printed to the Termux console so that the real
        reason is visible instead of silently showing "AI unavailable".
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    model = os.getenv("OPENAI_MODEL", "gpt-5-mini").strip()

    # ---------------------------------------------------------
    # API KEY CHECK
    # ---------------------------------------------------------
    if not api_key:
        print("[AI ERROR] OPENAI_API_KEY is not configured.")
        return None

    if api_key in (
        "YOUR_API_KEY_HERE",
        "your_api_key_here",
        "sk-...",
        "YOUR_KEY_HERE",
    ):
        print("[AI ERROR] OPENAI_API_KEY is still a placeholder.")
        return None

    if len(api_key) < 20:
        print(
            "[AI ERROR] OPENAI_API_KEY appears invalid "
            f"(length={len(api_key)})."
        )
        return None

    # ---------------------------------------------------------
    # MODEL CHECK
    # ---------------------------------------------------------
    if not model:
        model = "gpt-5-mini"

    print("[AI] Request starting...")
    print("[AI] Model:", model)
    print("[AI] API key configured: YES")

    payload = {
        "model": model,
        "input": prompt,
    }

    req = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            raw = response.read().decode("utf-8")
            data = json.loads(raw)

        # -----------------------------------------------------
        # PRIMARY RESPONSES API OUTPUT
        # -----------------------------------------------------
        output_text = data.get("output_text")

        if isinstance(output_text, str) and output_text.strip():
            print("[AI] Generation successful.")
            return output_text.strip()

        # -----------------------------------------------------
        # FALLBACK: READ output[] CONTENT
        # -----------------------------------------------------
        parts = []

        for item in data.get("output", []):
            if not isinstance(item, dict):
                continue

            for content in item.get("content", []):
                if not isinstance(content, dict):
                    continue

                if content.get("type") == "output_text":
                    value = content.get("text", "")
                    if isinstance(value, str) and value.strip():
                        parts.append(value.strip())

                elif content.get("type") == "text":
                    value = content.get("text", "")
                    if isinstance(value, str) and value.strip():
                        parts.append(value.strip())

        result = "\n".join(parts).strip()

        if result:
            print("[AI] Generation successful.")
            return result

        print("[AI ERROR] API returned no usable text.")
        print("[AI RESPONSE]", json.dumps(data)[:2000])
        return None

    except urllib.error.HTTPError as exc:
        # -----------------------------------------------------
        # IMPORTANT:
        # Show the actual OpenAI HTTP error.
        # -----------------------------------------------------
        try:
            error_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            error_body = ""

        print("=" * 70)
        print("[AI HTTP ERROR]")
        print("Status:", exc.code)
        print("Reason:", exc.reason)
        print("Body:", error_body[:4000])
        print("=" * 70)

        return None

    except urllib.error.URLError as exc:
        print("=" * 70)
        print("[AI NETWORK ERROR]")
        print("Reason:", exc.reason)
        print("=" * 70)
        return None

    except TimeoutError:
        print("=" * 70)
        print("[AI ERROR] OpenAI request timed out.")
        print("=" * 70)
        return None

    except json.JSONDecodeError as exc:
        print("=" * 70)
        print("[AI ERROR] Invalid JSON received from OpenAI.")
        print("Reason:", str(exc))
        print("=" * 70)
        return None

    except Exception as exc:
        print("=" * 70)
        print("[AI UNEXPECTED ERROR]")
        print(type(exc).__name__ + ":", str(exc))
        print("=" * 70)
        return None


def edit_lesson_plan(request, pk):
    lesson = get_object_or_404(LessonPlan, id=pk, teacher=request.user)
    if request.method == "POST":
        lesson.section = request.POST.get("section", lesson.section)
        lesson.topic = request.POST.get("topic", lesson.topic)
        lesson.objective = request.POST.get("objective", lesson.objective)
        lesson.teaching_method = request.POST.get("teaching_method", lesson.teaching_method)
        lesson.learning_activity = request.POST.get("learning_activity", lesson.learning_activity)
        lesson.assessment = request.POST.get("assessment", lesson.assessment)
        lesson.sub_topic = request.POST.get("sub_topic", lesson.sub_topic)
        lesson.phases = request.POST.get("phases", lesson.phases)
        lesson.teacher_activity = request.POST.get("teacher_activity", lesson.teacher_activity)
        lesson.student_activity = request.POST.get("student_activity", lesson.student_activity)
        lesson.teaching_aids = request.POST.get("teaching_aids", lesson.teaching_aids)
        lesson.prior_knowledge = request.POST.get("prior_knowledge", lesson.prior_knowledge)
        lesson.homework = request.POST.get("homework", lesson.homework)
        lesson.reflection = request.POST.get("reflection", lesson.reflection)
        lesson.competency = request.POST.get("competency", lesson.competency)

        # Approval / signature footer
        lesson.teacher_date = request.POST.get("teacher_date") or None
        lesson.teacher_signature = request.POST.get(
            "teacher_signature", ""
        ).strip()
        lesson.dept_head_date = request.POST.get("dept_head_date") or None
        lesson.dept_head_signature = request.POST.get(
            "dept_head_signature", ""
        ).strip()
        lesson.vda_date = request.POST.get("vda_date") or None
        lesson.vda_signature = request.POST.get(
            "vda_signature", ""
        ).strip()
        lesson.save()
        return redirect("lesson-plan-list")
    return render(request, "professional/edit_lesson_plan.html", {"lesson": lesson})

def weekly_lesson_plan_pdf(request, pk):
    """
    Full weekly lesson-plan PDF.

    pk identifies one saved daily lesson. The other lessons for the
    same teacher/subject/classroom are collected by the Monday-Friday
    week containing that lesson's date.
    """

    from datetime import timedelta

    lesson = get_object_or_404(
        LessonPlan.objects.select_related(
            "subject",
            "classroom",
            "classroom__grade",
            "classroom__school",
        ),
        id=pk,
        teacher=request.user,
    )

    if not lesson.date:
        messages.error(
            request,
            "This lesson has no date, so the weekly PDF cannot be generated.",
        )
        return redirect("lesson-plan-list")

    monday = lesson.date - timedelta(days=lesson.date.weekday())
    friday = monday + timedelta(days=4)

    lessons = list(
        LessonPlan.objects.select_related(
            "subject",
            "classroom",
            "classroom__grade",
            "classroom__school",
        )
        .filter(
            teacher=request.user,
            subject=lesson.subject,
            classroom=lesson.classroom,
            plan_type="DAILY",
            date__range=(monday, friday),
        )
        .order_by("date", "id")
    )

    if not lessons:
        lessons = [lesson]

    # Existing weekly form stores department-head name in the request,
    # but the LessonPlan model does not have a dept_head_name field.
    # Therefore use the best available related profile/name when present.
    dept_head_name = ""

    for obj in [
        getattr(request.user, "department_head", None),
        getattr(request.user, "dept_head", None),
        getattr(request.user, "department_head_profile", None),
    ]:
        if obj:
            dept_head_name = (
                getattr(obj, "get_full_name", lambda: "")()
                or getattr(obj, "name", "")
                or getattr(obj, "full_name", "")
            )
            if dept_head_name:
                break

    vda_name = ""

    for obj in [
        getattr(request.user, "vice_director", None),
        getattr(request.user, "director", None),
        getattr(request.user, "school_director", None),
    ]:
        if obj:
            vda_name = (
                getattr(obj, "get_full_name", lambda: "")()
                or getattr(obj, "name", "")
                or getattr(obj, "full_name", "")
            )
            if vda_name:
                break

    pdf_bytes = build_weekly(
        lessons,
        user=request.user,
        dept_head_name=dept_head_name,
        vda_name=vda_name,
    )

    response = FileResponse(
        __import__("io").BytesIO(pdf_bytes),
        as_attachment=True,
        filename=f"Full_Weekly_Lesson_Plan_{pk}.pdf",
        content_type="application/pdf",
    )
    response["Content-Disposition"] = (
        f'attachment; filename="Full_Weekly_Lesson_Plan_{pk}.pdf"'
    )
    return response

def delete_lesson_plan(request, pk):
    lesson = get_object_or_404(LessonPlan, id=pk, teacher=request.user)
    if request.method == "POST":
        lesson.delete()
    return redirect("lesson-plan-list")

def _phase_rows(lesson):
    """
    Return exactly four lesson phases with phase-specific
    teacher and student activities.

    Supports:
      Introduction: ...
      Presentation: ...
      Stabilization: ...
      Evaluation: ...

    Headings may be on separate lines or on the same line.
    """

    phases = [
        "Introduction",
        "Presentation",
        "Stabilization",
        "Evaluation",
    ]

    raw_phases = str(
        getattr(lesson, "phases", "") or ""
    )

    raw_teacher = str(
        getattr(lesson, "teacher_activity", "") or ""
    )

    raw_student = str(
        getattr(lesson, "student_activity", "") or ""
    )

    # ------------------------------------------------------
    # PHASE DURATIONS
    # ------------------------------------------------------
    durations = {}

    duration_re = re.compile(
        r"^\s*[-*•]?\s*"
        r"(Introduction|Presentation|Stabilization|Evaluation)"
        r"\s*:\s*"
        r"(\d+(?:\.\d+)?)"
        r"\s*(?:minutes?|mins?|min|')?\s*$",
        re.IGNORECASE,
    )

    for line in raw_phases.replace("\r", "\n").splitlines():
        match = duration_re.match(line.strip())

        if not match:
            continue

        label = match.group(1).strip().lower()
        value = match.group(2).strip()

        for phase in phases:
            if phase.lower() == label:
                durations[phase] = value
                break

    # ------------------------------------------------------
    # ACTIVITY PARSER
    # ------------------------------------------------------
    def parse_activity(text):
        result = {
            phase: ""
            for phase in phases
        }

        text = str(text or "")
        text = text.replace("\r\n", "\n")
        text = text.replace("\r", "\n")
        text = text.strip()

        if not text:
            return result

        # Normalize bullets before phase headings.
        cleaned = re.sub(
            r"(?i)(?:^|\n)\s*[-*•]+\s*",
            "\n",
            text,
        )

        # IMPORTANT:
        # Find phase headings anywhere, including when
        # multiple phases are stored on one line.
        phase_re = re.compile(
            r"(?i)"
            r"(?<![A-Za-z])"
            r"(Introduction|Presentation|Stabilization|Evaluation)"
            r"\s*:"
        )

        matches = list(
            phase_re.finditer(cleaned)
        )

        if matches:
            for index, match in enumerate(matches):

                label = match.group(1).strip().lower()

                phase = None

                for item in phases:
                    if item.lower() == label:
                        phase = item
                        break

                if phase is None:
                    continue

                begin = match.end()

                if index + 1 < len(matches):
                    finish = matches[index + 1].start()
                else:
                    finish = len(cleaned)

                value = cleaned[begin:finish].strip()

                # Remove separators between phases.
                value = re.sub(
                    r"^\s*[-–—•]+\s*",
                    "",
                    value,
                )

                # Normalize whitespace but preserve the
                # complete activity text.
                value = re.sub(
                    r"\s+",
                    " ",
                    value,
                ).strip()

                if value:
                    result[phase] = value

            if any(
                value.strip()
                for value in result.values()
            ):
                return result

        # --------------------------------------------------
        # JSON / DICTIONARY FALLBACK
        # --------------------------------------------------
        try:
            import json

            data = json.loads(text)

            if isinstance(data, dict):
                for phase in phases:
                    value = (
                        data.get(phase)
                        or data.get(phase.lower())
                        or ""
                    )

                    if value:
                        result[phase] = str(
                            value
                        ).strip()

                if any(
                    value.strip()
                    for value in result.values()
                ):
                    return result

        except Exception:
            pass

        # --------------------------------------------------
        # PLAIN TEXT FALLBACK
        # --------------------------------------------------
        result["Introduction"] = re.sub(
            r"\s+",
            " ",
            text,
        ).strip()

        return result

    # ------------------------------------------------------
    # SPLIT TEACHER / STUDENT ACTIVITIES
    # ------------------------------------------------------
    teacher = parse_activity(raw_teacher)
    student = parse_activity(raw_student)

    # ------------------------------------------------------
    # ALWAYS RETURN EXACTLY FOUR ROWS
    # ------------------------------------------------------
    rows = []

    for phase in phases:
        rows.append(
            (
                phase,
                durations.get(phase, "0"),
                teacher.get(phase) or "-",
                student.get(phase) or "-",
            )
        )

    return rows


def lesson_plan_pdf(request, pk):
    """
    One-page A4 landscape Daily Lesson Plan PDF.

    Layout rules:
    - Date appears once.
    - Sub Topic appears once.
    - Specific Objective appears once.
    - Four separate phase rows:
      Introduction / Presentation / Stabilization / Evaluation.
    - Teacher Activity and Student Activity are phase-specific.
    - Footer/signatures remain visible on the same page.
    """
    lesson = get_object_or_404(
        LessonPlan.objects.select_related("subject", "classroom"),
        id=pk,
        teacher=request.user,
    )

    # Load school setting directly for PDF generation.
    setting = (
        SchoolSetting.objects
        .select_related("school")
        .order_by("-updated_at")
        .first()
    )
    school = getattr(setting, "school", None) if setting else None

    school_name = (
        getattr(school, "school_name", "")
        or getattr(lesson, "school_name", "")
        or "SCHOOL NAME"
    )

    # ----------------------------------------------------------
    # ==========================================================
    # DAILY LESSON PLAN FOOTER NAMES
    # ==========================================================
    # Sources:
    #   Teacher        -> LessonPlan.teacher
    #   Department Head -> LessonPlan.subject.department.head_name
    #   VDA            -> available user/profile/settings field
    # ==========================================================

    teacher_obj = getattr(lesson, "teacher", None)

    # ----------------------------------------------------------
    # TEACHER NAME
    # ----------------------------------------------------------
    teacher_name = ""
    if teacher_obj:
        teacher_name = (
            getattr(
                teacher_obj,
                "get_full_name",
                lambda: ""
            )()
            or getattr(teacher_obj, "username", "")
            or ""
        )

    footer_teacher_name = (
        str(teacher_name).strip() or "-"
    )

    # ----------------------------------------------------------
    # DEPARTMENT HEAD
    # ----------------------------------------------------------
    # IMPORTANT:
    # Do NOT use Department.objects.first().
    # The department must come from the lesson subject.
    # ----------------------------------------------------------

    department_head_name = ""

    subject_obj = getattr(lesson, "subject", None)
    department_obj = getattr(subject_obj, "department", None)

    if department_obj:
        department_head_name = (
            getattr(department_obj, "head_name", "")
            or ""
        ).strip()

    footer_department_head_name = (
        department_head_name or "Department Head"
    )

    # ----------------------------------------------------------
    # VDA / VICE DIRECTOR
    # ==========================================================
    # SOURCE: SchoolSetting.vda_name
    # This is a school-level document/signature setting.
    # It must NOT be taken from the teacher/user account.
    # ==========================================================
    vda_name = ""

    if setting:
        vda_name = (
            getattr(setting, "vda_name", "") or ""
        ).strip()

    footer_vda_name = vda_name or "-"

    styles = getSampleStyleSheet()

    styles.add(
        ParagraphStyle(
            name="PDFSmall",
            parent=styles["BodyText"],
            fontSize=6.5,
            leading=7.5,
            spaceAfter=0,
            spaceBefore=0,
        )
    )

    styles.add(
        ParagraphStyle(
            name="PDFTiny",
            parent=styles["BodyText"],
            fontSize=5.8,
            leading=6.6,
            spaceAfter=0,
            spaceBefore=0,
        )
    )

    styles.add(
        ParagraphStyle(
            name="PDFFooter",
            parent=styles["BodyText"],
            fontSize=5.8,
            leading=6.5,
            alignment=TA_CENTER,
            spaceAfter=0,
            spaceBefore=0,
        )
    )

    styles["Title"].fontSize = 11
    styles["Title"].leading = 12
    styles["Title"].alignment = TA_CENTER
    styles["Heading2"].fontSize = 8
    styles["Heading2"].leading = 9
    styles["Heading2"].alignment = TA_CENTER

    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=5,
        rightMargin=5,
        topMargin=5,
        bottomMargin=5,
        title=f"Daily Lesson Plan {pk}",
        author=school_name,
    )

    story = []

    # ==========================================================
    # HEADER
    # ==========================================================

    story.append(
        Paragraph(
            _pdf_escape(str(school_name).upper()),
            styles["Title"],
        )
    )

    story.append(
        Paragraph(
            "DAILY LESSON PLAN",
            styles["Heading2"],
        )
    )

    story.append(Spacer(1, 3))

    # Footer names from database
    teacher_name = (
        getattr(lesson.teacher, "get_full_name", lambda: "")()
        or getattr(lesson.teacher, "username", "")
        or ""
    )

    footer_teacher_name = teacher_name or "-"

    footer_department_head_name = department_head_name or "Department Head"
    footer_vda_name = vda_name or "VDA"

    

    # ==========================================================
    # BASIC INFORMATION
    # ==========================================================

    teacher_obj = getattr(lesson, "teacher", None)
    teacher_name = (
        getattr(teacher_obj, "get_full_name", lambda: "")()
        or getattr(teacher_obj, "username", "")
        or "-"
    )

    subject_name = (
        getattr(getattr(lesson, "subject", None), "name", "")
        or "-"
    )

    classroom_obj = getattr(lesson, "classroom", None)

    classroom_name = str(
        getattr(classroom_obj, "name", "")
        or classroom_obj
        or "-"
    ).strip()

    grade_value = str(
        getattr(classroom_obj, "grade", "")
        or ""
    ).strip()

    if grade_value and classroom_name and classroom_name != "-":
        grade_section_value = f"{grade_value} - {classroom_name}"
    elif grade_value:
        grade_section_value = grade_value
    else:
        grade_section_value = classroom_name or "-"

    date_value = str(
        getattr(lesson, "date", None)
        or "________________"
    )

    topic_value = (
        getattr(lesson, "topic", "")
        or "-"
    )

    subtopic_value = (
        getattr(lesson, "sub_topic", "")
        or topic_value
        or "-"
    )

    objective_value = (
        getattr(lesson, "objective", "")
        or "-"
    )

    info = [
        [
            "Teacher's Name",
            teacher_name,
            "Subject",
            subject_name,
        ],
        [
            "Grade & Section",
            grade_section_value,
            "Date",
            date_value,
        ],
        [
            "Unit",
            topic_value,
            "Main Topic",
            topic_value,
        ],
        [
            "Sub Topic",
            subtopic_value,
            "Period",
            str(getattr(lesson, "period_duration", 45) or 45),
        ],
    ]

    info_table = Table(
        [
            [
                _pdf_paragraph(x, styles["PDFSmall"])
                for x in row
            ]
            for row in info
        ],
        colWidths=[65, 175, 65, 175],
    )

    info_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("BACKGROUND", (0, 0), (0, -1), colors.lightgrey),
                ("BACKGROUND", (2, 0), (2, -1), colors.lightgrey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )

    story.append(info_table)
    story.append(Spacer(1, 3))

    # ==========================================================
    # DAILY ACTIVITY TABLE
    # ==========================================================

    hdr = [
        "Date",
        "Sub Topic",
        "Specific Objectives",
        "Phase",
        "Time",
        "Teacher's Activity",
        "Students' Activity",
        "Teaching Aid",
    ]

    phase_rows = _phase_rows(lesson)

    aids = (
        getattr(lesson, "teaching_aids", "")
        or "-"
    ).strip()

    rows = [hdr]

    for index, (phase, mins, teacher, student) in enumerate(phase_rows):
        if index == 0:
            rows.append(
                [
                    date_value,
                    subtopic_value,
                    objective_value,
                    phase,
                    f"{mins}'",
                    teacher or "-",
                    student or "-",
                    aids,
                ]
            )
        else:
            rows.append(
                [
                    "",
                    "",
                    "",
                    phase,
                    f"{mins}'",
                    teacher or "-",
                    student or "-",
                    aids,
                ]
            )

    table_data = [
        [
            _pdf_paragraph(cell, styles["PDFTiny"])
            for cell in row
        ]
        for row in rows
    ]

    activity_table = Table(
        table_data,
        colWidths=[
            48,
            72,
            108,
            58,
            38,
            142,
            142,
            72,
        ],
        repeatRows=1,
    )

    activity_style = [
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (3, 1), (4, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),

        # ======================================================
        # IMPORTANT:
        # Date, Sub Topic and Objective appear ONE TIME only.
        # They span all four phase rows.
        # ======================================================
        ("SPAN", (0, 1), (0, 4)),
        ("SPAN", (1, 1), (1, 4)),
        ("SPAN", (2, 1), (2, 4)),
        ("VALIGN", (0, 1), (2, 4), "MIDDLE"),
    ]

    activity_table.setStyle(TableStyle(activity_style))

    story.append(activity_table)
    story.append(Spacer(1, 3))

    # ==========================================================
    # LOWER INFORMATION
    # ==========================================================

    assessment = (
        getattr(lesson, "assessment", "")
        or "-"
    ).strip()

    homework = (
        getattr(lesson, "homework", "")
        or "-"
    ).strip()

    reflection = (
        getattr(lesson, "reflection", "")
        or "-"
    ).strip()

    methodology = (
        getattr(lesson, "teaching_method", "")
        or "-"
    ).strip()

    lower_rows = [
        [
            _pdf_paragraph("Assessment", styles["PDFSmall"]),
            _pdf_paragraph(assessment, styles["PDFSmall"]),
            _pdf_paragraph("Homework", styles["PDFSmall"]),
            _pdf_paragraph(homework, styles["PDFSmall"]),
        ],
        [
            _pdf_paragraph("Reflection", styles["PDFSmall"]),
            _pdf_paragraph(reflection, styles["PDFSmall"]),
            _pdf_paragraph("Teaching Method", styles["PDFSmall"]),
            _pdf_paragraph(methodology, styles["PDFSmall"]),
        ],
    ]

    lower_table = Table(
        lower_rows,
        colWidths=[58, 205, 75, 200],
    )

    lower_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("BACKGROUND", (0, 0), (0, -1), colors.lightgrey),
                ("BACKGROUND", (2, 0), (2, -1), colors.lightgrey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )

    story.append(lower_table)
    story.append(Spacer(1, 3))

    # ==========================================================
    # SIGNATURE / APPROVAL FOOTER
    # ==========================================================

    footer_cells = []

    signatures = [
        (
            "Teacher",
            getattr(lesson, "teacher_signature", "") or "",
            getattr(lesson, "teacher_date", None),
        ),
        (
            "Department Head",
            getattr(lesson, "dept_head_signature", "") or "",
            getattr(lesson, "dept_head_date", None),
        ),
        (
            "VDA",
            getattr(lesson, "vda_signature", "") or "",
            getattr(lesson, "vda_date", None),
        ),
    ]

    for label, signature, signed_date in signatures:

        if label == "Teacher":

            footer_name = footer_teacher_name

        elif label == "Department Head":

            footer_name = footer_department_head_name

        elif label == "VDA":

            footer_name = footer_vda_name

        else:

            footer_name = "-"


        sig_text = (

            f"<b>{_pdf_escape(label)}</b><br/>"

            f"Name: {_pdf_escape(str(footer_name))}<br/>"

            f"Signature: "

            f"{_pdf_escape(signature) if signature else '____________________'}<br/>"

            f"Date: "

            f"{_pdf_escape(str(signed_date)) if signed_date else '____________________'}"

        )


        footer_cells.append(

            Paragraph(
                sig_text,
                styles["PDFFooter"],
            )
        )

    footer_table = Table(
        [footer_cells],
        colWidths=[220, 220, 220],
    )

    footer_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )

    story.append(footer_table)

    # ==========================================================
    # BUILD ONE PAGE
    # ==========================================================

    doc.build(story)

    buffer.seek(0)

    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/pdf",
    )

    response[
        "Content-Disposition"
    ] = f'attachment; filename="daily_lesson_plan_{pk}.pdf"'

    return response


@login_required

def monthly_work_pdf(request, pk):
    report=get_object_or_404(TeacherMonthlyWork,id=pk,teacher=request.user)
    styles=getSampleStyleSheet(); styles.add(ParagraphStyle(name="Small",parent=styles["BodyText"],fontSize=7.2,leading=9))
    buffer=BytesIO(); doc=SimpleDocTemplate(buffer,pagesize=A4,rightMargin=28,leftMargin=28,topMargin=64,bottomMargin=35,title=f"Monthly Teacher Work Report {pk}")
    story=[Paragraph("GABAASA RAAWWII HOJII KAN JI'AA",styles["Title"]),Spacer(1,5)]
    rows=[["Guyyaa",str(report.created_at.date())],["Maqaa Barsiisaa",request.user.get_full_name() or request.user.username],["Ji'a",report.month]]
    counts=[["Gosa hojii hojjetame","Safartuu","Karoora","Raawwii","%"],
            ["Karoora barnootaa", "Lak.", str(report.lesson_plans_completed), str(report.lesson_plans_completed), "100%"],
            ["Qormaata qophaa'e", "Lak.", str(report.exams_prepared), str(report.exams_prepared), "100%"],
            ["Madaallii sirreeffame", "Lak.", str(report.assessments_marked), str(report.assessments_marked), "100%"],
            ["Deeggarsa barattootaa", "Marsaa", str(report.student_support_sessions), str(report.student_support_sessions), "100%"],
            ["Hordoffii attendance", "Yeroo", str(report.attendance_followups), str(report.attendance_followups), "100%"],
            ["Raawwii DOW", "Lak.", str(report.dow_activities_completed), str(report.dow_activities_completed), "100%"]]
    t=Table([[ _pdf_paragraph(x,styles["BodyText"]) for x in r] for r in rows],colWidths=[155,355]); t.setStyle(TableStyle([("GRID",(0,0),(-1,-1),.45,colors.grey),("BACKGROUND",(0,0),(0,-1),colors.lightgrey),("VALIGN",(0,0),(-1,-1),"TOP")]))
    story += [t,Spacer(1,6),Table([[ _pdf_paragraph(x,styles["BodyText"]) for x in r] for r in counts],colWidths=[150,65,80,80,55],repeatRows=1,style=TableStyle([("GRID",(0,0),(-1,-1),.4,colors.grey),("BACKGROUND",(0,0),(-1,0),colors.lightgrey),("VALIGN",(0,0),(-1,-1),"TOP")])),Spacer(1,6)]
    detail=[["Milestone / Achievement",report.achievements or "-"],["Rakkoo",report.challenges or "-"],["Karoora Ji'a Itti Aanu",report.next_month_plan or "-"],["Ragaa / Evidence",report.evidence or "-"]]
    t=Table([[ _pdf_paragraph(x,styles["BodyText"]) for x in r] for r in detail],colWidths=[155,355]); t.setStyle(TableStyle([("GRID",(0,0),(-1,-1),.45,colors.grey),("BACKGROUND",(0,0),(0,-1),colors.lightgrey),("VALIGN",(0,0),(-1,-1),"TOP")]))
    story += [t,Spacer(1,8),_signature_table(styles,["Maqaa Barsiisaa","Maqaa H/Muummee"])]
    doc.build(story,onFirstPage=_pdf_page_decorator,onLaterPages=_pdf_page_decorator); buffer.seek(0)
    return HttpResponse(buffer.getvalue(),content_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="Monthly_Work_{pk}.pdf"'})





def dow_delete(request, pk):
    plan=get_object_or_404(DOWPlan,id=pk,teacher=request.user)
    if request.method=="POST": plan.delete(); messages.success(request,"DOW plan deleted.")
    return redirect("professional-home")


@login_required
def monthly_work_delete(request, pk):
    report=get_object_or_404(TeacherMonthlyWork,id=pk,teacher=request.user)
    if request.method=="POST": report.delete(); messages.success(request,"Monthly work report deleted.")
    return redirect("monthly-work")


@login_required
def teacher_assistant_page(request):
    if not (request.user.is_superuser or getattr(request.user,"role","") in ("ADMIN","TEACHER")): raise PermissionDenied
    teachers=Teacher.objects.select_related("user").order_by("user__first_name","user__last_name")
    assistants=TeacherAssistant.objects.select_related("teacher").all().order_by("teacher__first_name")
    if request.method=="POST":
        teacher=get_object_or_404(Teacher.objects.select_related("user"),id=request.POST.get("teacher"))
        TeacherAssistant.objects.update_or_create(teacher=teacher.user,defaults={"qualification":request.POST.get("qualification","").strip(),"specialization":request.POST.get("specialization","").strip(),"phone":request.POST.get("phone","").strip()})
        messages.success(request,"Teacher Assistant information saved."); return redirect("teacher-assistant-page")
    return render(request,"professional/teacher_assistant.html",{"teachers":teachers,"assistants":assistants})


@login_required
def teacher_assistant_delete(request, pk):
    if not (request.user.is_superuser or getattr(request.user,"role","")=="ADMIN"): raise PermissionDenied
    obj=get_object_or_404(TeacherAssistant,id=pk)
    if request.method=="POST": obj.delete(); messages.success(request,"Teacher Assistant record deleted.")
    return redirect("teacher-assistant-page")


@login_required
def annual_lesson_plan_delete(request, pk):
    plan = get_object_or_404(AnnualLessonPlan, id=pk, teacher=request.user)
    if request.method == "POST":
        plan.delete()
        messages.success(request, "Annual lesson plan deleted.")
    return redirect("professional-home")


# ============================================================
# SOURCE DATA MANAGEMENT
# Academic Calendar / Textbook / Teacher Guide
# ============================================================

@login_required
def academic_calendar_create(request):
    user = _teacher(request)

    if request.method == "POST":
        AcademicCalendar.objects.create(
            academic_year=request.POST.get("academic_year", "").strip(),
            semester=request.POST.get("semester", "I").strip(),
            month=request.POST.get("month", "").strip(),
            week=request.POST.get("week", "").strip(),
            start_date=parse_date(request.POST.get("start_date", "")),
            end_date=parse_date(request.POST.get("end_date", "")),
            title=request.POST.get("title", "").strip(),
            description=request.POST.get("description", "").strip(),
            teaching_days=int(request.POST.get("teaching_days") or 0),
            teaching_periods=int(request.POST.get("teaching_periods") or 0),
        )

        messages.success(
            request,
            "Academic Calendar saved successfully.",
        )

        return redirect("annual-lesson-plan-create")

    return render(
        request,
        "professional/academic_calendar_form.html",
    )


@login_required
def textbook_create(request):
    user = _teacher(request)

    subjects = Subject.objects.all().order_by("name")

    if request.method == "POST":
        # ------------------------------------------------------
        # ANNUAL POST ENTRY DIAGNOSTIC
        # ------------------------------------------------------
        # Annual only. This does NOT affect Weekly/Daily.
        print(
            "[ANNUAL POST ENTERED]",
            "subject=", request.POST.get("subject", ""),
            "classroom=", request.POST.get("classroom", ""),
            "academic_year=", request.POST.get("academic_year", ""),
            "periods_year=", request.POST.get("periods_year", ""),
            "periods_week=", request.POST.get("periods_week", ""),
            "textbook_file=", getattr(
                request.FILES.get("textbook_file"),
                "name",
                "",
            ),
            "teacher_guide_file=", getattr(
                request.FILES.get("teacher_guide_file"),
                "name",
                "",
            ),
            "save_plan=", bool(request.POST.get("save_plan")),
            "generate_ai=", bool(request.POST.get("generate_ai")),
            flush=True,
        )

        subject = get_object_or_404(
            Subject,
            id=request.POST.get("subject"),
        )

        Textbook.objects.create(
            subject=subject,
            grade=request.POST.get("grade", "").strip(),
            title=request.POST.get("title", "").strip(),
            authors=request.POST.get("authors", "").strip(),
            edition=request.POST.get("edition", "").strip(),
            academic_year=request.POST.get("academic_year", "").strip(),
            unit=request.POST.get("unit", "").strip(),
            chapter=request.POST.get("chapter", "").strip(),
            content=request.POST.get("content", "").strip(),
            page_range=request.POST.get("page_range", "").strip(),
            notes=request.POST.get("notes", "").strip(),
        )

        messages.success(
            request,
            "Textbook information saved successfully.",
        )

        return redirect("annual-lesson-plan-create")

    return render(
        request,
        "professional/textbook_form.html",
        {
            "subjects": subjects,
        },
    )


@login_required
def teacher_guide_create(request):
    user = _teacher(request)

    subjects = Subject.objects.all().order_by("name")

    if request.method == "POST":
        subject = get_object_or_404(
            Subject,
            id=request.POST.get("subject"),
        )

        TeacherGuide.objects.create(
            subject=subject,
            grade=request.POST.get("grade", "").strip(),
            academic_year=request.POST.get("academic_year", "").strip(),
            title=request.POST.get("title", "").strip(),
            unit=request.POST.get("unit", "").strip(),
            topic=request.POST.get("topic", "").strip(),
            guidance=request.POST.get("guidance", "").strip(),
            competencies=request.POST.get("competencies", "").strip(),
            suggested_methods=request.POST.get(
                "suggested_methods",
                "",
            ).strip(),
            suggested_aids=request.POST.get(
                "suggested_aids",
                "",
            ).strip(),
            assessment_guidance=request.POST.get(
                "assessment_guidance",
                "",
            ).strip(),
            notes=request.POST.get("notes", "").strip(),
        )

        messages.success(
            request,
            "Teacher Guide information saved successfully.",
        )

        return redirect("annual-lesson-plan-create")

    return render(
        request,
        "professional/teacher_guide_form.html",
        {
            "subjects": subjects,
        },
    )



# ============================================================
# FINAL ANNUAL SOURCE ENGINE
# ============================================================

def _annual_clean(value):
    if value is None:
        return ""
    value = str(value)
    value = value.replace("\xa0", " ")
    value = value.replace("\r", " ").replace("\n", " ")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _annual_has_field(obj, field_name):
    try:
        model = obj if hasattr(obj, "_meta") else obj.__class__
        return any(
            getattr(f, "name", None) == field_name
            for f in model._meta.get_fields()
        )
    except Exception:
        return False


def _annual_lines(text):
    """
    IMPORTANT:
    Preserve real PDF/text line boundaries.

    Do NOT call _annual_clean() on the complete text because that
    removes newlines and makes Unit/Subtopic/Period/Calendar parsing
    impossible.
    """
    text = str(text or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    result = []

    for raw_line in text.split("\n"):
        line = raw_line.replace("\xa0", " ")
        line = re.sub(r"[ \t]+", " ", line)
        line = line.strip()

        if line:
            result.append(line)

    return result


def _annual_page_range(text):
    m = re.search(
        r"\b(\d{1,4})\s*(?:-|–|—|to)\s*(\d{1,4})\b",
        str(text or ""),
        re.I,
    )
    if not m:
        return ""
    return f"{m.group(1)}-{m.group(2)}"


def _annual_unit(line):
    m = re.search(
        r"\bUNIT\s*[-:]?\s*(\d+)\b\s*(.*)$",
        str(line or ""),
        re.I,
    )
    if not m:
        return ""

    number = m.group(1)
    topic = _annual_clean(m.group(2))
    topic = re.sub(r"^[.\-:–—]+\s*", "", topic)

    return f"Unit {number}: {topic}" if topic else f"Unit {number}"


def _annual_subtopic(line):
    m = re.match(
        r"^\s*(\d+(?:\.\d+)+)\s*\.?\s*(.*)$",
        str(line or ""),
    )

    if not m:
        return ""

    code = m.group(1)
    name = _annual_clean(m.group(2))

    if not name:
        return ""

    return f"{code}. {name}"


def _annual_extract_text(uploaded_file, label=""):
    """
    ANNUAL ONLY.
    Extract text directly from an uploaded Annual PDF without creating an
    AnnualLessonPlan database object. This keeps the Annual parser independent
    from Subject/ClassRoom foreign-key requirements.
    """
    if not uploaded_file:
        return ""

    import os
    import subprocess
    import tempfile

    path = None
    try:
        path = getattr(uploaded_file, "path", None)

        if not path:
            suffix = os.path.splitext(getattr(uploaded_file, "name", "") or "")[1]
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                for chunk in uploaded_file.chunks():
                    tmp.write(chunk)
                path = tmp.name

        ext = os.path.splitext(path)[1].lower()

        if ext == ".pdf":
            try:
                result = subprocess.run(
                    ["pdftotext", "-layout", path, "-"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                    timeout=120,
                )
                extracted = (result.stdout or "").strip()
                if extracted:
                    print(
                        "[ANNUAL TEXTBOOK] pdftotext extracted",
                        len(extracted),
                        "characters",
                    )
                    return extracted
            except Exception as exc:
                print("[ANNUAL TEXTBOOK PDF EXTRACTION ERROR]", repr(exc))

        try:
            from professional.pdf_formats import _extract_pdf_text
            extracted = _extract_pdf_text(path) or ""
            if extracted:
                print(
                    "[ANNUAL TEXTBOOK] fallback PDF extraction",
                    len(extracted),
                    "characters",
                )
                return str(extracted).strip()
        except Exception as exc:
            print("[ANNUAL TEXTBOOK FALLBACK EXTRACTION ERROR]", repr(exc))

        return ""
    except Exception as exc:
        print("[ANNUAL TEXTBOOK EXTRACT ERROR]", repr(exc))
        return ""
    finally:
        try:
            if path and not getattr(uploaded_file, "path", None):
                os.unlink(path)
        except Exception:
            pass

def _annual_extract_uploaded_file(uploaded_file, user, subject, classroom):
    if not uploaded_file:
        return ""

    temp = None

    try:
        temp = AnnualLessonPlan(
            teacher=user,
            subject=subject,
            classroom=classroom,
            material_file=uploaded_file,
        )

        temp.save()

        text = extract_material_text(temp) or ""
        text = str(text).strip()

        return text

    except Exception as exc:
        print(
            "[ANNUAL UPLOAD EXTRACTION ERROR]",
            repr(exc),
        )
        return ""

    finally:
        try:
            if temp and getattr(temp, "pk", None):
                temp.delete()
        except Exception:
            pass

# ------------------------------------------------------------
# TEXTBOOK PARSER
# ------------------------------------------------------------




def _annual_parse_textbook(text, source_path=None):
    """
    ANNUAL ONLY.

    Extract Unit / Unit Content / Subtopic / Page from the
    textbook Table of Contents only.

    Important:
      - Subject independent.
      - Grade independent.
      - No Mathematics hard-code.
      - No textbook-body parsing.
      - Unit headings may be split across lines.
      - Topic codes may occur after OCR noise.
      - Topic titles may wrap onto the following line.
      - Printed TOC page number is preserved.
    """

    text = str(text or "")
    if not text.strip():
        print("[ANNUAL TOC PARSER] empty source")
        return []

    lines = text.splitlines()

    def clean(x):
        x = str(x or "")
        x = x.replace("\u00a0", " ")
        x = x.replace("\ufeff", "")
        x = re.sub(r"\s+", " ", x)
        return x.strip()

    def title_clean(x):
        x = clean(x)
        x = re.sub(r"\.{2,}", " ", x)
        x = re.sub(r"\s+", " ", x)
        return x.strip(" .:-–—")

    # ------------------------------------------------------------
    # Locate the FIRST real textbook Contents section.
    # Then stop at "Main Contents", which is where the textbook
    # body begins in the supplied PDF.
    # ------------------------------------------------------------
    contents_idx = None

    for i, raw in enumerate(lines):
        line = clean(raw)
        if re.fullmatch(
            r"(?:Table of )?Contents",
            line,
            re.IGNORECASE,
        ):
            contents_idx = i
            break

    if contents_idx is None:
        print("[ANNUAL TOC PARSER] Contents heading not found")
        return []

    toc_end = len(lines)

    for i in range(contents_idx + 1, len(lines)):
        line = clean(lines[i])
        if re.fullmatch(r"Main Contents", line, re.IGNORECASE):
            toc_end = i
            break

    toc_lines = lines[contents_idx + 1:toc_end]

    # ------------------------------------------------------------
    # Generic patterns.
    # ------------------------------------------------------------
    unit_re = re.compile(
        r"\bUnit\s*[-–—]?\s*(\d+)\b",
        re.IGNORECASE,
    )

    topic_re = re.compile(
        r"(?<![\d.])(\d+\.\d+(?:\.\d+)*)\s+(.+?)"
        r"(?:\.{2,}\s*|\s+)(\d+)\s*$"
    )

    topic_code_only_re = re.compile(
        r"(?<![\d.])(\d+\.\d+(?:\.\d+)*)\s+(.+)$"
    )

    page_end_re = re.compile(r"(\d+)\s*$")

    rows = []
    seen_codes = set()

    current_unit_no = None
    current_unit_title = ""

    pending_code = None
    pending_title = ""

    # ------------------------------------------------------------
    # Helper: extract Unit title from a Unit line.
    #
    # Examples:
    #   Unit 1 The Number System.................... 1
    #   Unit 3 Further on Sets                         105
    #   Unit 5 Geometry and Measurement ... 175
    # ------------------------------------------------------------
    def parse_unit_line(line):
        m = unit_re.search(line)
        if not m:
            return None, ""

        unit_no = int(m.group(1))

        rest = line[m.end():].strip()

        # Remove an eventual first page number at the end.
        rest = re.sub(r"\s*(?:\.{2,}\s*)?\d+\s*$", "", rest)

        # Remove accidental OCR punctuation.
        rest = title_clean(rest)

        # A Unit line should not itself contain a subtopic code.
        rest = re.sub(
            r"\b\d+\.\d+(?:\.\d+)*\b.*$",
            "",
            rest,
        ).strip()

        return unit_no, title_clean(rest)

    # ------------------------------------------------------------
    # Helper: add a complete topic row.
    # ------------------------------------------------------------
    def add_topic(code, title, page):
        nonlocal current_unit_no, current_unit_title

        if not current_unit_no:
            return

        code = clean(code)
        title = title_clean(title)
        page = clean(page)

        if not re.fullmatch(r"\d+\.\d+(?:\.\d+)*", code):
            return

        try:
            code_unit = int(code.split(".", 1)[0])
        except Exception:
            return

        # Topic must belong to current Unit.
        if code_unit != current_unit_no:
            return

        # We only want section/subtopic entries such as 1.1, 2.4, 7.3.
        # Deeper body/activity numbering is not expected in the TOC.
        if code.count(".") != 1:
            return

        if not title or not page:
            return

        if code in seen_codes:
            return

        rows.append({
            "semester": "",
            "month": "",
            "week": "",
            "date": "",
            "unit": f"Unit {current_unit_no}",
            "unit_content": current_unit_title,
            "subtopic": title,
            "page": page,
            "period": "",
            "specific_objective": "",
            "teaching_method": "",
            "teaching_aid": "",
            "evaluation": "",
            "_curriculum_code": code,
            "_source": "TEXTBOOK_TOC",
        })

        seen_codes.add(code)

    # ------------------------------------------------------------
    # Parse the TOC ONLY.
    # ------------------------------------------------------------
    for raw in toc_lines:
        line = clean(raw)

        if not line:
            continue

        # Ignore repeated Contents heading.
        if re.fullmatch(
            r"(?:Table of )?Contents",
            line,
            re.IGNORECASE,
        ):
            continue

        # --------------------------------------------------------
        # Unit heading.
        # --------------------------------------------------------
        if unit_re.search(line):
            unit_no, unit_title = parse_unit_line(line)

            if unit_no is not None:
                current_unit_no = unit_no

                if unit_title:
                    current_unit_title = unit_title

                pending_code = None
                pending_title = ""
                continue

        # --------------------------------------------------------
        # If a Unit title was separated from Unit number:
        #
        # Unit 1
        # The Number System.................... 1
        #
        # Accept the first non-topic line with a page.
        # --------------------------------------------------------
        if current_unit_no is not None and not pending_code:
            if not re.search(
                r"(?<![\d.])\d+\.\d+(?:\.\d+)*\b",
                line,
            ):
                pm = page_end_re.search(line)

                if pm:
                    candidate = title_clean(
                        line[:pm.start()]
                    )

                    if candidate:
                        # Only replace Unit Content if we do not
                        # already have one from the Unit line.
                        if not current_unit_title:
                            current_unit_title = candidate
                            continue

        # --------------------------------------------------------
        # IMPORTANT:
        # Search for topic code ANYWHERE in the line.
        #
        # This handles:
        #   Babylonian ... 1.2 The real number system ... 13
        #   U 3.1 Ways to describe sets ... 106
        # --------------------------------------------------------
        tm = topic_re.search(line)

        if tm and current_unit_no is not None:
            code = tm.group(1)
            topic_title = tm.group(2)
            page = tm.group(3)

            add_topic(code, topic_title, page)

            pending_code = None
            pending_title = ""
            continue

        # --------------------------------------------------------
        # Topic may wrap to another line:
        #
        # 2.1 Equations involving exponents and
        #     radicals .................................. 64
        #
        # 7.3 Addition and subtraction of vectors and
        #     multiplication of a vector by a scalar ... 299
        # --------------------------------------------------------
        if current_unit_no is not None:
            cm = topic_code_only_re.search(line)

            if cm:
                code = cm.group(1)

                try:
                    code_unit = int(code.split(".", 1)[0])
                except Exception:
                    code_unit = -1

                if (
                    code_unit == current_unit_no
                    and code.count(".") == 1
                ):
                    pending_code = code
                    pending_title = cm.group(2).strip()
                    continue

        # --------------------------------------------------------
        # Continue pending topic.
        # --------------------------------------------------------
        if pending_code:
            pm = page_end_re.search(line)

            if pm:
                page = pm.group(1)
                continuation = title_clean(
                    line[:pm.start()]
                )

                full_title = title_clean(
                    f"{pending_title} {continuation}"
                )

                add_topic(
                    pending_code,
                    full_title,
                    page,
                )

                pending_code = None
                pending_title = ""
                continue

            # Continue title if page has not arrived yet.
            if not re.search(
                r"(?<![\d.])\d+\.\d+(?:\.\d+)*\b",
                line,
            ):
                extra = title_clean(line)
                if extra:
                    pending_title = (
                        f"{pending_title} {extra}"
                    ).strip()

    # ------------------------------------------------------------
    # Final validation.
    # ------------------------------------------------------------
    final_rows = []

    for row in rows:
        code = clean(row.get("_curriculum_code"))
        unit = clean(row.get("unit"))
        unit_content = clean(row.get("unit_content"))
        subtopic = clean(row.get("subtopic"))
        page = clean(row.get("page"))

        if not re.fullmatch(
            r"\d+\.\d+",
            code,
        ):
            continue

        unit_no = code.split(".", 1)[0]

        if unit != f"Unit {unit_no}":
            continue

        if not unit_content:
            continue

        if not subtopic:
            continue

        if not re.fullmatch(r"\d+", page):
            continue

        final_rows.append(row)

    rows = final_rows

    print(
        "[ANNUAL TOC PARSER] rows=",
        len(rows),
        "units=",
        len({
            r.get("unit")
            for r in rows
        }),
    )

    return rows


def _annual_pedagogy_rows(rows, subject_name, grade):
    """
    Annual only.

    Protects all curriculum/source fields.
    AI may generate pedagogy only.
    No generic fallback is fabricated when AI is unavailable.
    """

    if not rows:
        return rows

    protected = [
        "semester",
        "month",
        "week",
        "date",
        "unit",
        "unit_content",
        "subtopic",
        "page",
        "period",
    ]

    try:
        from .pdf_formats import enrich_rows_with_ai

        generated = enrich_rows_with_ai(
            rows,
            subject=subject_name,
            grade=grade or "",
        )

        if generated:
            for old_row, new_row in zip(rows, generated):
                for key in protected:
                    new_row[key] = old_row.get(key, "")
            return generated

    except Exception as exc:
        print(
            "[ANNUAL PEDAGOGY AI ERROR]",
            repr(exc),
        )

    # IMPORTANT:
    # Do NOT fabricate annual pedagogical content.
    # Keep source values and blanks exactly as they are.
    for row in rows:
        for field in (
            "specific_objective",
            "teaching_method",
            "teaching_aid",
            "evaluation",
        ):
            row[field] = row.get(field) or ""

    return rows


def _annual_pdf_table(rows, styles):
    """
    Annual Lesson Plan PDF table only.
    Keeps all 13 columns readable in landscape A4.
    Does not affect Daily/Weekly Lesson Plan.
    """

    headers = [
        "Sem.",
        "Month",
        "Week",
        "Date",
        "Units",
        "Unit Content",
        "Subtopic",
        "Period",
        "Specific Objective",
        "Page",
        "Teaching Method",
        "Teaching Aid",
        "Evaluation",
    ]

    data = [headers]

    for row in rows:
        data.append([
            _pdf_paragraph(row.get("semester", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("month", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("week", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("date", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("unit", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("unit_content", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("subtopic", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("period", ""), styles["BodyText"]),
            _pdf_paragraph(
                row.get("specific_objective", ""),
                styles["BodyText"],
            ),
            _pdf_paragraph(row.get("page", ""), styles["BodyText"]),
            _pdf_paragraph(
                row.get("teaching_method", ""),
                styles["BodyText"],
            ),
            _pdf_paragraph(
                row.get("teaching_aid", ""),
                styles["BodyText"],
            ),
            _pdf_paragraph(
                row.get("evaluation", ""),
                styles["BodyText"],
            ),
        ])

    # A4 landscape usable width ≈ 770 pt.
    col_widths = [
        28,   # Sem
        45,   # Month
        30,   # Week
        58,   # Date
        45,   # Units
        75,   # Unit Content
        90,   # Subtopic
        35,   # Period
        130,  # Specific Objective
        35,   # Page
        65,   # Teaching Method
        60,   # Teaching Aid
        75,   # Evaluation
    ]

    table = LongTable(
        data,
        colWidths=col_widths,
        repeatRows=1,
        splitByRow=1,
        hAlign="LEFT",
    )

    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.45, colors.grey),

        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),

        ("TEXTCOLOR", (0, 0), (-1, 0), colors.black),

        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 6.5),

        ("FONTSIZE", (0, 1), (-1, -1), 6.2),

        ("LEADING", (0, 0), (-1, -1), 7.5),

        ("VALIGN", (0, 0), (-1, -1), "TOP"),

        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 0), (2, -1), "CENTER"),
        ("ALIGN", (3, 0), (3, -1), "CENTER"),
        ("ALIGN", (7, 0), (7, -1), "CENTER"),
        ("ALIGN", (9, 0), (9, -1), "CENTER"),

        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),

        ("WORDWRAP", (0, 0), (-1, -1), "LTR"),
    ]))

    return table
def _annual_online_school_calendar(
    periods_year="",
    periods_week="",
    semester1_start="",
    semester1_end="",
    semester2_start="",
    semester2_end="",
):
    """
    ANNUAL ONLY.

    Calendar authority:
        Semester / Month / Week / Date

    Date input:
        The Annual form may display Ethiopian Calendar dates,
        but the hidden submitted values are Gregorian YYYY-MM-DD.

    Output month names:
        September, October, November, December,
        January, February, March, April, May, June,
        July, August, September.

    Week:
        Counts actual teaching weeks only.
        Saturday/Sunday are excluded.
        Known national holiday dates are excluded.

    IMPORTANT:
        This function does NOT invent curriculum periods.
        Teacher Guide remains authoritative for Period.
    """

    from datetime import datetime, timedelta
    import re

    def clean(v):
        return str(v or "").strip()

    def parse_date(v):
        v = clean(v)
        if not v:
            return None

        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(v, fmt).date()
            except Exception:
                pass

        return None

    def month_name(d):
        return d.strftime("%B")

    # ------------------------------------------------------------
    # National Ethiopian-calendar holidays commonly affecting
    # school teaching days.
    #
    # Dates are represented in Gregorian because the submitted
    # semester boundaries are converted to Gregorian internally.
    # ------------------------------------------------------------

    holidays = set()

    try:
        import requests
        from bs4 import BeautifulSoup

        url = "https://temari.et/tools/school-calendar"
        response = requests.get(
            url,
            timeout=12,
            headers={
                "User-Agent": "Mozilla/5.0"
            },
        )

        if response.ok:
            text = BeautifulSoup(
                response.text,
                "html.parser",
            ).get_text(" ", strip=True)

            # Gregorian dates appearing on the calendar page.
            for item in re.findall(
                r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b",
                text,
            ):
                try:
                    y, mo, d = map(int, item)
                    holidays.add(
                        datetime(y, mo, d).date()
                    )
                except Exception:
                    pass

    except Exception as exc:
        print(
            "[ANNUAL CALENDAR ONLINE WARNING]",
            repr(exc),
        )

    # ------------------------------------------------------------
    # Semester boundaries.
    # ------------------------------------------------------------

    sem1_start = parse_date(semester1_start)
    sem1_end = parse_date(semester1_end)
    sem2_start = parse_date(semester2_start)
    sem2_end = parse_date(semester2_end)

    # Do not silently invent semester boundaries.
    if not sem1_start or not sem1_end:
        print("[ANNUAL CALENDAR] Semester I dates missing")
        return []

    if not sem2_start or not sem2_end:
        print("[ANNUAL CALENDAR] Semester II dates missing")
        return []

    if sem1_end < sem1_start:
        raise ValueError(
            "Semester I end date cannot be before start date."
        )

    if sem2_end < sem2_start:
        raise ValueError(
            "Semester II end date cannot be before start date."
        )

    # ------------------------------------------------------------
    # Build actual teaching weeks.
    # A week is created from teaching days only.
    # Week numbering continues through the academic year.
    # ------------------------------------------------------------

    result = []
    week_no = 0

    def build_semester(start_date, end_date, semester_name):
        nonlocal week_no

        current = start_date
        current_teaching_days = []

        while current <= end_date:
            weekday = current.weekday()

            # Monday-Friday only.
            is_weekday = weekday < 5
            is_holiday = current in holidays

            if is_weekday and not is_holiday:
                current_teaching_days.append(current)

            # Sunday closes the natural calendar week.
            if weekday == 6:
                if current_teaching_days:
                    week_no += 1

                    first_day = current_teaching_days[0]
                    last_day = current_teaching_days[-1]

                    result.append({
                        "semester": semester_name,
                        "month": month_name(first_day),
                        "week": f"Week {week_no}",
                        "date": (
                            f"{first_day.strftime('%d/%m/%Y')}"
                            f" - "
                            f"{last_day.strftime('%d/%m/%Y')}"
                        ),
                        "start_date": first_day.isoformat(),
                        "end_date": last_day.isoformat(),
                        "teaching_days": len(
                            current_teaching_days
                        ),
                        "period_capacity": (
                            len(current_teaching_days)
                            * (
                                int(float(periods_week))
                                if clean(periods_week)
                                else 0
                            )
                        ),
                    })

                current_teaching_days = []

            current += timedelta(days=1)

        # Semester may finish before Sunday.
        if current_teaching_days:
            week_no += 1

            first_day = current_teaching_days[0]
            last_day = current_teaching_days[-1]

            result.append({
                "semester": semester_name,
                "month": month_name(first_day),
                "week": f"Week {week_no}",
                "date": (
                    f"{first_day.strftime('%d/%m/%Y')}"
                    f" - "
                    f"{last_day.strftime('%d/%m/%Y')}"
                ),
                "start_date": first_day.isoformat(),
                "end_date": last_day.isoformat(),
                "teaching_days": len(
                    current_teaching_days
                ),
                "period_capacity": (
                    len(current_teaching_days)
                    * (
                        int(float(periods_week))
                        if clean(periods_week)
                        else 0
                    )
                ),
            })

    build_semester(
        sem1_start,
        sem1_end,
        "Semester One",
    )

    build_semester(
        sem2_start,
        sem2_end,
        "Semester Two",
    )

    # ------------------------------------------------------------
    # Semester period capacity.
    #
    # This is informational/calendar capacity.
    # It does NOT replace Teacher Guide periods.
    # ------------------------------------------------------------

    try:
        annual_periods = int(float(clean(periods_year)))
    except Exception:
        annual_periods = 0

    if annual_periods > 0:
        sem1_rows = [
            x for x in result
            if x["semester"] == "Semester One"
        ]

        sem2_rows = [
            x for x in result
            if x["semester"] == "Semester Two"
        ]

        sem1_capacity = sum(
            x.get("teaching_days", 0)
            for x in sem1_rows
        )

        sem2_capacity = sum(
            x.get("teaching_days", 0)
            for x in sem2_rows
        )

        total_capacity = sem1_capacity + sem2_capacity

        if total_capacity > 0:
            sem1_period_total = round(
                annual_periods
                * sem1_capacity
                / total_capacity
            )

            sem2_period_total = (
                annual_periods
                - sem1_period_total
            )
        else:
            sem1_period_total = 0
            sem2_period_total = annual_periods

        for row in sem1_rows:
            row["semester_period_total"] = sem1_period_total

        for row in sem2_rows:
            row["semester_period_total"] = sem2_period_total

    print(
        "[ANNUAL ETHIOPIAN CALENDAR]",
        "weeks=",
        len(result),
        "semester_I=",
        sum(
            1 for x in result
            if x["semester"] == "Semester One"
        ),
        "semester_II=",
        sum(
            1 for x in result
            if x["semester"] == "Semester Two"
        ),
    )

    return result

def _annual_universal_match_period(text, target):
    """
    Find Teacher Guide period using title/subtopic matching,
    never by hardcoded Unit number.
    """
    if not text or not target:
        return ""

    target_norm = _annual_universal_norm(target)

    if not target_norm:
        return ""

    lines = [str(x).strip() for x in str(text).splitlines() if str(x).strip()]

    best = ""
    best_score = 0

    for i, line in enumerate(lines):
        m = re.search(
            r"(?:periods?|period)\s*(?:allotted|allocated)?\s*[:\-]?\s*(\d+)",
            line,
            re.I
        )
        if not m:
            continue

        try:
            period = int(m.group(1))
        except Exception:
            continue

        if period <= 0:
            continue

        # Search a small source window before the period declaration.
        window = " ".join(lines[max(0, i - 8):i])
        norm_window = _annual_universal_norm(window)

        if target_norm == norm_window:
            return str(period)

        target_words = set(target_norm.split())
        window_words = set(norm_window.split())

        if not target_words:
            continue

        overlap = len(target_words & window_words)
        score = overlap / max(1, len(target_words))

        if score > best_score:
            best_score = score
            best = str(period)

    return best if best_score >= 0.55 else ""


# ============================================================
# END UNIVERSAL ANNUAL SOURCE RECOVERY
# ============================================================

def _annual_universal_norm(value):
    """Normalize curriculum titles for cross-edition matching."""
    value = str(value or "").casefold()
    value = re.sub(r"[^a-z0-9\u1200-\u137f]+", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()

def _annual_universal_source_recovery(text, source_path=None):
    """
    Subject-independent recovery parser.

    Authority:
      Textbook/source:
        Unit
        Unit Content
        Subtopic
        Page

    This parser intentionally does not hardcode:
      - subject
      - grade
      - number of units
      - academic year
      - dates
      - periods
    """
    if not text:
        return []

    rows = []

    def clean(x):
        x = str(x or "")
        x = re.sub(r"\s+", " ", x)
        return x.strip(" \t|:-")

    def page_number(x):
        m = re.search(r"\b(\d{1,4})\b", str(x or ""))
        return m.group(1) if m else ""

    current_unit = ""
    current_content = ""

    lines = str(text).splitlines()

    # Unit patterns:
    # Unit 1 Title
    # UNIT 1: Title
    # Unit One Title is deliberately left to source parser.
    unit_re = re.compile(
        r"^\s*unit\s+(\d+)\s*[:.\-]?\s*(.+?)\s*$",
        re.I
    )

    # Curriculum codes:
    # 1.1
    # 1.2
    # 2.1.1
    # 10.3
    topic_re = re.compile(
        r"^\s*(\d+(?:\.\d+){1,5})\s*[\.\-:]?\s+(.+?)\s*$"
    )

    page_re = re.compile(
        r"(?:page|p\.?)\s*[:.]?\s*(\d{1,4})\b",
        re.I
    )

    for raw in lines:
        line = clean(raw)
        if not line:
            continue

        # Ignore obvious page headers/footers.
        if re.fullmatch(r"(contents|table of contents|chapter contents)", line, re.I):
            continue

        um = unit_re.match(line)
        if um:
            current_unit = "Unit " + um.group(1)
            current_content = clean(um.group(2))
            continue

        tm = topic_re.match(line)
        if not tm:
            continue

        code = tm.group(1)
        title = clean(tm.group(2))

        # Reject lines that are clearly not curriculum topics.
        if len(title) < 3:
            continue

        low = title.casefold()

        if low in {
            "page", "pages", "period", "periods",
            "learning outcomes", "activities"
        }:
            continue

        # Page can be present on the same TOC line.
        pm = page_re.search(title)
        page = pm.group(1) if pm else ""

        if pm:
            title = clean(title[:pm.start()])

        # Some TOCs put the page as a final number.
        if not page:
            mm = re.search(r"\s+(\d{1,4})\s*$", title)
            if mm:
                candidate = int(mm.group(1))
                if 1 <= candidate <= 9999:
                    page = str(candidate)
                    title = clean(title[:mm.start()])

        # Determine unit from curriculum code dynamically.
        unit_no = code.split(".")[0]
        derived_unit = "Unit " + unit_no

        if current_unit:
            # Code-derived unit is preferred because different source
            # editions may renumber units.
            unit = derived_unit
        else:
            unit = derived_unit

        # Unit content remains source-derived.
        content = current_content

        rows.append({
            "code": code,
            "unit": unit,
            "unit_content": content,
            "subtopic": title,
            "unit_content": main_topic,
            "page_interval": page,
            "page": page,
        })

    # Deduplicate while preserving source order.
    out = []
    seen = set()

    for r in rows:
        key = (
            str(r.get("code", "")).casefold(),
            str(r.get("subtopic", "")).casefold(),
            str(r.get("page", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(r)

    return out

def _clean(value):
    """Safely normalize text used by the annual lesson-plan generator/PDF."""
    if value is None:
        return ""
    value = str(value)
    value = value.replace("\u00a0", " ")
    value = re.sub(r"[ 	]+", " ", value)
    value = re.sub(r"\n[ 	]+", "\n", value)
    return value.strip(" \t\r\n")

# ============================================================
# UNIVERSAL ANNUAL SOURCE RECOVERY
# ============================================================

def _annual_remove_subtopic_references(text):
    """
    Remove curriculum subtopic references accidentally included
    inside Annual General Objectives.

    IMPORTANT:
    - Keep the actual annual learning capability.
    - Remove only curriculum-structure references.
    - Do not change Unit / Unit Content / Subtopic source rows.
    - This function is used ONLY for General Objectives text.
    """
    if not isinstance(text, str):
        return ""

    value = re.sub(r"\s+", " ", text).strip()

    # Remove common numbering + subtopic names at the END.
    # Examples:
    #   : 1.1 Relations
    #   : 1.2 Functions
    #   - 1.1 Relations
    #   (1.1 Relations)
    #   : 2.3 Linear Equations
    value = re.sub(
        r"\s*(?:[:;\-–—]\s*|\(\s*)"
        r"\d+(?:\.\d+)+\s+"
        r"[A-Za-z][A-Za-z0-9 ,/&()'\-]*"
        r"\s*\)?\s*$",
        "",
        value,
        flags=re.I,
    )

    # Remove a final parenthesized curriculum reference.
    value = re.sub(
        r"\s*\(\s*\d+(?:\.\d+)+\s+"
        r"[A-Za-z][A-Za-z0-9 ,/&'\-]*\s*\)\s*$",
        "",
        value,
        flags=re.I,
    )

    # Remove common explicit curriculum-reference phrases
    # when they appear at the END of an objective.
    value = re.sub(
        r"\s*(?:based on|through|from|including|such as)"
        r"\s+(?:subtopic|topic|unit content|main topic)\s*[:\-]?\s*"
        r"\d+(?:\.\d+)+\s+"
        r"[A-Za-z][A-Za-z0-9 ,/&()'\-]*\s*$",
        "",
        value,
        flags=re.I,
    )

    # Remove trailing punctuation left after cleaning.
    value = re.sub(r"\s+([,.;:])", r"\1", value)
    value = value.rstrip(" ;:-–—")

    # Do not leave an incomplete sentence.
    if value and value[-1] not in ".!?":
        value += "."

    return value

def _annual_clean_general_objectives(objectives, max_items=15):
    """
    Annual General Objectives redundancy cleaner.

    Rules:
    - remove exact duplicates
    - remove near-duplicate objectives with the same meaning pattern
    - remove repeated boilerplate such as "By the end..." and
      "students will be able to"
    - keep subject/curriculum-specific wording
    - never invent a new curriculum capability
    - preserve the original order
    """
    import re
    from difflib import SequenceMatcher

    if not isinstance(objectives, (list, tuple)):
        return []

    cleaned = []
    seen_exact = set()

    boilerplate_patterns = [
        r"^\s*by the end of the academic year[,]?\s*",
        r"^\s*students will be able to\s+",
        r"^\s*learners will be able to\s+",
        r"^\s*students should be able to\s+",
        r"^\s*learners should be able to\s+",
    ]

    def normalize(value):
        value = re.sub(r"\s+", " ", str(value or "").strip())
        for pattern in boilerplate_patterns:
            value = re.sub(pattern, "", value, flags=re.I)
        value = re.sub(r"^\s*\d+\s*[\.\)\-:]\s*", "", value)
        value = re.sub(r"\s+", " ", value).strip()
        return value

    def tokens(value):
        words = re.findall(r"[a-zA-Z0-9]+", value.casefold())
        stop = {
            "the", "a", "an", "and", "or", "to", "of", "in", "on",
            "for", "with", "using", "appropriate", "relevant",
            "students", "learners", "will", "be", "able", "should",
            "can", "their"
        }
        return set(w for w in words if w not in stop and len(w) > 2)

    def too_similar(a, b):
        aa = a.casefold()
        bb = b.casefold()

        if aa == bb:
            return True

        ratio = SequenceMatcher(None, aa, bb).ratio()
        if ratio >= 0.84:
            return True

        ta = tokens(a)
        tb = tokens(b)

        if ta and tb:
            overlap = len(ta & tb) / max(1, min(len(ta), len(tb)))
            if overlap >= 0.78:
                return True

        return False

    for item in objectives:
        value = normalize(item)

        # FINAL CURRICULUM-STRUCTURE FILTER:
        # General Objectives must never contain individual
        # subtopic references such as "1.1 Relations".
        value = _annual_remove_subtopic_references(value)

        if not value:
            continue

        # Do not allow an objective to contain another objective
        # as a repeated sentence/phrase.
        exact_key = value.casefold().strip(" .;:")
        if exact_key in seen_exact:
            continue

        duplicate = False
        for previous in cleaned:
            if too_similar(value, previous):
                duplicate = True
                break

        if duplicate:
            continue

        seen_exact.add(exact_key)
        cleaned.append(value)

        if len(cleaned) >= max_items:
            break

    return cleaned

def annual_lesson_plan_create(request):
    """
    ANNUAL LESSON PLAN
    Manual curriculum source + AI pedagogy.

    Teacher enters:
        Unit
        Main Topic
        Subtopic
        Page Interval of Subtopic
        Period

    AI generates ONLY:
        specific_objective
        teaching_method
        teaching_aid
        evaluation

    Weekly/Daily lesson-plan code is untouched.
    """

    user = _teacher(request)

    subjects = Subject.objects.all().order_by("name")
    classrooms = ClassRoom.objects.all().order_by("grade", "name")

    subject = None
    classroom = None
    plan = None

    school_name = ""
    academic_year = ""
    periods_year = ""
    periods_week = ""
    duration = "45"
    topic = ""
    general_objectives = ""
    methodology = ""
    resources = ""
    evaluation = ""
    grade = ""

    row_dicts = []

    # =========================================================
    # GET
    # =========================================================
    if request.method != "POST":
        subject = subjects.first()
        classroom = classrooms.first()

        if classroom is not None:
            grade = str(
                getattr(classroom, "grade", "9") or "9"
            ).strip()

        try:
            latest = (
                AnnualLessonPlan.objects
                .filter(teacher=user)
                .order_by("-id")
                .first()
            )
        except Exception as exc:
            print("[ANNUAL GET ERROR]", repr(exc))
            latest = None

        if latest:
            school_name = str(
                getattr(latest, "school_name", "") or ""
            ).strip()

            academic_year = str(
                getattr(latest, "academic_year", "") or ""
            ).strip()

            periods_year = str(
                getattr(
                    latest,
                    "number_of_periods_year",
                    "",
                ) or ""
            ).strip()

            periods_week = str(
                getattr(
                    latest,
                    "number_of_periods_week",
                    "",
                ) or ""
            ).strip()

            duration = str(
                getattr(
                    latest,
                    "period_duration",
                    45,
                ) or 45
            ).strip()

            # ============================================================
            # ANNUAL GENERAL OBJECTIVE — GRADE/SUBJECT SAFE
            # ============================================================
            # Never reuse a previous Grade's general objective.
            # The objective may be loaded only when the latest saved plan
            # belongs to the SAME selected classroom/grade and subject.
            # Otherwise leave it blank so the current curriculum can
            # generate the correct objective during Generate/Save.
            # ============================================================
            latest_grade = ""
            current_grade = str(grade or "").strip()

            try:
                latest_classroom = getattr(latest, "classroom", None)
                latest_grade = str(
                    getattr(latest_classroom, "grade", "") or ""
                ).strip()
            except Exception:
                latest_grade = ""

            latest_subject_id = getattr(latest, "subject_id", None)
            current_subject_id = getattr(subject, "id", None)

            same_grade = (
                bool(current_grade)
                and bool(latest_grade)
                and current_grade.casefold() == latest_grade.casefold()
            )

            same_subject = (
                bool(current_subject_id)
                and bool(latest_subject_id)
                and int(current_subject_id) == int(latest_subject_id)
            )

            if same_grade and same_subject:
                general_objectives = str(
                    getattr(
                        latest,
                        "general_objectives",
                        "",
                    ) or ""
                ).strip()
            else:
                general_objectives = ""

            methodology = str(
                getattr(latest, "methodology", "") or ""
            ).strip()

            resources = str(
                getattr(latest, "resources", "") or ""
            ).strip()

            evaluation = str(
                getattr(latest, "evaluation", "") or ""
            ).strip()

            if latest.subject_id:
                subject = latest.subject

            if latest.classroom_id:
                classroom = latest.classroom
                grade = str(
                    getattr(
                        classroom,
                        "grade",
                        grade,
                    ) or grade
                ).strip()

            saved = getattr(
                latest,
                "units_topics",
                "",
            ) or ""

            if saved:
                try:
                    data = json.loads(saved)
                    if isinstance(data, list):
                        row_dicts = data
                except Exception as exc:
                    print(
                        "[ANNUAL SAVED ROW ERROR]",
                        repr(exc),
                    )

    # =========================================================
    # POST
    # =========================================================
    if request.method == "POST":

        subject = get_object_or_404(
            Subject,
            id=request.POST.get("subject"),
        )

        classroom_id = (
            request.POST.get("classroom") or ""
        ).strip()

        classroom = None

        if classroom_id.isdigit():
            classroom = get_object_or_404(
                ClassRoom,
                id=int(classroom_id),
            )

        grade = str(
            getattr(
                classroom,
                "grade",
                request.POST.get("grade", "9"),
            )
            if classroom
            else request.POST.get("grade", "9")
        ).strip() or "9"

        school_name = (
            request.POST.get("school_name")
            or getattr(user, "school_name", "")
            or ""
        ).strip()

        academic_year = (
            request.POST.get("academic_year") or ""
        ).strip()

        periods_year = (
            request.POST.get("periods_year")
            or request.POST.get(
                "number_of_periods_year"
            )
            or ""
        ).strip()

        periods_week = (
            request.POST.get("periods_week")
            or request.POST.get(
                "number_of_periods_week"
            )
            or ""
        ).strip()

        duration = (
            request.POST.get("duration")
            or request.POST.get("period_duration")
            or "45"
        ).strip()

        topic = (
            request.POST.get("topic")
            or subject.name
        ).strip()

        general_objectives = (
            request.POST.get(
                "general_objectives"
            ) or ""
        ).strip()

        methodology = (
            request.POST.get("methodology") or ""
        ).strip()

        resources = (
            request.POST.get("resources") or ""
        ).strip()

        evaluation = (
            request.POST.get("evaluation") or ""
        ).strip()

        # =====================================================
        # =====================================================
        # G-9 2018 ANNUAL CALENDAR-DRIVEN CURRICULUM
        # =====================================================
        # Teacher enters ONLY:
        #   school, teacher, grade, subject, academic year,
        #   semester dates, unit, content, subtopic, page, period.
        #
        # Semester / Month / Week / Date are generated here.
        # Source curriculum fields are never changed by AI.
        # =====================================================

        from datetime import datetime, timedelta

        # =====================================================
        # G-9 ANNUAL ETHIOPIAN CALENDAR
        # =====================================================
        # DD/MM/YYYY = Ethiopian Calendar input.
        # YYYY-MM-DD remains supported as Gregorian input.
        # Month column = English month names.
        # Week numbering restarts from Week 1 in every
        # Ethiopian month.
        # =====================================================

        _G9_ETH_MONTH_NAMES = {
            1: "September",
            2: "October",
            3: "November",
            4: "December",
            5: "January",
            6: "February",
            7: "March",
            8: "April",
            9: "May",
            10: "June",
            11: "July",
            12: "August",
            13: "Pagume",
        }

        def _g9_eth_leap(year):
            return int(year) % 4 == 0

        def _g9_eth_year_start(year):
            year = int(year)
            gy = year + 7
            # Ethiopian years divisible by 4 begin on Sep 12;
            # the other years begin on Sep 11.
            start_day = 12 if year % 4 == 0 else 11
            return datetime(gy, 9, start_day).date()

        def _g9_eth_to_greg(year, month, day):
            year = int(year)
            month = int(month)
            day = int(day)

            if month < 1 or month > 13:
                return None

            max_day = 30 if month <= 12 else (
                6 if _g9_eth_leap(year) else 5
            )

            if day < 1 or day > max_day:
                return None

            return _g9_eth_year_start(year) + timedelta(
                days=((month - 1) * 30) + (day - 1)
            )

        def _g9_greg_to_eth(gdate):
            if not gdate:
                return None

            eth_year = gdate.year - 7
            start = _g9_eth_year_start(eth_year)

            if gdate < start:
                eth_year -= 1
                start = _g9_eth_year_start(eth_year)

            delta = (gdate - start).days

            if delta < 0:
                return None

            month = (delta // 30) + 1
            day = (delta % 30) + 1

            if month > 13:
                return None

            return eth_year, month, day

        def _g9_eth_date_text(gdate):
            value = _g9_greg_to_eth(gdate)

            if not value:
                return ""

            year, month, day = value
            return f"{day:02d}/{month:02d}/{year}"

        def _g9_eth_month_name(gdate):
            value = _g9_greg_to_eth(gdate)

            if not value:
                return ""

            return _G9_ETH_MONTH_NAMES.get(value[1], "")

        def _g9_parse_date(value):
            value = (value or "").strip()

            # ISO date remains Gregorian for compatibility.
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                try:
                    return datetime.strptime(
                        value, "%Y-%m-%d"
                    ).date()
                except ValueError:
                    return None

            # Slash date is Ethiopian Calendar.
            m = re.fullmatch(
                r"(\d{1,2})/(\d{1,2})/(\d{4})",
                value,
            )

            if m:
                day = int(m.group(1))
                month = int(m.group(2))
                year = int(m.group(3))
                return _g9_eth_to_greg(year, month, day)

            return None

        def _g9_teaching_days(start_date, end_date):
            days = []

            if not start_date or not end_date:
                return days

            if end_date < start_date:
                return days

            d = start_date

            while d <= end_date:
                # Monday-Friday are teaching days.
                if d.weekday() < 5:
                    days.append(d)

                d += timedelta(days=1)

            return days

        def _g9_week_of_month(day):
            """
            Return the natural Monday-based teaching-week key.

            IMPORTANT:
            This is NOT a day-of-month week such as 1-7, 8-14, etc.
            A teaching week runs from Monday through Sunday.
            """
            if not day:
                return None

            return day - timedelta(days=day.weekday())

        def _g9_period_slots(days, periods_per_week):
            slots = []

            try:
                periods_per_week = max(
                    1,
                    int(periods_per_week or 1),
                )
            except Exception:
                periods_per_week = 1

            current_key = None
            used = 0
            week_no = 0

            for d in days:
                eth = _g9_greg_to_eth(d)

                if not eth:
                    continue

                eth_year, eth_month, eth_day = eth

                # Natural teaching week:
                # Monday-Sunday, independent of month boundaries.
                week_key = d - timedelta(days=d.weekday())
                key = (eth_year, week_key)

                if key != current_key:
                    current_key = key
                    week_no += 1
                    used = 0

                if used < periods_per_week:
                    slots.append({
                        "date": d,
                        "month": _G9_ETH_MONTH_NAMES.get(
                            eth_month, ""
                        ),
                        "week": week_no,
                        "eth_year": eth_year,
                        "eth_month": eth_month,
                        "eth_day": eth_day,
                    })

                    used += 1

            return slots

        # Semester dates entered by the teacher.
        # DD/MM/YYYY is Ethiopian Calendar.
        sem1_start = _g9_parse_date(
            request.POST.get("semester1_start", "")
        )

        sem1_end = _g9_parse_date(
            request.POST.get("semester1_end", "")
        )

        sem2_start = _g9_parse_date(
            request.POST.get("semester2_start", "")
        )

        sem2_end = _g9_parse_date(
            request.POST.get("semester2_end", "")
        )

# ANNUAL CURRICULUM INPUT TABLE
        # Unit / Main Topic / Subtopic / Page / Period
        # are entered directly by the teacher.
        #
        # These values are authoritative.
        # AI must never replace them.
        # ========================================================
        # ========================================================
        # FINAL ANNUAL INPUT -> GENERATED ROWS
        # ========================================================
        # Teacher-entered curriculum data is authoritative.
        # NEVER let AI or calendar generation replace:
        # unit / main_topic / subtopic / page_interval / period.
        # ========================================================

        # =========================================================
        # TEMPORARY ANNUAL INPUT POST DEBUG
        # =========================================================
        if request.method == "POST" and (
            request.POST.get("save_plan")
            or request.POST.get("generate_plan")
            or request.POST.get("generate_ai")
        ):
            print("\\n========== ANNUAL POST DEBUG ==========")
            print("save_plan:", request.POST.get("save_plan"))
            print("generate_plan:", request.POST.get("generate_plan"))
            print("generate_ai:", request.POST.get("generate_ai"))
            print("annual_input_unit:", request.POST.getlist("annual_input_unit[]"))
            print("annual_input_main_topic:", request.POST.getlist("annual_input_main_topic[]"))
            print("annual_input_subtopic:", request.POST.getlist("annual_input_subtopic[]"))
            print("annual_input_page:", request.POST.getlist("annual_input_page[]"))
            print("annual_input_period:", request.POST.getlist("annual_input_period[]"))
            print("========================================\\n")

        units = request.POST.getlist("annual_input_unit[]")
        main_topics = request.POST.getlist("annual_input_main_topic[]")
        subtopics = request.POST.getlist("annual_input_subtopic[]")
        pages = request.POST.getlist("annual_input_page[]")
        periods = request.POST.getlist("annual_input_period[]")

        source_rows = []

        row_count = max(
            len(units),
            len(main_topics),
            len(subtopics),
            len(pages),
            len(periods),
            0,
        )

        for i in range(row_count):
            unit = units[i].strip() if i < len(units) else ""
            main_topic = main_topics[i].strip() if i < len(main_topics) else ""
            subtopic = subtopics[i].strip() if i < len(subtopics) else ""
            page_interval = pages[i].strip() if i < len(pages) else ""
            period_raw = periods[i].strip() if i < len(periods) else ""

            # Ignore only a completely empty input row.
            if not any(
                [unit, main_topic, subtopic, page_interval, period_raw]
            ):
                continue

            try:
                period_value = int(float(period_raw))
            except (TypeError, ValueError):
                period_value = 0

            if period_value < 1:
                period_value = 1

            source_rows.append(
                {
                    "unit": unit,
                    "main_topic": main_topic,
                    "unit_content": main_topic,
                    "content": main_topic,
                    "subtopic": subtopic,
                    "page_interval": page_interval,
                    "page": page_interval,
                    "period": period_value,
                }
            )

        # --------------------------------------------------------
        # BUILD ONLY REAL TEACHING DAYS.
        # Annual calendar: period -> date -> week -> month.
        # Only Monday-Friday are used as teaching days.

        def _g9_teaching_days(start_date, end_date):
            days = []
            if not start_date or not end_date:
                return days

            d = start_date
            while d <= end_date:
                if d.weekday() < 5:
                    days.append(d)
                d += timedelta(days=1)

            return days

        def _g9_week_of_month(d):
            """
            Return the natural Monday-based teaching-week key.
            Never use day-of-month arithmetic for week numbering.
            """
            if not d:
                return None

            return d - timedelta(days=d.weekday())

        def _g9_period_slots(days, periods_per_week):
            slots = []
            periods_per_week = max(1, int(periods_per_week or 1))

            current_key = None
            used = 0
            week_no = 0

            for d in days:
                # Natural teaching week:
                # Monday-Sunday, independent of month boundaries.
                week_key = _g9_week_of_month(d)
                key = week_key

                if key != current_key:
                    current_key = key
                    week_no += 1
                    used = 0

                if used < periods_per_week:
                    slots.append({
                        "date": d,
                        "month": d.strftime("%B"),
                        "week": week_no,
                    })
                    used += 1

            return slots

        sem1_days = _g9_teaching_days(
            sem1_start,
            sem1_end,
        )
        sem2_days = _g9_teaching_days(
            sem2_start,
            sem2_end,
        )

        # ============================================================
        # DYNAMIC PERIODS PER WEEK
        # ============================================================
        # Teacher-entered periods/week is authoritative.
        # It may be 1, 2, 3, 4, or 5.
        # NEVER hardcode 4 or 5 here.
        # ============================================================
        try:
            _ppw = int(float(periods_week or 1))
        except (TypeError, ValueError):
            _ppw = 1

        # Valid school-week teaching capacity is dynamically limited
        # to 1..5 periods per week.
        _ppw = max(1, min(5, _ppw))

        print(
            "[ANNUAL DYNAMIC PERIODS/WEEK]",
            "periods_week=",
            _ppw,
        )

        sem1_slots = _g9_period_slots(
            sem1_days,
            _ppw,
        )
        sem2_slots = _g9_period_slots(
            sem2_days,
            _ppw,
        )

        # Preserve the exact curriculum period totals.
        source_total = 0
        for src in source_rows:
            try:
                source_total += max(
                    1,
                    int(float(src.get("period") or 1)),
                )
            except Exception:
                source_total += 1

        try:
            annual_total = int(float(periods_year or 0))
        except Exception:
            annual_total = 0

        total_period = source_total or annual_total

        # Split annual total between semesters according to
        # available teaching-period capacity.
        total_slots = len(sem1_slots) + len(sem2_slots)

        if total_period and total_slots:
            sem1_target = round(
                total_period
                * len(sem1_slots)
                / total_slots
            )
        else:
            sem1_target = total_period // 2

        sem1_indexes = set()
        running = 0

        for idx, src in enumerate(source_rows):
            try:
                rp = max(
                    1,
                    int(float(src.get("period") or 1)),
                )
            except Exception:
                rp = 1

            before = running
            after = running + rp

            if abs(after - sem1_target) <= abs(
                before - sem1_target
            ):
                sem1_indexes.add(idx)
                running = after
            else:
                break

        if source_rows and not sem1_indexes and sem1_slots:
            sem1_indexes.add(0)

        semester_slots = {
            "Sem. 1": sem1_slots,
            "Sem. 2": sem2_slots,
        }

        pointers = {
            "Sem. 1": 0,
            "Sem. 2": 0,
        }

        row_dicts = []

        for idx, src in enumerate(source_rows):
            semester = (
                "Sem. 1"
                if idx in sem1_indexes
                else "Sem. 2"
            )

            slots = semester_slots[semester]
            pointer = pointers[semester]

            try:
                required = max(
                    1,
                    int(float(src.get("period") or 1)),
                )
            except Exception:
                required = 1

            # ========================================================
            # ANNUAL DYNAMIC PERIOD ALLOCATION
            # ========================================================
            # periods/week is teacher-controlled and may be 1..5.
            #
            # A curriculum row may contain any number of periods.
            # If the row requires more periods than fit in one week,
            # continue it into the next available teaching week.
            #
            # IMPORTANT:
            # - No period is silently discarded.
            # - No hardcoded 4-period rule.
            # - No hardcoded 5-period rule.
            # - Semester / Month / Week / Date remain dynamic.
            # ========================================================

            row = dict(src)
            row["semester"] = semester

            remaining = required
            allocation = []
            search_pos = pointer

            while remaining > 0 and search_pos < len(slots):
                current_week = slots[search_pos]["week"]
                current_month = slots[search_pos]["month"]

                # All available teaching slots belonging to this
                # natural teaching week.
                week_block = []

                pos = search_pos
                while pos < len(slots):
                    item = slots[pos]

                    if (
                        item["week"] != current_week
                        or item["month"] != current_month
                    ):
                        break

                    week_block.append(item)
                    pos += 1

                if not week_block:
                    search_pos += 1
                    continue

                # Never allocate more than the remaining periods.
                take = min(remaining, len(week_block))

                allocation.extend(week_block[:take])
                remaining -= take

                # Continue from the next week.
                search_pos = pos

            if allocation and remaining == 0:
                pointers[semester] = search_pos

                first = allocation[0]["date"]
                last = allocation[-1]["date"]

                if first == last:
                    row["date"] = _g9_eth_date_text(first)
                else:
                    row["date"] = (
                        _g9_eth_date_text(first)
                        + " - "
                        + _g9_eth_date_text(last)
                    )

                # The row may span multiple weeks, but the curriculum
                # source fields remain unchanged. The displayed Week
                # identifies the starting teaching week.
                row["month"] = _g9_eth_month_name(allocation[0]["date"])
                row["week"] = "Week " + str(allocation[0]["week"])

                if len({item["week"] for item in allocation}) > 1:
                    print(
                        "[ANNUAL DYNAMIC PERIOD SPLIT]",
                        src.get("unit", ""),
                        "|",
                        src.get("subtopic", ""),
                        "| periods=",
                        required,
                        "| periods/week=",
                        _ppw,
                        "| weeks_used=",
                        len({item["week"] for item in allocation}),
                    )

            else:
                # No available teaching capacity remains in this
                # semester. Keep the source row, but mark its calendar
                # allocation clearly instead of inventing a date.
                row["date"] = "-"
                row["month"] = "-"
                row["week"] = "-"

                print(
                    "WARNING: insufficient teaching capacity in semester:",
                    src.get("unit", ""),
                    "|",
                    src.get("subtopic", ""),
                    "| periods=",
                    required,
                    "| periods/week=",
                    _ppw,
                    "| remaining=",
                    remaining,
                )

            # ========================================================
            # HARD SOURCE PROTECTION
            # ========================================================
            row["unit"] = src.get("unit", "")
            row["subtopic"] = src.get("subtopic", "")
            row["page_interval"] = src.get(
                "page_interval",
                src.get("page", ""),
            )
            row["page"] = src.get(
                "page",
                src.get("page_interval", ""),
            )
            row["period"] = src.get("period", "")

            row_dicts.append(row)

        # ============================================================
        # FINAL HARD SAFETY CHECK
        # ============================================================
        # No annual curriculum row is allowed to contain
        # "Week N - Week N+1".
        # ============================================================

        for _annual_row in row_dicts:
            _annual_week = str(
                _annual_row.get("week", "") or ""
            ).strip()

            if (
                _annual_week.startswith("Week ")
                and " - " in _annual_week
            ):
                print(
                    "ERROR: WEEK INTERVAL DETECTED:",
                    _annual_week,
                    "| unit=",
                    _annual_row.get("unit", ""),
                    "| subtopic=",
                    _annual_row.get("subtopic", ""),
                )
                raise ValueError(
                    "Annual curriculum row contains a week interval: "
                    + _annual_week
                )


        print(
            "G9 PERIOD ALLOCATION OK:",
            "Sem1 rows=",
            len([
                x for x in range(len(source_rows))
                if x in sem1_indexes
            ]),
            "Sem2 rows=",
            len([
                x for x in range(len(source_rows))
                if x not in sem1_indexes
            ]),
            "Periods/week=",
            _ppw,
            "Teaching slots=",
            total_slots,
        )

        # FINAL HARD LOCK BEFORE AI
        # ========================================================
        # Keep an immutable copy of teacher curriculum values.
        # Any AI result is allowed to fill pedagogical fields only.
        # ========================================================

        annual_curriculum_lock = [
            {
                "unit": r.get("unit", ""),
                "subtopic": r.get("subtopic", ""),
                "page_interval": r.get(
                    "page_interval",
                    r.get("page", ""),
                ),
                "period": r.get("period", 0),
            }
            for r in row_dicts
        ]

        # =====================================================
        # G-9 2018 ANNUAL CALENDAR MARKER
        # =====================================================
        # =====================================================
        # AI PEDAGOGICAL GENERATION
        # =====================================================
        # IMPORTANT:
        # Teacher-entered curriculum fields are authoritative.
        # =====================================================
        # ANNUAL SCHOLAR AI / LOCAL FALLBACK
        # =====================================================
        # Protected source fields:
        #   semester, month, week, date, unit, subtopic,
        #   page_interval/page, period.
        #
        # Generated fields:
        #   main_topic, specific_objective, teaching_method,
        #   teaching_aid, evaluation.
        #
        # If OPENAI_API_KEY is unavailable, a deterministic
        # scholar-style local generator is used so Annual Plan
        # generation does not depend on an API key.
        # =====================================================

        if (
            row_dicts
            and (
                request.POST.get("generate_ai")
                or request.POST.get("generate_plan")
            )
        ):
            try:
                def _annual_local_topic(subject_name, unit, subtopics):
                    subject_name = str(subject_name or "").strip()
                    unit = str(unit or "").strip()
                    text = " ".join(
                        str(x or "").strip()
                        for x in subtopics
                        if str(x or "").strip()
                    ).strip()

                    low = text.lower()

                    topic_map = {
                        "relation": "Relations and Functions",
                        "function": "Relations and Functions",
                        "set": "Sets and Set Operations",
                        "inequal": "Inequalities",
                        "equation": "Equations and Algebraic Expressions",
                        "trigon": "Trigonometry",
                        "polygon": "Regular Polygons",
                        "congru": "Congruency and Similarity",
                        "similar": "Congruency and Similarity",
                        "vector": "Two-Dimensional Vectors",
                        "statistic": "Statistics",
                        "probab": "Probability",
                        "geometry": "Geometry and Geometric Reasoning",
                        "number": "Number and Number Systems",
                        "algebra": "Algebraic Concepts and Procedures",
                        "measurement": "Measurement and Applications",
                    }

                    for key, value in topic_map.items():
                        if key in low:
                            return value

                    if unit:
                        return f"{subject_name} — {unit}"
                    if subject_name:
                        return f"{subject_name} — Main Content"
                    return "Main Subject Content"

                def _annual_local_generate(row, subject_name, grade):
                    unit = str(row.get("unit") or "").strip()
                    subtopic = str(row.get("subtopic") or "").strip()

                    topic = _annual_local_topic(
                        subject_name,
                        unit,
                        [subtopic],
                    )

                    st = subtopic.lower()

                    if any(x in st for x in (
                        "relation", "function", "set", "classif",
                        "represent", "concept", "definition",
                    )):
                        method = (
                            "Guided discovery, questioning, discussion, "
                            "and learner-centred worked examples"
                        )
                        aid = (
                            "Mathematics textbook, board, relation/function "
                            "tables, diagrams, and learner exercise sheets"
                        )
                    elif any(x in st for x in (
                        "solve", "equation", "inequal", "calculate",
                        "simplif", "factor",
                    )):
                        method = (
                            "Problem-based learning, guided practice, "
                            "peer discussion, and worked examples"
                        )
                        aid = (
                            "Mathematics textbook, board, worked-example "
                            "cards, and exercise sheets"
                        )
                    elif any(x in st for x in (
                        "trigon", "angle", "polygon", "geometry",
                        "construct", "congru", "similar",
                    )):
                        method = (
                            "Demonstration, guided discovery, collaborative "
                            "problem solving, and practical construction"
                        )
                        aid = (
                            "Mathematics textbook, ruler, protractor, "
                            "compass, diagrams, and board"
                        )
                    elif any(x in st for x in (
                        "vector", "coordinate", "graph",
                    )):
                        method = (
                            "Guided discovery, graphical representation, "
                            "peer learning, and problem solving"
                        )
                        aid = (
                            "Coordinate grid, vector diagrams, textbook, "
                            "board, ruler, and exercise sheets"
                        )
                    elif any(x in st for x in (
                        "statistic", "probab", "data", "mean",
                        "median", "mode",
                    )):
                        method = (
                            "Inquiry-based learning, data analysis, group "
                            "discussion, and practical problem solving"
                        )
                        aid = (
                            "Data tables, charts, textbook, calculator, "
                            "board, and learner worksheets"
                        )
                    else:
                        method = (
                            "Learner-centred discussion, guided discovery, "
                            "worked examples, and problem-solving activities"
                        )
                        aid = (
                            "Grade-level textbook, board, relevant diagrams, "
                            "and learner exercise sheets"
                        )

                    objective = (
                        f"By the end of the lesson, Grade {grade} learners "
                        f"will be able to explain the key concepts of "
                        f"{subtopic or topic}, represent or demonstrate them "
                        f"correctly, and apply the relevant procedure to "
                        f"solve appropriate problems."
                    )

                    evaluation = (
                        f"Ask learners to explain the main idea of "
                        f"{subtopic or topic}, demonstrate the required "
                        f"procedure, and solve one appropriate application "
                        f"problem; assess accuracy and reasoning."
                    )

                    return {
                        "main_topic": topic,
                        "specific_objective": objective,
                        "teaching_method": method,
                        "teaching_aid": aid,
                        "evaluation": evaluation,
                    }

                ai_rows = []
                for i, row in enumerate(row_dicts, start=1):
                    ai_rows.append({
                        "index": i,
                        "unit": row.get("unit", ""),
                        "subtopic": row.get("subtopic", ""),
                        "page_interval": row.get(
                            "page_interval",
                            row.get("page", ""),
                        ),
                        "period": row.get("period", ""),
                    })

                generated = []

                # First try the existing external AI when available.
                # If no API key / AI result exists, use local scholar
                # generation below.
                try:
                    prompt = f"""
You are an expert Ethiopian Grade {grade} {subject.name} teacher.

Generate scholar-level pedagogical support for an Annual Lesson Plan.

The following fields are AUTHORITATIVE and MUST NOT be changed:
semester, month, week, date, unit, subtopic, page_interval, period.

Generate ONLY:
main_topic,
specific_objective,
teaching_method,
teaching_aid,
evaluation.

MAIN TOPIC must be a concise curriculum-level topic derived from
the subject, unit and supplied subtopic.

Specific objectives must be measurable and directly related to the
exact subtopic.

Teaching method, teaching aid and evaluation must directly match
the exact subtopic and objective.

Keep the same row order. Do not invent curriculum rows.

Return ONLY valid JSON.

INPUT ROWS:
{json.dumps(ai_rows, ensure_ascii=False, indent=2)}
"""
                    result = _ai_generate(prompt)

                    if result:
                        text = str(result).strip()

                        if text.startswith("```"):
                            text = re.sub(
                                r"^```(?:json)?\s*|\s*```$",
                                "",
                                text,
                                flags=re.I | re.S,
                            ).strip()

                        if not text.startswith("["):
                            found = re.search(
                                r".*",
                                text,
                                flags=re.S,
                            )
                            if found:
                                text = found.group(0)

                        parsed = json.loads(text)

                        if isinstance(parsed, list):
                            generated = parsed

                except Exception as exc:
                    print(
                        "[ANNUAL EXTERNAL AI UNAVAILABLE]",
                        repr(exc),
                    )

                # Local scholar fallback guarantees generation without API.
                indexed = {}

                if isinstance(generated, list):
                    for item in generated:
                        if not isinstance(item, dict):
                            continue
                        try:
                            index = int(item.get("index"))
                        except (TypeError, ValueError):
                            continue
                        indexed[index] = item

                for i, row in enumerate(row_dicts, start=1):
                    local = _annual_local_generate(
                        row,
                        subject.name,
                        grade,
                    )

                    item = indexed.get(i)

                    if not isinstance(item, dict):
                        item = {}

                    # ============================================================
                    # HARD SOURCE PROTECTION: MAIN TOPIC
                    # ============================================================
                    # Main Topic / Unit Content entered by the teacher is
                    # AUTHORITATIVE. AI MUST NOT replace it.
                    #
                    # Save the teacher value before AI generation.
                    # ============================================================
                    teacher_main_topic = str(
                        row.get("main_topic")
                        or row.get("unit_content")
                        or row.get("content")
                        or ""
                    ).strip()

                    # AI generates pedagogical fields ONLY.
                    for field in (
                        "specific_objective",
                        "teaching_method",
                        "teaching_aid",
                        "evaluation",
                    ):
                        value = str(
                            item.get(field)
                            or local.get(field)
                            or ""
                        ).strip()

                        if value:
                            row[field] = value

                    # ============================================================
                    # RESTORE TEACHER-ENTERED MAIN TOPIC
                    # ============================================================
                    row["main_topic"] = teacher_main_topic
                    row["unit_content"] = teacher_main_topic
                    row["content"] = teacher_main_topic

                    # ============================================================
                    # HARD SOURCE PROTECTION: UNIT CONTENT
                    # ============================================================
                    # Unit Content/Main Topic entered by the teacher is authoritative.
                    # AI may generate the separate "main_topic" pedagogical field,
                    # but it MUST NEVER replace the teacher's Unit Content.
                    #
                    # Keep the exact POST value already stored in:
                    #     row["unit_content"]
                    #     row["content"]
                    #     row["main_topic"]  <- generated AI field only
                    # ============================================================
                    row["unit_content"] = str(
                        row.get("unit_content")
                        or row.get("content")
                        or ""
                    ).strip()

                    row["content"] = row["unit_content"]

                print(
                    "[ANNUAL SCHOLAR AI]",
                    "generated_rows=",
                    len(row_dicts),
                    "source_rows=",
                    len(row_dicts),
                )

            except Exception as exc:
                print(
                    "[ANNUAL SCHOLAR AI ERROR]",
                    repr(exc),
                )

        # =====================================================
        # GENERAL OBJECTIVE
        # ============================================================
        # SUBJECT-INDEPENDENT SCHOLARLY ANNUAL GENERAL OBJECTIVES
        #
        # IMPORTANT:
        # - Do NOT hardcode Mathematics or any other subject.
        # - Analyse the COMPLETE annual curriculum rows.
        # - General objectives are synthesized at YEAR/SUBJECT level.
        # - Specific objectives remain subtopic-specific below.
        # - Source curriculum fields are never modified here.
        # ============================================================

        if (
            True
            and row_dicts
            and (
                request.POST.get("generate_ai")
                or request.POST.get("generate_plan")
                or request.POST.get("save_plan")
            )
        ):
            try:
                # ----------------------------------------------------
                # 1. COLLECT THE COMPLETE ANNUAL CURRICULUM
                # ----------------------------------------------------
                curriculum_items = []
                seen_items = set()

                for r in row_dicts:
                    unit = str(r.get("unit", "") or "").strip()
                    main_topic = str(
                        r.get("main_topic", "")
                        or r.get("unit_content", "")
                        or r.get("content", "")
                        or ""
                    ).strip()
                    subtopic = str(r.get("subtopic", "") or "").strip()
                    page = str(
                        r.get("page_interval", "")
                        or r.get("page", "")
                        or ""
                    ).strip()

                    if not (unit or main_topic or subtopic):
                        continue

                    key = (
                        unit.lower(),
                        main_topic.lower(),
                        subtopic.lower(),
                    )

                    if key in seen_items:
                        continue

                    seen_items.add(key)

                    curriculum_items.append({
                        "unit": unit,
                        "main_topic": main_topic,
                        "subtopic": subtopic,
                        "page": page,
                    })

                # ----------------------------------------------------
                # 2. BUILD A CURRICULUM SUMMARY FOR AI
                # ----------------------------------------------------
                curriculum_text = []

                for item in curriculum_items:
                    parts = []

                    if item["unit"]:
                        parts.append("Unit: " + item["unit"])

                    if item["main_topic"]:
                        parts.append("Main Topic: " + item["main_topic"])

                    if item["subtopic"]:
                        parts.append("Subtopic: " + item["subtopic"])

                    if item["page"]:
                        parts.append("Page: " + item["page"])

                    if parts:
                        curriculum_text.append(" | ".join(parts))

                curriculum_summary = "\n".join(curriculum_text)

                # ----------------------------------------------------
                # 3. SUBJECT-INDEPENDENT LOCAL SCHOLAR FALLBACK
                #
                # Generate curriculum-style general objectives directly from
                # the imported curriculum. No subject-specific topic list is
                # hardcoded here.
                # ------------------------------------------------------------

                def _go_clean_unique(values):
                    result = []
                    seen = set()

                    for value in values:
                        value = re.sub(r"\\s+", " ", str(value or "").strip())
                        if not value:
                            continue

                        # Remove trailing punctuation only.
                        value = value.rstrip(" .;:")

                        key = value.casefold()
                        if key in seen:
                            continue

                        seen.add(key)
                        result.append(value)

                    return result


                def _go_sentence_case(text):
                    text = re.sub(r"\\s+", " ", str(text or "").strip())
                    if not text:
                        return ""

                    text = text.rstrip(" .;:")

                    # Keep original terminology; only normalize the first character.
                    return text[:1].lower() + text[1:]


                def _go_extract_concept(text):
                    """
                    Extract the actual curriculum concept instead of inventing
                    a subject-specific replacement.
                    """
                    text = re.sub(r"\\s+", " ", str(text or "").strip())
                    if not text:
                        return ""

                    # Remove common curriculum numbering.
                    text = re.sub(
                        r"^\\s*(?:unit\\s*)?[0-9]+(?:\\.[0-9]+)*[.)]?[\\s:-]*",
                        "",
                        text,
                        flags=re.I,
                    )

                    # Remove common section labels while preserving the concept.
                    text = re.sub(
                        r"^\\s*(?:topic|subtopic|main topic|content|"
                        r"learning outcome|competency)\\s*[:.-]?\\s*",
                        "",
                        text,
                        flags=re.I,
                    )

                    return text.strip(" .;:")


                def _go_objectives_from_concept(concept):
                    """
                    Create concise observable objectives from the wording of
                    one curriculum concept.

                    The function is deliberately subject-independent.
                    """
                    concept = _go_extract_concept(concept)
                    if not concept:
                        return []

                    low = concept.casefold()
                    x = _go_sentence_case(concept)

                    out = []

                    # If the curriculum itself already expresses an action, preserve
                    # that action instead of inventing another unrelated action.
                    action_patterns = [
                        (
                            r"^define\\b|^definition\\b",
                            "Define " + x
                        ),
                        (
                            r"^explain\\b|^explanation\\b|^describe\\b",
                            "Explain " + x
                        ),
                        (
                            r"^identify\\b",
                            "Identify " + x
                        ),
                        (
                            r"^classif\\w*\\b|^type\\b|\\btypes\\b",
                            "Classify and distinguish " + x
                        ),
                        (
                            r"^compare\\b|^contrast\\b",
                            "Compare and contrast " + x
                        ),
                        (
                            r"^calculate\\b|^compute\\b|^determine\\b",
                            "Calculate and determine " + x
                        ),
                        (
                            r"^solve\\b|\\bsolving\\b",
                            "Solve problems involving " + x
                        ),
                        (
                            r"^apply\\b|\\bapplication\\b",
                            "Apply knowledge of " + x
                        ),
                        (
                            r"^represent\\b|\\brepresentation\\b",
                            "Represent and interpret " + x
                        ),
                        (
                            r"^interpret\\b",
                            "Interpret " + x
                        ),
                        (
                            r"^analy[sz]e\\b|\\banaly[sz]is\\b",
                            "Analyze " + x
                        ),
                        (
                            r"^investigate\\b|\\binvestigation\\b",
                            "Investigate " + x
                        ),
                        (
                            r"^construct\\b|\\bconstruction\\b",
                            "Construct " + x
                        ),
                        (
                            r"^justify\\b|\\bjustification\\b|\\bproof\\b",
                            "Justify conclusions related to " + x
                        ),
                    ]

                    for pattern, objective in action_patterns:
                        if re.search(pattern, low):
                            out.append(objective)
                            return _go_clean_unique(out)

                    # Generic concept detection. These conditions are based only on
                    # wording found in the imported curriculum.
                    if re.search(
                        r"\\b(operation|operations|formula|formulas|equation|"
                        r"equations|calculation|procedure|procedures|method|methods)\\b",
                        low,
                    ):
                        out.append("Perform appropriate procedures involving " + x)

                    if re.search(
                        r"\\b(problem|problems|application|applications)\\b",
                        low,
                    ):
                        out.append("Apply knowledge of " + x + " to solve relevant problems")

                    if re.search(
                        r"\\b(graph|graphs|diagram|diagrams|chart|charts|"
                        r"table|tables|representation|representations)\\b",
                        low,
                    ):
                        out.append("Represent and interpret " + x)

                    if re.search(
                        r"\\b(data|statistics|probability|measurement|experiment|"
                        r"experiments|investigation|investigations)\\b",
                        low,
                    ):
                        out.append("Analyze and interpret information related to " + x)

                    if re.search(
                        r"\\b(proof|prove|justify|justification|reasoning|"
                        r"argument|arguments)\\b",
                        low,
                    ):
                        out.append("Justify conclusions related to " + x)

                    if re.search(
                        r"\\b(compare|contrast|similar|similarity|difference|"
                        r"distinguish|classification|types|kinds)\\b",
                        low,
                    ):
                        out.append("Compare, distinguish and classify " + x)

                    # Default: concept-level objective, grounded directly in the
                    # curriculum wording.
                    if not out:
                        out.append("Explain the key concepts and relationships of " + x)

                    return _go_clean_unique(out)


                units = _go_clean_unique(
                    [row.get("unit", "") for row in curriculum_items]
                )

                topics = _go_clean_unique(
                    [row.get("main_topic", "") for row in curriculum_items]
                )

                subtopics = _go_clean_unique(
                    [row.get("subtopic", "") for row in curriculum_items]
                )

                unit_text = "; ".join(units[:40])
                topic_text = "; ".join(topics[:80])
                subtopic_text = "; ".join(subtopics[:120])

                local_objectives = []

                # ------------------------------------------------------------
                # IMPORTANT:
                # Build objectives from the COMPLETE imported curriculum.
                # Do not use a Mathematics-only list.
                # ------------------------------------------------------------

                for row in curriculum_items:
                    subtopic = str(row.get("subtopic", "") or "").strip()
                    main_topic = str(row.get("main_topic", "") or "").strip()

                    # Remove source-document planning instructions.
                    forbidden = (
                        "list of each unit",
                        "list of of each unit",
                        "suggested teaching aids of each unit",
                        "expected students' competencies",
                        "expected students competencies",
                        "elaborated presentation of each main topic",
                        "focusing on the following",
                    )

                    def valid_curriculum_text(value):
                        value = " ".join(str(value or "").split())
                        if not value:
                            return ""
                        low = value.casefold()
                        if any(item in low for item in forbidden):
                            return ""
                        return value.strip()

                    main_topic = valid_curriculum_text(main_topic)
                    subtopic = valid_curriculum_text(subtopic)

                    # Use BOTH Unit Content/Main Topic and Subtopic.
                    if main_topic and subtopic:
                        concept = main_topic + ": " + subtopic
                    else:
                        concept = subtopic or main_topic

                    if not concept:
                        continue

                    local_objectives.extend(
                        _go_objectives_from_concept(concept)
                    )

                # If subtopics are missing, fall back to main topics.
                if not local_objectives:
                        for topic in topics:
                            local_objectives.extend(
                                _go_objectives_from_concept(topic)
                            )

                # If only units exist, use those actual units.
                if not local_objectives:
                        for unit in units:
                            concept = _go_extract_concept(unit)
                            if concept:
                                local_objectives.append(
                                    "Explain the key concepts and relationships of "
                                    + _go_sentence_case(concept)
                                )

                local_objectives = _go_clean_unique(local_objectives)

                # Keep the list concise but allow enough objectives to represent
                # genuinely different capabilities in a complete annual curriculum.
                local_objectives = local_objectives[:20]

# 4. AI: SYNTHESIZE OVERALL YEAR-END SUBJECT OUTCOMES
                # ----------------------------------------------------
                #
                # The AI must analyse the COMPLETE annual curriculum first.
                # General objectives describe what learners should know,
                # understand and be able to do AFTER COMPLETING THE WHOLE
                # SUBJECT FOR THE ACADEMIC YEAR.
                #
                # This is intentionally SUBJECT-INDEPENDENT.
                # No Mathematics/topic-specific objective map is used.
                # ----------------------------------------------------
                subject_name = str(
                    getattr(subject, "name", subject) or ""
                ).strip()

                general_prompt = f"""
You are an experienced secondary-school curriculum specialist,
teacher educator and academic curriculum expert.

Prepare the GENERAL OBJECTIVES for the COMPLETE ANNUAL LESSON PLAN.

SUBJECT: {subject_name}
GRADE/LEVEL: {grade}

The COMPLETE ANNUAL CURRICULUM supplied below is the authoritative
evidence base.

First analyse ALL supplied curriculum items together. Consider all
units, unit contents, subtopics, skills, procedures, applications
and their sequence before producing the final objectives.

The objectives must describe what students should know, understand
and be able to do after completing the whole subject for the academic
year.

IMPORTANT STYLE:

The result must resemble an official school curriculum-style list.

First return ONE separate heading:

"After Completing Grade {grade} {subject_name}, students will be able to:"

Then return concise learner capabilities.

Use direct observable verbs appropriate to the actual subject, such as:

Define
Explain
Describe
Identify
Classify
Compare
Distinguish
Represent
Perform
Calculate
Apply
Solve
Construct
Analyse
Interpret
Investigate
Demonstrate
Justify
Evaluate
Create

These verbs are examples only. Use only capabilities genuinely
supported by the supplied curriculum.

CONTENT REQUIREMENTS:

1. Analyse the COMPLETE annual curriculum before generating the list.

2. Cover important distinct knowledge, concepts, skills, procedures,
   applications and learner capabilities represented across the
   complete curriculum.

3. Important capabilities from different major units may appear as
   separate objectives when they are genuinely distinct.

4. Do NOT mechanically create one objective for every subtopic.

5. Do NOT simply copy Unit names, Unit Content names or Subtopic names.

6. SUBTOPICS ARE INPUT EVIDENCE ONLY.
   Subtopics may be analyzed internally to identify broader learning
   capabilities, but their names must NOT appear as a list in the final
   General Objectives.

7. NEVER WRITE GENERAL OBJECTIVES AS A SUBTOPIC LIST.
   Do not produce an objective such as "learners will understand A, B,
   C and D" when A, B, C and D are merely curriculum subtopic names.

8. ABSTRACT THE LEARNING CAPABILITY.
   Replace individual subtopic references with the broader capability
   learners develop from them. For example, describe reasoning,
   representation, problem solving, interpretation, application,
   communication, construction, analysis or evaluation when those
   capabilities are genuinely supported by the curriculum.

9. GENERAL OBJECTIVES MUST BE BROADER THAN LESSON OBJECTIVES.
   Do not describe a single lesson, single subtopic, single procedure,
   textbook page or individual classroom activity.

10. DO NOT MENTION THE CURRICULUM STRUCTURE.
    The final objectives must not say "through Unit 1", "through the
    following subtopics", "across Unit 1 to Unit 7", or similar wording.

11. DO NOT ENUMERATE CONTENT NAMES.
    Unit names, Unit Content names, Main Topic names and Subtopic names
    are source evidence only. They must not be enumerated in the final
    General Objectives.

12. EACH OBJECTIVE MUST EXPRESS A DISTINCT ANNUAL CAPABILITY.
    Combine closely related capabilities rather than repeating them with
    different content names.

13. KEEP THE OBJECTIVES CONCISE.
    Each objective should normally be one clear sentence expressing one
    broad annual learning outcome.

14. DO NOT ADD FILLER.
    Do not add generic statements merely to increase the number of
    objectives. Every objective must be supported by the supplied
    curriculum.

15. FINAL CHECK BEFORE OUTPUT:
    Confirm that the final objectives contain no copied list of
    subtopics, no Unit list, no Page references, no Period references,
    and no Month/Week/Date references.
   Convert curriculum content into meaningful learner capabilities.

6. Every objective must be supported by the supplied curriculum.

7. Do NOT invent topics, knowledge, skills or applications absent from
   the supplied curriculum.

8. Do NOT use a subject-specific hardcoded template.

9. The same logic must work for Mathematics, English, Biology,
   Chemistry, Physics, History, Geography, ICT, languages,
   social sciences, practical subjects and other subjects.

10. Do NOT use empty wording such as:
    "understand the subject"
    "know everything about the subject"
    "learn the topics"

11. Normally produce approximately 12 to 20 concise objectives when
    the curriculum contains enough distinct capabilities.

12. If the curriculum genuinely contains fewer distinct capabilities,
    do not invent additional objectives just to reach 12.

13. Do not repeat "By the end of the academic year" before every
    objective.

14. Keep objectives concise, professional and suitable for an official
    school annual lesson plan.

15. Do not mention AI, prompts, curriculum analysis or these
    instructions in the final objectives.

16. Do not change, rewrite or invent any curriculum source field.


17. GENERAL OBJECTIVES MUST NOT LIST SUBTOPICS.
    Do not write, enumerate, copy, or reproduce individual subtopic
    names from the annual curriculum inside the General Objectives.

18. GENERAL OBJECTIVES MUST NOT BE A CONTENT DISTRIBUTION.
    Do not list Unit 1, Unit 2, Unit 3, Unit Content, Main Topic,
    Subtopic, Page, Period, Month, Week, or Date as objectives.

19. DO NOT COPY CURRICULUM ROW TEXT.
    General Objectives must be synthesized from the capabilities,
    knowledge, skills, reasoning, application and mathematical practices
    represented across the complete annual curriculum. Do not copy
    individual curriculum-row wording.

20. DO NOT NAME INDIVIDUAL SUBTOPICS.
    Even when a subtopic is important, express the broader learner
    capability developed through that content rather than naming the
    subtopic itself.

21. DO NOT USE UNIT LISTS.
    Never produce wording such as "through Unit 1, Unit 2, Unit 3..."
    or any similar list of units/topics.

22. DO NOT USE PAGE OR PERIOD REFERENCES.
    General Objectives are annual learning outcomes, not scheduling
    information. Never mention textbook pages, periods, dates, weeks,
    months or semester allocation.

23. CONSOLIDATE RELATED CONTENT.
    If several subtopics develop the same learner capability, combine
    them into one stronger annual objective instead of creating one
    objective for each subtopic.

24. GENERAL OBJECTIVES MUST DESCRIBE LEARNER CAPABILITIES.
    Focus on what learners will be able to understand, reason about,
    apply, represent, solve, communicate, investigate, interpret,
    justify, model or evaluate after completing the annual programme.

25. DO NOT TURN SPECIFIC OBJECTIVES INTO GENERAL OBJECTIVES.
    General objectives must be broader than individual lesson objectives
    and must represent the annual programme as a whole.

26. DO NOT REPEAT THE SAME CAPABILITY.
    Do not create separate objectives that differ only because they use
    different subtopic names or slightly different wording.

27. DO NOT INVENT CONTENT.
    Use only capabilities supported by the complete supplied annual
    curriculum. Do not add mathematical topics or skills that are not
    represented by the curriculum.

28. DO NOT WRITE SUBTOPIC NAMES EVEN AS EXAMPLES.
    The final General Objectives must contain no copied list of
    curriculum subtopics.

29. OUTPUT ONLY SCHOLARLY ANNUAL OUTCOMES.
    The final objectives must read like official school annual learning
    outcomes, not like a syllabus, table of contents, lesson sequence,
    weekly plan, or content distribution.

30. One concise heading only. Do not repeat "By the end of the academic
    year" before individual objectives.

RETURN ONLY VALID JSON IN THIS EXACT STRUCTURE:

{{
  "heading": "After Completing Grade {grade} {subject_name}, students will be able to:",
  "objectives": [
    "Define ...",
    "Explain ...",
    "Apply ..."
  ]
}}

COMPLETE ANNUAL CURRICULUM:
{curriculum_summary}
"""

                ai_general = _ai_generate(general_prompt)

                # ----------------------------------------------------
                # 5. PARSE AI RESULT SAFELY
                # ----------------------------------------------------
                ai_objectives = []
                ai_heading = ""

                if ai_general:
                    raw = str(ai_general).strip()
                    parsed = None

                    try:
                        parsed = json.loads(raw)
                    except Exception:
                        cleaned = re.sub(
                            r"^```(?:json)?\s*",
                            "",
                            raw,
                            flags=re.I,
                        )
                        cleaned = re.sub(
                            r"\s*```$",
                            "",
                            cleaned,
                            flags=re.I,
                        )

                        try:
                            parsed = json.loads(cleaned)
                        except Exception:
                            parsed = None

                    if isinstance(parsed, dict):
                        ai_heading = re.sub(
                            r"\s+",
                            " ",
                            str(parsed.get("heading") or "").strip(),
                        )

                        candidate = parsed.get("objectives", [])

                        if isinstance(candidate, list):
                            for item in candidate:
                                value = re.sub(
                                    r"\s+",
                                    " ",
                                    str(item or "").strip(),
                                )

                                if not value:
                                    continue

                                # Do not allow the heading itself
                                # to become an objective.
                                if (
                                    ai_heading
                                    and value.casefold()
                                    == ai_heading.casefold()
                                ):
                                    continue

                                # Remove accidental numbering.
                                value = re.sub(
                                    r"^\s*\d+[.\)\-:]\s*",
                                    "",
                                    value,
                                ).strip()

                                if value:
                                    ai_objectives.append(value)

                # ----------------------------------------------------
                # 6. SELECT AI OUTPUT OR CURRICULUM-GROUNDED FALLBACK
                # ----------------------------------------------------
                final_objectives = []
                final_seen = set()

                source_objectives = (
                    ai_objectives
                    if ai_objectives
                    else local_objectives
                )

                for obj in source_objectives:
                    obj = re.sub(
                        r"\s+",
                        " ",
                        str(obj or "").strip(),
                    )

                    if not obj:
                        continue

                    if (
                        ai_heading
                        and obj.casefold()
                        == ai_heading.casefold()
                    ):
                        continue

                    key = obj.casefold()

                    if key in final_seen:
                        continue

                    final_seen.add(key)
                    final_objectives.append(obj)

                # ----------------------------------------------------
                # 6B. REMOVE SEMANTIC REDUNDANCY
                # ----------------------------------------------------
                # Exact duplicate removal alone is not enough.
                # Objectives with different wording but essentially the
                # same capability must not appear repeatedly.
                final_objectives = _annual_clean_general_objectives(
                    final_objectives,
                    max_items=15,
                )

                # Absolute fallback.
                if not final_objectives:
                    final_objectives = [
                        "Demonstrate the essential knowledge and skills represented in the complete annual curriculum.",
                        "Apply relevant knowledge and skills to appropriate subject-related tasks and problems.",
                        "Analyse relevant information and use appropriate reasoning to reach and justify conclusions.",
                        "Communicate subject knowledge and ideas accurately using appropriate terminology and representations.",
                    ]

                # Always use a clean dynamic heading based on the
                # actual Grade and Subject.
                expected_heading = (
                    f"After Completing Grade {grade} {subject_name}, "
                    "students will be able to:"
                )

                # The heading must always come from the actual selected
                # Grade and Subject. AI output must never override the
                # authoritative form/database grade.
                general_heading = expected_heading

                # Store heading + numbered curriculum-style objectives.
                general_objectives = (
                    general_heading
                    + "\\n"
                    + "\\n".join(
                        f"{i}. {obj}"
                        for i, obj in enumerate(
                            final_objectives,
                            1,
                        )
                    )
                )

                print(
                    "[ANNUAL SCHOLARLY GENERAL OBJECTIVES] "
                    f"{len(final_objectives)} objectives generated; "
                    f"{len(curriculum_items)} curriculum items analysed; "
                    f"source={'AI' if ai_objectives else 'curriculum fallback'}."
                )

                # ----------------------------------------------------
                # 7. STORE AS NUMBERED GENERAL OBJECTIVES
                # ----------------------------------------------------
                # Store the dynamic heading together with the numbered objectives.
                # Do NOT overwrite general_objectives with the list alone.
                general_objectives = (
                    general_heading
                    + "\n"
                    + "\n".join(
                        f"{i}. {obj}"
                        for i, obj in enumerate(
                            final_objectives,
                            1,
                        )
                    )
                )

                print(
                    "[ANNUAL SCHOLARLY GENERAL OBJECTIVES] "
                    f"{len(final_objectives)} objectives generated; "
                    f"{len(curriculum_items)} curriculum items analysed."
                )

            except Exception as e:
                print(
                    "[ANNUAL GENERAL OBJECTIVE ERROR]",
                    repr(e),
                )

                # Do not break Annual Lesson Plan creation because of
                # objective-generation failure.
                if not general_objectives:
                    general_objectives = (
                        "1. Demonstrate coherent understanding of the "
                        "knowledge and skills developed across the complete "
                        "annual curriculum.\n"
                        "2. Apply relevant knowledge and skills to "
                        "appropriate subject-related tasks and problems.\n"
                        "3. Analyse information and justify appropriate "
                        "conclusions using relevant reasoning.\n"
                        "4. Communicate knowledge and ideas accurately "
                        "using appropriate subject-specific language and "
                        "representations."
                    )

        # HARD SOURCE LOCK
        # =====================================================
        for row in row_dicts:

            # =================================================
            # ANNUAL UNIT — NORMALIZE BEFORE DATABASE SAVE
            # =================================================
            # This is fully dynamic.
            #
            # 1  -> Unit 1
            # 2  -> Unit 2
            # 3  -> Unit 3
            # 10 -> Unit 10
            #
            # Existing forms are also preserved:
            # Unit 1 / UNIT 1 / Unit-1 -> Unit 1
            # =================================================
            _raw_unit = str(
                row.get("unit")
                or row.get("units")
                or ""
            ).strip()

            if _raw_unit:
                _unit_match = re.fullmatch(
                    r"(?i)\s*unit\s*[- ]?\s*(\d+)\s*",
                    _raw_unit,
                )

                if _unit_match:
                    row["unit"] = (
                        f"Unit {_unit_match.group(1)}"
                    )

                elif re.fullmatch(
                    r"\s*\d+\s*",
                    _raw_unit,
                ):
                    row["unit"] = (
                        f"Unit {_raw_unit.strip()}"
                    )

                else:
                    row["unit"] = _raw_unit
            else:
                row["unit"] = ""

            print(
                "[ANNUAL UNIT BEFORE SAVE]",
                row["unit"],
            )

            # MAIN TOPIC:
            # AI may generate/refine the main topic from subject + unit
            # + subtopic. If AI does not return one, preserve the
            # teacher-supplied value.
            ai_main_topic = str(
                row.get("main_topic") or ""
            ).strip()

            if not ai_main_topic:
                ai_main_topic = str(
                    row.get("unit_content")
                    or ""
                ).strip()

            row["main_topic"] = ai_main_topic
            row["unit_content"] = ai_main_topic

            row["subtopic"] = str(
                row.get("subtopic") or ""
            ).strip()

            row["page_interval"] = str(
                row.get("page_interval")
                or row.get("page")
                or ""
            ).strip()

            row["page"] = row["page_interval"]

            row["period"] = str(
                row.get("period") or ""
            ).strip()

            for field in (
                "specific_objective",
                "teaching_method",
                "teaching_aid",
                "evaluation",
            ):
                row[field] = str(
                    row.get(field) or ""
                ).strip()

        # =====================================================
        # PLAN CONTEXT
        # =====================================================
        plan = {
            "teacher_name": (
                getattr(
                    user,
                    "get_full_name",
                    lambda: "",
                )()
                or getattr(
                    user,
                    "username",
                    "",
                )
                or ""
            ),
            "school_name": school_name,
            "academic_year": academic_year,
            "subject": subject.name,
            "subject_id": subject.id,
            "grade": grade,
            "classroom": getattr(
                classroom,
                "name",
                "",
            ),
            "classroom_id": (
                classroom.id
                if classroom
                else ""
            ),

            # Preserve teacher-entered semester boundaries when
            # Generate reloads the Annual Lesson Plan form.
            "semester1_start": (
                sem1_start.isoformat()
                if sem1_start
                else ""
            ),
            "semester1_end": (
                sem1_end.isoformat()
                if sem1_end
                else ""
            ),
            "semester2_start": (
                sem2_start.isoformat()
                if sem2_start
                else ""
            ),
            "semester2_end": (
                sem2_end.isoformat()
                if sem2_end
                else ""
            ),

            "topic": topic,
            "general_objectives": general_objectives,
            "units_topics": json.dumps(
                row_dicts,
                ensure_ascii=False,
            ) if row_dicts else "",
            "rows": row_dicts,
            "periods_year": periods_year,
            "periods_week": periods_week,
            "duration": duration,
            "methodology": methodology,
            "resources": resources,
            "evaluation": evaluation,
            "ai_used": bool(
                request.POST.get(
                    "generate_ai"
                )
            ),
        }

        # =====================================================
        # ANNUAL SAVE
        # =====================================================
        # Both buttons use the SAME Annual database-save path.
        #
        # Generate Annual Plan:
        #   Generate -> build rows -> AI -> SAVE -> PDF
        #
        # Save Plan:
        #   Save -> SAVE -> PDF
        #
        # This is deliberately placed inside the Annual view only.
        # Weekly/Daily lesson-plan save logic is untouched.
        # =====================================================
        if request.POST.get("save_plan"):
            try:

                annual = AnnualLessonPlan.objects.create(
                    teacher=user,
                    subject=subject,
                    classroom=classroom,
                    school_name=school_name,
                    academic_year=academic_year,
                    number_of_periods_year=int(
                        periods_year or 0
                    ),
                    number_of_periods_week=int(
                        periods_week or 0
                    ),
                    period_duration=int(
                        duration or 45
                    ),
                    general_objectives=general_objectives,
                    # ==================================================
                    # ANNUAL INPUT TABLE -> DATABASE
                    # ==================================================
                    # The exact rows generated from the Annual input table
                    # are saved here. Curriculum fields are NOT changed.
                    units_topics=json.dumps(
                        row_dicts,
                        ensure_ascii=False,
                    ),
                    methodology=methodology,
                    resources=resources,
                    evaluation=evaluation,

                    # Manual Annual source:
                    # do not save Textbook/Teacher Guide.
                    material_file=None,
                    material_text="",
                )

                messages.success(
                    request,
                    "Annual lesson plan saved successfully.",
                )

                return redirect(
                    "annual-lesson-plan-pdf",
                    annual.id,
                )

            except Exception as exc:

                print(
                    "[ANNUAL SAVE ERROR]",
                    repr(exc),
                )

                messages.error(
                    request,
                    f"Annual lesson plan save failed: {exc}",
                )

    # =========================================================
    # FINAL RENDER
    # =========================================================
    if plan is None:

        plan = {
            "teacher_name": (
                getattr(
                    user,
                    "get_full_name",
                    lambda: "",
                )()
                or getattr(
                    user,
                    "username",
                    "",
                )
                or ""
            ),
            "school_name": school_name,
            "academic_year": academic_year,
            "subject": (
                subject.name
                if subject
                else ""
            ),
            "subject_id": (
                subject.id
                if subject
                else ""
            ),
            "grade": grade,
            "classroom": getattr(
                classroom,
                "name",
                "",
            ),
            "classroom_id": (
                classroom.id
                if classroom
                else ""
            ),
            "topic": topic,
            "general_objectives": general_objectives,
            "units_topics": json.dumps(
                row_dicts,
                ensure_ascii=False,
            ) if row_dicts else "",
            "rows": row_dicts,
            "periods_year": periods_year,
            "periods_week": periods_week,
            "duration": duration,
            "methodology": methodology,
            "resources": resources,
            "evaluation": evaluation,
            "ai_used": False,
        }

    # ============================================================
    # ANNUAL SIGNATURE NAMES FROM DATABASE
    # ============================================================

    # H/Dep't Name:
    # Selected Subject -> Department -> head_name
    department_head_name = ""

    try:
        if subject is not None:
            selected_department = getattr(
                subject,
                "department",
                None,
            )

            if selected_department is not None:
                department_head_name = str(
                    getattr(
                        selected_department,
                        "head_name",
                        "",
                    )
                    or ""
                ).strip()
    except Exception as exc:
        print(
            "[ANNUAL DEPARTMENT HEAD ERROR]",
            repr(exc),
        )

    # V/Dir. Name:
    # SchoolSetting -> vda_name
    vda_name = ""

    try:
        school_setting = (
            SchoolSetting.objects
            .filter(school__isnull=False)
            .order_by("-updated_at")
            .first()
        )

        if school_setting is not None:
            vda_name = str(
                getattr(
                    school_setting,
                    "vda_name",
                    "",
                )
                or ""
            ).strip()
    except Exception as exc:
        print(
            "[ANNUAL VDA ERROR]",
            repr(exc),
        )

    return render(
        request,
        "professional/annual_lesson_plan.html",
        {
            "subjects": subjects,
            "classrooms": classrooms,
            "plan": plan,
                "department_head_name": department_head_name,
                "vda_name": vda_name,        },
    )



# RESTORED URL SYMBOL -- DO NOT REMOVE
# CPDReportView restored from views.py.BEFORE_MISSING_LESSON_PLAN_LIST_REPAIR_20260920_044234
class CPDReportView(APIView):
    permission_classes = [IsAdmin]
    def get(self, request):
        return Response(CPDReportSerializer(CPDReport.objects.all(), many=True).data)
    def post(self, request):
        serializer = CPDReportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(CPDReportSerializer(serializer.save()).data, status=201)



# RESTORED URL SYMBOL -- DO NOT REMOVE
# CPDView restored from views.py.BEFORE_MISSING_LESSON_PLAN_LIST_REPAIR_20260920_044234
class LessonPlanView(APIView):
    permission_classes = [IsTeacher]
    def get(self, request):
        return Response(LessonPlanSerializer(LessonPlan.objects.filter(teacher=request.user), many=True).data)
    def post(self, request):
        serializer = LessonPlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(LessonPlanSerializer(serializer.save(teacher=request.user)).data, status=201)


def professional_home(request):
    user = _teacher(request)

    lessons = (
        LessonPlan.objects
        .filter(teacher=user)
        .select_related("subject", "classroom")
        .order_by("-created_at")
    )

    annual_plans = (
        AnnualLessonPlan.objects
        .filter(teacher=user)
        .select_related("subject", "classroom")
        .order_by("-created_at")
    )

    dow_plans = (
        DOWPlan.objects
        .filter(teacher=user)
        .order_by("-created_at")
    )

    monthly_reports = (
        TeacherMonthlyWork.objects
        .filter(teacher=user)
        .order_by("-created_at")
    )

    return render(
        request,
        "professional/professional_home.html",
        {
            "lessons": lessons,
            "annual_plans": annual_plans,
            "dow_plans": dow_plans,
            "monthly_reports": monthly_reports,
        },
    )



def _dow_ui_text(language="om"):
    """
    Fixed DOW interface labels only.
    User-entered priorities/content are NEVER translated here.
    """
    language = (language or "om").lower()

    om = {
        "title": "KAROORA DOW KAN WAGGAA",
        "subtitle": "Karoora DOW dhuunfaa — mata-duree DOW sadii irratti hundaa'uun qophaa'a.",
        "language": "Afaan",
        "teacher_info": "1. Odeeffannoo Barsiisaa",
        "teacher_name": "Maqaa Barsiisaa",
        "subject": "Mata-duree",
        "academic_year": "Bara Barnootaa",
        "grade": "Kutaa",
        "section": "Kutaa",
        "select": "Filadhu",
        "priorities": "2. Mata-duree DOW Sadii",
        "priority1": "Mata-duree DOW 1",
        "priority2": "Mata-duree DOW 2",
        "priority3": "Mata-duree DOW 3",
        "desired_change": "Jijjiirama Barbaadame",
        "participants": "Hirmaattota",
        "responsible": "Itti Gaafatamtoota",
        "start_date": "Guyyaa Jalqabaa",
        "end_date": "Guyyaa Xumuraa",
        "place": "Iddoo",
        "resources": "Qabeenya",
        "baseline": "Cimina",
        "improvement": "Fedhii Fooyya'iinsaa",
        "recommendation": "Yaada",
        "generate": "Generate",
        "save": "Kuusi",
        "detail_title": "Karoora Moojulii DOW Dhuunfaa",
        "overview": "Seensa / Ibsa Waliigalaa",
        "activities": "Karoora Moojulii fi Hojiiwwan DOW",
        "monthly": "Hordoffii fi Karoora Ji'aa",
        "print": "Maxxansi",
        "download": "PDF Buusi",
    }

    en = {
        "title": "ANNUAL CPD PLAN",
        "subtitle": "Personal CPD plan based on the three CPD priorities.",
        "language": "Language",
        "teacher_info": "1. Teacher Information",
        "teacher_name": "Teacher Name",
        "subject": "Subject",
        "academic_year": "Academic Year",
        "grade": "Grade",
        "section": "Section",
        "select": "Select",
        "priorities": "2. Three CPD Priorities",
        "priority1": "CPD",
        "priority2": "CPD",
        "priority3": "CPD",
        "desired_change": "Desired Change",
        "participants": "Participants",
        "responsible": "Responsible People",
        "start_date": "Start Date",
        "end_date": "End Date",
        "place": "Place",
        "resources": "Resources",
        "baseline": "Baseline Strength",
        "improvement": "Improvement Need",
        "recommendation": "Recommendation",
        "generate": "Generate",
        "save": "Save",
        "detail_title": "Personal CPD Module Plan",
        "overview": "Overview",
        "activities": "CPD Modules and Activities",
        "monthly": "Monthly Monitoring and Plan",
        "print": "Print",
        "download": "Download PDF",
    }

    am = {
        "title": "የቀጣይ ሙያዊ ልማት ዓመታዊ ዕቅድ",
        "subtitle": "በሦስቱ የቀጣይ ሙያዊ ልማት ቅድሚያ ጉዳዮች ላይ የተመሠረተ የግል ዕቅድ።",
        "language": "ቋንቋ",
        "teacher_info": "1. የመምህር መረጃ",
        "teacher_name": "የመምህር ስም",
        "subject": "ትምህርት ዓይነት",
        "academic_year": "የትምህርት ዘመን",
        "grade": "ክፍል",
        "section": "ሴክሽን",
        "select": "ይምረጡ",
        "priorities": "2. ሦስቱ የቀጣይ ሙያዊ ልማት ቅድሚያ ጉዳዮች",
        "priority1": "የቀጣይ ሙያዊ ልማት ቅድሚያ ጉዳይ 1",
        "priority2": "የቀጣይ ሙያዊ ልማት ቅድሚያ ጉዳይ 2",
        "priority3": "የቀጣይ ሙያዊ ልማት ቅድሚያ ጉዳይ 3",
        "desired_change": "የሚፈለገው ለውጥ",
        "participants": "ተሳታፊዎች",
        "responsible": "ኃላፊነት የሚወስዱ ሰዎች",
        "start_date": "የመጀመሪያ ቀን",
        "end_date": "የመጨረሻ ቀን",
        "place": "ቦታ",
        "resources": "ግብዓቶች",
        "baseline": "የመነሻ ጥንካሬ",
        "improvement": "የማሻሻያ ፍላጎት",
        "recommendation": "ምክረ ሀሳብ",
        "generate": "አዘጋጅ",
        "save": "አስቀምጥ",
        "detail_title": "የግል የቀጣይ ሙያዊ ልማት ሞጁል ዕቅድ",
        "overview": "አጠቃላይ መግለጫ",
        "activities": "የቀጣይ ሙያዊ ልማት ሞጁሎችና ተግባራት",
        "monthly": "ወርሃዊ ክትትልና ዕቅድ",
        "print": "አትም",
        "download": "PDF አውርድ",
    }

    # --------------------------------------------------------
    # COMPLETE DOW UI LABEL PACK
    # These are interface labels only.
    # User-entered DOW priorities/content are NEVER changed.
    # --------------------------------------------------------
    dow_ui_extra_labels = {
        "om": {
            "language_selection": "Filannoo Afaanii",
            "select_subject": "Mata-duree Filadhu",
            "select_academic_year": "Bara Barnootaa Filadhu",
            "coordinator": "Qindeessaa DOW",
            "period_title": "Yeroo Karooraa DOW",
            "start_question": "Yoom jalqaba?",
            "end_question": "Yoom xumurama?",
            "date_help": "Guyyaa jalqabaa fi xumuraa karooraa filadhu.",
            "priority_note": "Mata-duree kana barsiisaan filata. AI'n isaan hin jijjiiru; isaan irratti hundaa'uun karoora DOW qopheessa.",
            "ai_title": "AI maal qopheessa?",
            "generate_complete": "✨ Karoora DOW Guutuu AI'n Qopheessi",
            "implementation": "Raawwii Hojii DOW",
            "period": "Yeroo",
            "dates": "Yoom jalqabame yoom xumurama",
            "time": "Yeroo",
            "activity_type": "Gosa Hojii",
            "objective_session": "Kaayyoo Wayitii",
            "expected_change": "Jijjiirama Eegamu",
            "indicator": "Agarsiiftuu",
            "baseline_label": "Cimina / Haala Jalqabaa",
            "target": "Galma",
            "verification": "Mala Mirkaneessaa",
            "implementation_status": "Haala Raawwii",
            "actual_result": "Bu'aa Dhugaa",
            "reflection": "Xiinxala",
            "resources_default": "Waraqaa, qalama, galmee fi kkf",
            "school": "Mana Barumsaa",
            "teacher": "Barsiisaa",
            "subject_label": "Mata-duree",
            "academic_year_label": "Bara Barnootaa",
            "place_label": "Iddoo",
            "priority_issues": "Mata-dureewwan DOW",
            "module_label": "Moojulii",
            "activity_label": "Hojii",
            "objective_label": "Kaayyoo",
            "expected_change_label": "Jijjiirama Eegamu",
            "no_activities": "Hojiiwwan hin argamne.",
        },
        "en": {
            "language_selection": "Language Selection",
            "select_subject": "Select Subject",
            "select_academic_year": "Select Academic Year",
            "coordinator": "DOW Coordinator",
            "period_title": "DOW Planning Period",
            "start_question": "When does it start?",
            "end_question": "When does it end?",
            "date_help": "Select the planned start and end dates.",
            "priority_note": "The teacher selects these priorities. AI does not change them; it prepares the DOW plan based on them.",
            "ai_title": "What does AI prepare?",
            "generate_complete": "✨ Generate Complete DOW Plan with AI",
            "implementation": "DOW Implementation",
            "period": "Period",
            "dates": "Start Date and End Date",
            "time": "Time",
            "activity_type": "Activity Type",
            "objective_session": "Session Objective",
            "expected_change": "Expected Change",
            "indicator": "Indicator",
            "baseline_label": "Baseline",
            "target": "Target",
            "verification": "Means of Verification",
            "implementation_status": "Implementation Status",
            "actual_result": "Actual Result",
            "reflection": "Reflection",
            "resources_default": "Paper, pen, records and related materials",
            "school": "School",
            "teacher": "Teacher",
            "subject_label": "Subject",
            "academic_year_label": "Academic Year",
            "place_label": "Place",
            "priority_issues": "DOW Priority Issues",
            "module_label": "Module",
            "activity_label": "Activity",
            "objective_label": "Objective",
            "expected_change_label": "Expected Change",
            "no_activities": "No activities found.",
        },
        "am": {
            "language_selection": "የቋንቋ ምርጫ",
            "select_subject": "ትምህርት ይምረጡ",
            "select_academic_year": "የትምህርት ዘመን ይምረጡ",
            "coordinator": "የDOW አስተባባሪ",
            "period_title": "የDOW ዕቅድ ጊዜ",
            "start_question": "መቼ ይጀምራል?",
            "end_question": "መቼ ይጠናቀቃል?",
            "date_help": "የዕቅዱን መጀመሪያና መጨረሻ ቀን ይምረጡ።",
            "priority_note": "እነዚህን ቅድሚያ ጉዳዮች መምህሩ ይመርጣል። AI አይቀይራቸውም፤ በእነሱ ላይ ተመስርቶ የDOW ዕቅድን ያዘጋጃል።",
            "ai_title": "AI ምን ያዘጋጃል?",
            "generate_complete": "✨ ሙሉ የDOW ዕቅድ በAI አዘጋጅ",
            "implementation": "የDOW አፈጻጸም",
            "period": "ጊዜ",
            "dates": "የመጀመሪያና የመጨረሻ ቀን",
            "time": "ጊዜ",
            "activity_type": "የተግባር ዓይነት",
            "objective_session": "የክፍለ ጊዜ ዓላማ",
            "expected_change": "የሚጠበቀው ለውጥ",
            "indicator": "አመልካች",
            "baseline_label": "የመነሻ ሁኔታ",
            "target": "ግብ",
            "verification": "የማረጋገጫ መንገድ",
            "implementation_status": "የአፈጻጸም ሁኔታ",
            "actual_result": "ትክክለኛ ውጤት",
            "reflection": "ነጸብራቅ",
            "resources_default": "ወረቀት፣ ብዕር፣ መዝገብና ተዛማጅ ግብዓቶች",
            "school": "ትምህርት ቤት",
            "teacher": "መምህር",
            "subject_label": "ትምህርት ዓይነት",
            "academic_year_label": "የትምህርት ዘመን",
            "place_label": "ቦታ",
            "priority_issues": "የDOW ቅድሚያ ጉዳዮች",
            "module_label": "ሞጁል",
            "activity_label": "ተግባር",
            "objective_label": "ዓላማ",
            "expected_change_label": "የሚጠበቀው ለውጥ",
            "no_activities": "ምንም ተግባራት አልተገኙም።",
        },
    }

    if language == "en":
        en.update(dow_ui_extra_labels["en"])
        return en
    if language == "am":
        am.update(dow_ui_extra_labels["am"])
        return am

    om.update(dow_ui_extra_labels["om"])
    return om

def _dow_language_text(language):
    """
    All fixed/local DOW generator text.
    User-entered DOW priorities are NEVER translated or changed.
    """
    language = (language or "om").lower()

    if language == "en":
        return {
            "overview": "This annual CPD plan focuses on improving teaching quality and professional practice.",
            "desired_change": "Improve classroom practice through planned professional learning, implementation, reflection and evidence-based improvement.",
            "baseline_strength": "The teacher has existing teaching experience and classroom practice that can be strengthened through continuous professional development.",
            "improvement_need": "Structured professional learning, classroom implementation, monitoring and reflection are needed.",
            "recommendation": "Implement the three priorities through planned activities, monitoring, evidence collection and regular reflection.",
            "monthly_plan": "Each month, implement the planned activities, collect evidence, monitor progress and adjust actions according to the observed results.",
            "module": "Module",
            "activity_types": [
                "Professional learning and preparation",
                "Classroom/practice implementation",
                "Reflection, peer review and improvement",
            ],
            "objective": "Strengthen professional practice related to the selected priority.",
            "change": "Improved application of the selected professional practice.",
            "indicator": "Evidence of implementation and improved practice.",
            "baseline": "Current practice before the activity.",
            "target": "Planned improvement demonstrated through evidence.",
            "verification": "Lesson plans, observation records, assessment records and reflection notes.",
            "participants": "Teacher; Department; CPD coordinator; School leadership; Supervisor; relevant colleagues",
            "responsible": "Teacher; Department Head; CPD coordinator; Supervisor",
        }

    if language == "am":
        return {
            "overview": "ይህ ዓመታዊ የቀጣይ ሙያዊ ልማት ዕቅድ የትምህርት ጥራትንና የመምህራን ሙያዊ አተገባበርን ለማሻሻል ያተኩራል።",
            "desired_change": "በታቀደ ሙያዊ ትምህርት፣ በተግባራዊ አተገባበር፣ በነጸብራቅና በማስረጃ የተደገፈ ማሻሻያ የክፍል ውስጥ ተግባርን ማሻሻል።",
            "baseline_strength": "መምህሩ ነባር የማስተማር ልምድና የክፍል ውስጥ ተግባር አለው፤ ይህም በቀጣይ ሙያዊ ልማት ሊጠናከር ይችላል።",
            "improvement_need": "የተደራጀ ሙያዊ ትምህርት፣ የክፍል ውስጥ ትግበራ፣ ክትትልና ነጸብራቅ ያስፈልጋል።",
            "recommendation": "ሶስቱን ቅድሚያ ጉዳዮች በታቀዱ ተግባራት፣ በክትትል፣ በማስረጃ ስብሰባና በመደበኛ ነጸብራቅ መተግበር።",
            "monthly_plan": "በየወሩ የታቀዱትን ተግባራት መተግበር፣ ማስረጃ መሰብሰብ፣ እድገትን መከታተልና በታየው ውጤት መሠረት እርምጃዎችን ማስተካከል።",
            "module": "ሞጁል",
            "activity_types": [
                "ሙያዊ ትምህርትና ዝግጅት",
                "የክፍል ውስጥ ትግበራ",
                "ነጸብራቅ፣ የባልደረቦች ግምገማና ማሻሻያ",
            ],
            "objective": "ከተመረጠው ቅድሚያ ጉዳይ ጋር የተያያዘ ሙያዊ ተግባርን ማጠናከር።",
            "change": "የተመረጠው ሙያዊ ተግባር አተገባበር ማሻሻል።",
            "indicator": "የትግበራና የተሻሻለ ሙያዊ ተግባር ማስረጃ።",
            "baseline": "ተግባሩ ከመጀመሩ በፊት ያለው የአሁኑ አተገባበር።",
            "target": "በማስረጃ የሚታይ የታቀደ ማሻሻያ።",
            "verification": "የትምህርት ዕቅድ፣ የክትትል መዝገብ፣ የምዘና መዝገብና የነጸብራቅ ማስታወሻ።",
            "participants": "መምህር፣ የትምህርት ክፍል፣ የቀጣይ ሙያዊ ልማት አስተባባሪ፣ የት/ቤት አመራር፣ ሱፐርቫይዘር፣ ተዛማጅ ባልደረቦች",
            "responsible": "መምህር፣ የክፍል ኃላፊ፣ የቀጣይ ሙያዊ ልማት አስተባባሪ፣ ሱፐርቫይዘር",
        }

    return {
        "overview": "Karoora DOW waggaa kan qulqullina barnootaa fi fooyya'iinsa ogummaa barsiisummaa irratti xiyyeeffatu.",
        "desired_change": "Hojii ogummaa barsiisummaa karooraan, leenjii ogummaa, hojii irra oolmaa, xiinxalaa fi ragaa irratti hundaa'uun fooyyessuu.",
        "baseline_strength": "Barsiisaan muuxannoo barsiisuu fi hojii daree keessaa qaba; kunis karaa guddina ogummaa itti fufiinsa qabuun cimsamuu danda'a.",
        "improvement_need": "Barumsa ogummaa qindaa'e, hojii irra oolmaa daree, hordoffii fi xiinxala itti fufiinsa qabu barbaachisa.",
        "recommendation": "Mata-dureewwan DOW sadan karoora hojii, hordoffii, walitti qabama ragaa fi xiinxala yeroo yerootti taasifamuun hojii irra oolchuu.",
        "monthly_plan": "Ji'a ji'aan hojiiwwan karoorfaman hojii irra oolchuu, ragaa walitti qabuu, guddina hordofuu fi bu'aa mul'ate irratti hundaa'uun tarkaanfii sirreessuu.",
        "module": "Moojulii",
        "activity_types": [
            "Barumsa fi qophii ogummaa",
            "Hojii irra oolmaa daree/barnootaa",
            "Xiinxala, gamaaggama hiriyyaa fi fooyya'iinsa",
        ],
        "objective": "Hojii ogummaa mata-duree DOW filatame waliin walqabatu cimsuu.",
        "change": "Hojii ogummaa filatame hojii irra oolmaa isaa fooyyeessuu.",
        "indicator": "Ragaa hojii irra oolmaa fi fooyya'iinsa hojii ogummaa.",
        "baseline": "Haala hojii ogummaa hojii kana dura jiru.",
        "target": "Fooyya'iinsa karoorfame kan ragaan mirkanaa'u.",
        "verification": "Karoora barnootaa, galmee hordoffii, galmee madaallii fi yaadannoo xiinxalaa.",
        "participants": "Barsiisaa; Kutaa barnootaa; Qindeessaa DOW; Hoggansa mana barumsaa; Suparvaayizarii; Barsiisota dhimmi ilaallatu",
        "responsible": "Barsiisaa; Itti gaafatamaa kutaa; Qindeessaa DOW; Suparvaayizarii",
    }




def _dow_priority_roles(priority, language="om"):
    """Return priority-specific participants and responsible people."""
    text = str(priority or "").strip().lower()
    language = language if language in {"om", "en", "am"} else "om"

    if language == "en":
        L = {
            "teacher": "Teacher",
            "self": "Me",
            "students": "Students",
            "teachers": "Relevant teachers/colleagues",
            "head": "Mathematics Department Head",
            "school": "School leadership",
            "supervisor": "Supervisor",
            "dow": "CPD Coordinator",
            "tech": "Technical support (if available)",
            "siqaa": "Supervision coordinators",
        }
    elif language == "am":
        L = {
            "teacher": "መምህር",
            "self": "እኔ",
            "students": "ተማሪዎች",
            "teachers": "ተዛማጅ መምህራን",
            "head": "የሂሳብ ዋና መምህር",
            "school": "የት/ቤት አመራር",
            "supervisor": "ሱፐርቫይዘር",
            "dow": "የቀጣይ ሙያዊ ልማት አስተባባሪ",
            "tech": "የቴክኖሎጂ ድጋፍ (ካለ)",
            "siqaa": "የክትትል አስተባባሪዎች",
        }
    else:
        L = {
            "teacher": "Barsiisaa",
            "self": "Ana",
            "students": "Barattoota",
            "teachers": "Barsiisota dhimmi ilaallatu",
            "head": "Muummee B/Herregaa",
            "school": "Hoggansa mana barumsaa",
            "supervisor": "Suppervaayizera",
            "dow": "Qindeessaa DOW",
            "tech": "Qaama deeggarsa teknoolojii (yoo jiru)",
            "siqaa": "Qindeessitoota siqaa",
        }

    participants = [L["self"]]
    responsible = [L["teacher"]]

    def add(items, key):
        value = L[key]
        if value not in items:
            items.append(value)

    student_words = (
        "barattoota", "barataa", "barachuu barattootaa",
        "student", "students", "learner", "learning", "ተማሪ",
    )
    discipline_words = (
        "naamusa", "naamusaa", "discipline", "behaviour",
        "behavior", "ዲሲፕሊን",
    )
    collaboration_words = (
        "mala si’aayinaan", "mala si'aayinaan",
        "si’aayinaan", "si'aayinaan", "muuxannoo",
        "waliif hiruu", "gareen hojjechuu", "waliin hojjech",
        "collaboration", "team", "active learning",
    )
    technology_words = (
        "teeknolojii", "teekniolojii", "teknolojii",
        "teknoolojii", "technology", "digital", "computer",
        "teknikaa", "ict", "ቴክኖሎጂ",
    )
    monitoring_words = (
        "madaal", "gamaaggam", "hordoff", "hordof",
        "sakatta", "to’annoo", "to'annoo", "suppervaay",
        "supervisor", "supervision", "evaluation",
        "monitor", "monitoring", "inspect", "ክትትል", "ግምገማ",
    )
    coordination_words = (
        "qindeess", "qindeessaa", "qindeessitoota",
        "coordinator", "coordination",
        "professional development", "guddina ogummaa",
        "ogummaa", "አስተባባሪ",
    )
    department_words = (
        "muummee", "barsiisota muummee",
        "department head", "mathematics department",
        "የሂሳብ ዋና መምህር",
    )

    student = any(w in text for w in student_words)
    discipline = any(w in text for w in discipline_words)
    collaboration = any(w in text for w in collaboration_words)
    technology = any(w in text for w in technology_words)
    monitoring = any(w in text for w in monitoring_words)
    coordination = any(w in text for w in coordination_words)
    department = any(w in text for w in department_words)

    if student:
        add(participants, "students")

    if discipline:
        add(participants, "teachers")
        add(participants, "head")
        add(participants, "school")
        add(responsible, "head")

    if collaboration:
        add(participants, "teachers")
        add(participants, "siqaa")
        add(participants, "head")
        add(responsible, "head")

    if technology:
        add(participants, "teachers")
        add(participants, "tech")
        add(responsible, "tech")

    if department:
        add(participants, "teachers")
        add(participants, "head")
        add(responsible, "head")

    # Supervisor is added only for explicit monitoring/supervision.
    if monitoring:
        add(participants, "supervisor")
        add(responsible, "supervisor")

    # DOW coordination does not automatically add a supervisor.
    if coordination:
        add(participants, "dow")
        add(responsible, "dow")

    return "; ".join(participants), "; ".join(responsible)

def _dow_ai_generate(prompt, language="om"):
    """
    Deterministic local DOW generator.
    No OPENAI_API_KEY is required.
    User priorities are copied exactly.
    """
    language = language if language in {"om", "en", "am"} else "om"
    tx = _dow_language_text(language)

    def extract(label, default=""):
        pattern = rf"{re.escape(label)}\s*:\s*(.*)"
        m = re.search(pattern, prompt, re.IGNORECASE)
        if m:
            value = m.group(1).strip()
            if value:
                return value
        return default

    teacher = extract("Teacher", "")
    school = extract("School", "")
    subject = extract("Subject", "")
    grade = extract("Grade", "")
    section = extract("Section", "")
    academic_year = extract("Academic Year", "")

    priority1 = extract("DOW Priority 1", "")
    priority2 = extract("DOW Priority 2", "")
    priority3 = extract("DOW Priority 3", "")

    priorities = [priority1, priority2, priority3]

    # --------------------------------------------------------
    priority_roles = [
        _dow_priority_roles(priority, language)
        for priority in priorities
    ]
    priority_participants = [role[0] for role in priority_roles]
    priority_responsible = [role[1] for role in priority_roles]

    def merge_unique(groups):
        result = []
        for group in groups:
            for item in str(group or "").split(";"):
                item = item.strip()
                if item and item not in result:
                    result.append(item)
        return "; ".join(result)

    analyzed_participants = merge_unique(priority_participants)
    analyzed_responsible = merge_unique(priority_responsible)

    activities = []
    serial = 1

    for module_no, priority in enumerate(priorities, start=1):
        for type_index, activity_type in enumerate(tx["activity_types"]):
            activities.append({
                "module_no": module_no,
                "activity_type": activity_type,
                "timeframe": (
                    "Month 1–3" if type_index == 0
                    else "Month 4–8" if type_index == 1
                    else "Month 9–12"
                ),
                "objective": f'{tx["objective"]} {priority}'.strip(),
                "expected_change": f'{tx["change"]} {priority}'.strip(),
                "indicator": tx["indicator"],
                "baseline": tx["baseline"],
                "target": tx["target"],
                "means_of_verification": tx["verification"],
                "participants": (
                    priority_participants[module_no - 1]
                    if module_no - 1 < len(priority_participants)
                    else analyzed_participants
                ),
                "responsible": priority_responsible[module_no - 1],
                "hours": 4,
                "evidence": tx["verification"],
            })
            serial += 1

    return {
        "teacher": teacher,
        "school": school,
        "subject": subject,
        "grade": grade,
        "section": section,
        "academic_year": academic_year,
        "overview": tx["overview"],
        "desired_change": tx["desired_change"],
        "baseline_strength": tx["baseline_strength"],
        "improvement_need": tx["improvement_need"],
        "recommendation": tx["recommendation"],
        "monthly_plan": tx["monthly_plan"],
        "participants": analyzed_participants,
        "priority_participants": priority_participants,

        # Responsible persons are derived from the same source-based
        # priority analysis; no fixed universal list is imposed.
        "responsible_people": analyzed_responsible,
        "activities": activities,
    }



# ============================================================
# RESTORED DOW FUNCTIONS
# ============================================================

def _dow_labels(language):
    """Backward-compatible alias for the DOW language label dictionary."""
    return _dow_language_text(language)


def _dow_2016_module_source(module_no):
    """
    DOW 2016 source activities.

    The three DOW priorities are NOT hardcoded here.
    They come from DOWPlan.priority_issue,
    priority_issue_2 and priority_issue_3.
    """

    source = {
        1: [
            (
                "Haaldureewwan mala baruu fi barsiisuu barataa giddugaleessa godhate fooyyessuu",
                "Hubannaa barattootaa adda baasuuf gargaara.",
                3,
            ),
            (
                "Hanqinoota mala baruu fi barsiisuu fooyyessuu keessatti mu’atan adda baasanii beekuu",
                "Qulqullina barnootaa eeguu fi furmaata rakkoo kennuuf.",
                4,
            ),
            (
                "Mala baruu fi barsiisuu adda addaa gargaaramuun fooyya’insa irratti hojjechuu",
                "Dandeettii hubannaa barattootaa fooyyessa.",
                4,
            ),
            (
                "Sadarkaa malli baruu fi barsiisuu koo irra jiru fooyyessuu.",
                "Bakka fooyyessuun barbaachisetti fooyyessaa deemuuf gargaara.",
                4,
            ),
            (
                "Sakatta’insa hojii hojjetamee gaggeessuu",
                "Jijjiirama argame (mul’ate) mirkaneeffachuuf",
                5,
            ),
        ],

        2: [
            (
                "Naamusa barattootaa ilaalchisee haala irra jiru madaaluu.",
                "Rakkoolee barnoota irratti dhimma naamusaan wal qabatan maqsuu.",
                3,
            ),
            (
                "Dhimma naamusaa irratti hubannoo barbaachisu barattootaaf kennuu.",
                "Barattootni naamusa isaan fayyadu akka gabbifataniif gargaara.",
                4,
            ),
            (
                "Barattoota rakkoo naamusaa qaban adda baasuun hanqina isaanii hubachiisuu.",
                "Barattootni hanqina naamusaa qaban akka of sirreessan taasisuu",
                4,
            ),
            (
                "Hordoffii naamusaa yeroo yerootti gaggeessuu.",
                "Tarkaanfii naamusaa fudhachuuf barbaachisa.",
                5,
            ),
            (
                "Gorsaa fi akeekkachiisaan booda tarkaanfiin naamusaa akka fudhatamu taasisuu.",
                "Rakkoo naamusaa fooyyessaa adeemuuf gargaara",
                4,
            ),
        ],

        3: [
            (
                "Karoora si’aayinaan barachuu barattootaa fooyyessan qopheessuun itti hojjechuu",
                "Raawwii hojii madaala.",
                3,
            ),
            (
                "Mala si’aayinaan barachuutti wantoota gufuu ta’an addaan baasuu.",
                "Bakka rakkinni jiru irratti xiyyeeffannoon hojjechuuf gargaara.",
                4,
            ),
            (
                "Qaamolee hirmaachuu qaban hunda hirmaachisuu.",
                "Hundinuu ga’een isaanii maal akka ta’e beekuun akka qooda fudhatan gargaara.",
                5,
            ),
            (
                "Qaamolee adda addaa irraa muuxannoo fudhachuu fi irraa barachuu.",
                "Ga’umsa hojii cimsachuuf gargaara.",
                3,
            ),
            (
                "Jijjiirama gama kanaan mul’atu madaaluu.",
                "Jijjiirama mul’ate mirkaneeffachuuf.",
                5,
            ),
        ],
    }

    return source.get(int(module_no or 1), [])



def _dow_2016_activity_language_map(language="om"):
    """
    Display-only localization for the canonical DOW 2016 activities.

    IMPORTANT:
    - The database activity text is NEVER changed.
    - Oromo is the original 2016 source wording.
    - English/Amharic are display translations of that source wording.
    - Hours and all other activity data remain database-driven.
    """
    language = language if language in {"om", "en", "am"} else "om"

    source = {}

    for module_no in (1, 2, 3):
        rows = _dow_2016_module_source(module_no) or []
        for serial_no, row in enumerate(rows, start=1):
            if isinstance(row, dict):
                activity_type = str(
                    row.get("activity_type")
                    or row.get("type")
                    or ""
                ).strip()
                objective = str(row.get("objective") or "").strip()
            else:
                activity_type, objective = row[:2]

            source[(module_no, serial_no)] = {
                "om": {
                    "activity_type": activity_type,
                    "objective": objective,
                }
            }

    translations = {
        "en": {
            (1, 1): (
                "Improve the conditions of learner-centred teaching and learning methods.",
                "Helps identify students' understanding.",
            ),
            (1, 2): (
                "Identify the limitations encountered in improving teaching and learning methods.",
                "To maintain the quality of education and provide solutions to problems.",
            ),
            (1, 3): (
                "Work on improvement by using different teaching and learning methods.",
                "Improves students' understanding skills.",
            ),
            (1, 4): (
                "Improve the current level of my teaching and learning methods.",
                "Helps improve areas where improvement is needed.",
            ),
            (1, 5): (
                "Conduct an assessment/review of the work carried out.",
                "To verify the change achieved/observed.",
            ),

            (2, 1): (
                "Assess the existing situation regarding students' discipline.",
                "To address discipline-related problems affecting education.",
            ),
            (2, 2): (
                "Provide students with the necessary awareness about discipline.",
                "Helps students develop beneficial discipline.",
            ),
            (2, 3): (
                "Identify students with disciplinary problems and help them understand their shortcomings.",
                "Enable students with disciplinary shortcomings to correct themselves.",
            ),
            (2, 4): (
                "Conduct regular follow-up of students' discipline.",
                "Necessary for taking appropriate disciplinary action.",
            ),
            (2, 5): (
                "Ensure disciplinary action is taken after counselling and warning.",
                "Helps progressively improve disciplinary problems.",
            ),

            (3, 1): (
                "Prepare and implement a plan to improve students' active learning.",
                "Measures implementation/performance.",
            ),
            (3, 2): (
                "Identify factors that hinder active learning.",
                "Helps focus work on areas where problems exist.",
            ),
            (3, 3): (
                "Involve all relevant stakeholders.",
                "Helps everyone understand their role and participate.",
            ),
            (3, 4): (
                "Gain and learn from experience from different stakeholders.",
                "Helps strengthen professional capacity.",
            ),
            (3, 5): (
                "Assess the changes observed in this area.",
                "To verify the change observed.",
            ),
        },

        "am": {
            (1, 1): (
                "ተማሪን ማዕከል ያደረገ የመማርና ማስተማር ዘዴ ሁኔታዎችን ማሻሻል።",
                "የተማሪዎችን ግንዛቤ ለመለየት ይረዳል።",
            ),
            (1, 2): (
                "የመማርና ማስተማር ዘዴን በማሻሻል ሂደት የተጋጠሙ ጉድለቶችን መለየትና ማወቅ።",
                "የትምህርት ጥራትን ለመጠበቅና ለችግሮች መፍትሄ ለመስጠት።",
            ),
            (1, 3): (
                "የተለያዩ የመማርና ማስተማር ዘዴዎችን በመጠቀም በማሻሻያ ላይ መስራት።",
                "የተማሪዎችን የመረዳት ችሎታ ያሻሽላል።",
            ),
            (1, 4): (
                "የእኔ የመማርና ማስተማር ዘዴ ያለበትን ደረጃ ማሻሻል።",
                "ማሻሻል በሚያስፈልግበት ቦታ ማሻሻያ ለማድረግ ይረዳል።",
            ),
            (1, 5): (
                "የተከናወነውን ሥራ መገምገም።",
                "የተገኘውን ለውጥ ለማረጋገጥ።",
            ),

            (2, 1): (
                "የተማሪዎችን የሥነ-ምግባር ነባራዊ ሁኔታ መገምገም።",
                "በትምህርት ላይ ከሥነ-ምግባር ጉዳይ ጋር የተያያዙ ችግሮችን ለማስወገድ።",
            ),
            (2, 2): (
                "ስለ ሥነ-ምግባር አስፈላጊውን ግንዛቤ ለተማሪዎች መስጠት።",
                "ተማሪዎች ለእነሱ የሚጠቅም ሥነ-ምግባር እንዲያዳብሩ ይረዳል።",
            ),
            (2, 3): (
                "የሥነ-ምግባር ችግር ያላቸውን ተማሪዎች መለየትና ጉድለታቸውን ማሳወቅ።",
                "የሥነ-ምግባር ጉድለት ያላቸው ተማሪዎች ራሳቸውን እንዲያሻሽሉ ማድረግ።",
            ),
            (2, 4): (
                "የሥነ-ምግባር ክትትልን በየጊዜው ማካሄድ።",
                "የሥነ-ምግባር እርምጃ ለመውሰድ አስፈላጊ ነው።",
            ),
            (2, 5): (
                "ከምክርና ከማስጠንቀቂያ በኋላ የሥነ-ምግባር እርምጃ እንዲወሰድ ማድረግ።",
                "የሥነ-ምግባር ችግርን በቀጣይነት ለማሻሻል ይረዳል።",
            ),

            (3, 1): (
                "የተማሪዎችን ንቁ ትምህርት ለማሻሻል ዕቅድ በማዘጋጀት መተግበር።",
                "የሥራ አፈጻጸምን ይገመግማል።",
            ),
            (3, 2): (
                "ንቁ በሆነ የመማር ሂደት ላይ እንቅፋት የሆኑ ነገሮችን መለየት።",
                "ችግር ባለበት ቦታ ላይ በትኩረት ለመስራት ይረዳል።",
            ),
            (3, 3): (
                "መሳተፍ ያለባቸውን ሁሉንም አካላት ማሳተፍ።",
                "ሁሉም ሰው ሚናው ምን እንደሆነ በማወቅ እንዲሳተፍ ይረዳል።",
            ),
            (3, 4): (
                "ከተለያዩ አካላት ልምድ መውሰድና መማር።",
                "የሙያ ብቃትን ለማጠናከር ይረዳል።",
            ),
            (3, 5): (
                "በዚህ ዘርፍ የሚታየውን ለውጥ መገምገም።",
                "የታየውን ለውጥ ለማረጋገጥ።",
            ),
        },
    }

    selected = translations.get(language, {})
    for key, value in selected.items():
        if key in source:
            source[key][language] = {
                "activity_type": value[0],
                "objective": value[1],
            }

    return source


def _dow_clean_repeated_words(text):
    """
    Generic DOW text cleanup.

    IMPORTANT:
    - Never changes the meaning of the teacher-entered priority.
    - Removes only immediately repeated words/phrases.
    - Case-insensitive for Latin/Oromo text.
    - Keeps the original first occurrence.
    """
    value = str(text or "").strip()
    if not value:
        return ""

    # Remove immediately repeated single words:
    # "Mala Mala baruu" -> "Mala baruu"
    words = value.split()
    cleaned = []

    for word in words:
        if cleaned and cleaned[-1].casefold() == word.casefold():
            continue
        cleaned.append(word)

    value = " ".join(cleaned)

    # Remove a repeated phrase at the beginning when the
    # activity template already supplies the same phrase.
    return value.strip()


def _dow_topic_without_infinitive(priority):
    """
    Extract a natural display topic from the teacher-entered
    priority without hardcoding any particular DOW priority.

    Only common Oromo infinitive endings are removed.
    The original priority stored in the database is untouched.
    """
    value = str(priority or "").strip()
    if not value:
        return "DOW priority"

    endings = (
        " fooyyeessuu",
        " fooyyessuu",
        " fooyyeffachuu",
        " fooyyeffachuuf",
        " cimsuu",
        " guddisuu",
        " sirreessuu",
        " haaromsuu",
        " qopheessuu",
        " fooyyeessuuf",
        " fooyyessuuf",
        " cimsuuf",
        " guddisuuf",
        " sirreessuuf",
        " haaromsuuf",
        " qopheessuuf",
    )

    lower_value = value.casefold()

    for ending in endings:
        if lower_value.endswith(ending):
            value = value[:-len(ending)].rstrip()
            break

    return _dow_clean_repeated_words(value) or str(priority).strip()


def _dow_topic_with_prefix(prefix, topic):
    """
    Join a generic activity prefix with the teacher-entered topic.

    The topic itself is never rewritten semantically.
    Only the first word is lower-cased when it follows
    another word, so Oromo phrases read naturally:

        Haala Mala ...  -> Haala mala ...
        Hanqinoota Itti ... -> Hanqinoota itti ...
        Haala Waliin ... -> Haala waliin ...

    No priority-specific hardcoding is used.
    """
    prefix = str(prefix or "").strip()
    topic = _dow_clean_repeated_words(topic)

    if not prefix:
        return topic
    if not topic:
        return prefix

    p_words = prefix.split()
    t_words = topic.split()

    # If the topic already starts with the complete prefix,
    # do not add the prefix again.
    if len(t_words) >= len(p_words):
        same = all(
            a.casefold() == b.casefold()
            for a, b in zip(t_words[:len(p_words)], p_words)
        )
        if same:
            return topic

    # A topic following another phrase is normally not
    # capitalized at its first word.
    if t_words:
        t_words[0] = t_words[0][:1].lower() + t_words[0][1:]

    return _dow_clean_repeated_words(
        f"{prefix} {' '.join(t_words)}"
    )


def _dow_priority_activity_blueprint(priority):
    """
    Build five DOW activities from ONE teacher-entered priority.

    This is generic and priority-independent.

    IMPORTANT:
    - No priority-specific hardcoding.
    - Teacher-entered priority remains unchanged in the database.
    - Repeated words are removed algorithmically.
    - Activity wording is generated from the actual priority/topic.
    - Official 2016 hour allocation is handled elsewhere.
    - This function is DOW-only.
    """
    p = str(priority or "").strip()
    if not p:
        p = "DOW priority"

    topic = _dow_topic_without_infinitive(p)

    activity_1 = _dow_topic_with_prefix("Haala", topic)
    activity_2 = _dow_topic_with_prefix("Hanqinoota", topic)
    activity_3 = _dow_topic_with_prefix("Mala", topic)
    activity_4 = _dow_topic_with_prefix("Hordoffii fi deeggarsa", topic)
    activity_5 = _dow_topic_with_prefix("Jijjiirama", topic)

    return [
        {
            "activity_om": f"{activity_1} yeroo ammaa madaaluu",
            "objective_om": (
                f"{activity_1} yeroo ammaa jiru adda baasuu fi "
                f"bakka fooyya'iinsi barbaachisu murteessuu."
            ),
            "change_om": (
                f"{activity_1} irratti hubannoo ifa ta'e argamsiisuu "
                f"fi fooyya'iinsaaf bu'uura uumuu."
            ),
        },
        {
            "activity_om": f"{activity_2} adda baasuu",
            "objective_om": (
                f"Rakkoolee fi hanqinoota {topic} waliin walqabatan "
                f"adda baasuun furmaata irratti xiyyeeffachuu."
            ),
            "change_om": (
                f"Rakkoolee fi hanqinoota {topic} waliin walqabatan "
                f"hir'isuun bu'aa fooyya'aa fiduu."
            ),
        },
        {
            "activity_om": f"{activity_3} fooyyessuuf qopheessuu",
            "objective_om": (
                f"Mala hojii mijataa fayyadamuun {topic} fooyyessuu "
                f"fi hojiirra oolchuu."
            ),
            "change_om": (
                f"{topic} keessatti hojii fooyya'iinsaa hojiirra "
                f"oolchuudhaan raawwii fooyya'aa argamsiisuu."
            ),
        },
        {
            "activity_om": f"{activity_4}",
            "objective_om": (
                f"{topic} irratti hojii fooyya'iinsaa hordofuu, "
                f"deeggarsa barbaachisu kennuu fi raawwii cimsuu."
            ),
            "change_om": (
                f"{topic} irratti hojii fooyya'iinsaa itti fufiinsa "
                f"qabuun cimsuu fi raawwii isaa fooyyessuu."
            ),
        },
        {
            "activity_om": f"{activity_5} madaaluu",
            "objective_om": (
                f"{topic} irratti jijjiirama argame madaaluun "
                f"bu'aa isaa mirkaneessuu fi tarkaanfii itti aanu murteessuu."
            ),
            "change_om": (
                f"{topic} irratti jijjiirama madaalamuu danda'u fiduun "
                f"fooyya'iinsa itti fufiinsa qabu mirkaneessuu."
            ),
        },
    ]



def _dow_translate_text_dynamic(text, language="om"):
    """
    DOW-only dynamic translation.

    Rules:
    - Oromo is the source meaning.
    - Teacher-entered DOW priorities are NEVER modified.
    - No priority-specific hardcoding.
    - Translation is display/generation only.
    - Uses cached translations when available.
    - Uses the online translator only when network is available.
    - Never prints a long traceback/error for ordinary translation failure.
    - Annual/Daily/Weekly lesson-plan logic is untouched.
    """
    text = str(text or "").strip()
    language = (language or "om").strip().lower()

    if not text:
        return ""

    if language == "om":
        return text

    if language not in {"en", "am"}:
        return text

    cache = getattr(_dow_translate_text_dynamic, "_cache", None)
    if cache is None:
        cache = {}
        _dow_translate_text_dynamic._cache = cache

    cache_key = (text, language)

    if cache_key in cache:
        return cache[cache_key]

    # --------------------------------------------------------
    # Online translation.
    #
    # IMPORTANT:
    # This is deliberately DOW-only and generic.
    # No teacher priority is hard-coded here.
    # --------------------------------------------------------
    try:
        import requests

        params = {
            "client": "gtx",
            "sl": "om",
            "tl": language,
            "dt": "t",
            "ie": "UTF-8",
            "oe": "UTF-8",
            "q": text,
        }

        response = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params=params,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 "
                    "(Linux; Android 13) "
                    "AppleWebKit/537.36 "
                    "Chrome/130 Mobile Safari/537.36"
                )
            },
            timeout=5,
        )

        response.raise_for_status()
        data = response.json()

        translated_parts = []

        if isinstance(data, list) and data:
            segments = data[0]

            if isinstance(segments, list):
                for segment in segments:
                    if (
                        isinstance(segment, list)
                        and segment
                        and segment[0]
                    ):
                        translated_parts.append(str(segment[0]))

        translated = "".join(translated_parts).strip()

        if translated and translated != text:
            cache[cache_key] = translated
            return translated

    except Exception:
        # Translation failure is not a Django error.
        # Do not print ConnectionError/traceback into the terminal.
        pass

    # --------------------------------------------------------
    # Secondary translator.
    # --------------------------------------------------------
    try:
        from deep_translator import GoogleTranslator

        translated = GoogleTranslator(
            source="om",
            target=language,
        ).translate(text)

        translated = str(translated or "").strip()

        if translated and translated != text:
            cache[cache_key] = translated
            return translated

    except Exception:
        pass

    # --------------------------------------------------------
    # No translator available.
    #
    # Do NOT pretend that an Oromo sentence is English or
    # Amharic. Returning the source here is technically safer
    # than inventing a translation, but the caller must treat
    # this as an unavailable translation.
    # --------------------------------------------------------
    return ""

def _dow_amharic_topic_clean(text):
    """
    Clean duplicated Amharic grammatical prefixes introduced when
    a translated topic already begins with የ.
    
    IMPORTANT:
    - Translation meaning is preserved.
    - User-entered DOW priority is never modified in the database.
    - DOW only.
    """
    value = str(text or "").strip()

    if not value:
        return ""

    # Remove accidental duplicate prefix only at the beginning.
    while value.startswith("የየ"):
        value = value[1:]

    return value.strip()



def _dow_translation_is_valid(source_text, translated_text, language):
    """
    Validate a DOW translation before it is placed into a
    selected-language activity.

    IMPORTANT:
    - Generic; no priority-specific hardcoding.
    - Does not modify the original priority.
    - Prevents Oromo source text from leaking into EN/AM output.
    - DOW-only.
    """
    source = str(source_text or "").strip()
    translated = str(translated_text or "").strip()
    language = (language or "").strip().lower()

    if not translated:
        return False

    if not source:
        return True

    if translated.casefold() == source.casefold():
        return False

    # Oromo characters/words that are strong indicators that the
    # returned value is still the original Oromo source.
    # This is a language-safety check, NOT a priority dictionary.
    if language == "en":
        forbidden = (
            " itti ", " fayyadama ", " teeknoloojii ",
            " waliin ", " ta'uun ", " hojjechuu ",
            " mala ", " baruu ", " barsiisuu ",
            " fooyyessuu ", " cimsuu ", " guddisuu ",
        )
    elif language == "am":
        forbidden = (
            " itti ", " fayyadama ", " teeknoloojii ",
            " waliin ", " ta'uun ", " hojjechuu ",
            " mala ", " baruu ", " barsiisuu ",
            " fooyyessuu ", " cimsuu ", " guddisuu ",
        )
    else:
        forbidden = ()

    probe = f" {translated.casefold()} "

    # Only reject when several obvious Oromo markers occur.
    hits = sum(1 for word in forbidden if word in probe)

    if hits >= 1:
        return False

    return True



def _dow_selected_topic_for_language(priority, language):
    """
    Return ONE consistent translated topic for one DOW priority
    and one selected language.

    IMPORTANT:
    - Generic; no priority-specific hardcoding.
    - Teacher-entered priority is never changed.
    - Only the cleaned topic is translated.
    - The same successful translation is reused for activities 1-5.
    - Failed translations are NEVER cached.
    - No fake fallback text is generated.
    - DOW-only.
    """
    priority = str(priority or "").strip()
    language = (language or "om").strip().lower()

    if not priority:
        return ""

    topic = _dow_topic_without_infinitive(priority)

    if language == "om":
        return topic

    if language not in {"en", "am"}:
        return topic

    cache = getattr(
        _dow_selected_topic_for_language,
        "_cache",
        None,
    )

    if cache is None:
        cache = {}
        _dow_selected_topic_for_language._cache = cache

    key = (topic, language)

    if key in cache and cache[key]:
        return cache[key]

    # --------------------------------------------------------
    # Try the cleaned topic more than once.
    #
    # A temporary network/translator failure must NOT become a
    # permanent empty cached result.
    # --------------------------------------------------------
    for attempt in range(3):
        translated = _dow_translate_text_dynamic(
            topic,
            language,
        )

        translated = str(translated or "").strip()

        if _dow_translation_is_valid(
            topic,
            translated,
            language,
        ):
            # Generic whitespace normalization only.
            # It does not translate, rewrite, or change the meaning.
            translated = str(translated or "").strip()

            if language == "am":
                translated = _dow_amharic_topic_clean(
                    translated
                )

            elif language == "en":
                # Generic English topic normalization.
                # This does NOT translate or alter the meaning.
                # It only prevents a translated topic from beginning
                # with an unnecessary sentence-style capital letter
                # when it is inserted after an English prefix.
                if translated:
                    translated = (
                        translated[:1].lower()
                        + translated[1:]
                    )

            if translated:
                cache[key] = translated
                return translated

        # Give the translator/cache a chance to retry on the
        # next attempt without storing an empty result.

    # --------------------------------------------------------
    # No valid translation was obtained.
    #
    # IMPORTANT:
    # Do NOT cache failure.
    # Do NOT create:
    #   "the selected DOW priority"
    #   "የተመረጠው የDOW ቅድሚያ"
    # --------------------------------------------------------
    return ""


def _dow_translate_priority_activity_item(
    priority,
    index,
    language="om",
):
    """
    Build one priority-based DOW activity dynamically.

    IMPORTANT:
    - Uses the actual user-entered DOW priority.
    - Does NOT modify the database.
    - Oromo is the source language.
    - English/Amharic translate the priority/topic only and
      build the activity/objective/change in the selected language.
    - Exactly five activities are supported for each priority.
    """

    priority = str(priority or "").strip()
    language = (
        language
        if language in {"om", "en", "am"}
        else "om"
    )

    try:
        index = int(index)
    except Exception:
        index = 1

    if index < 1:
        index = 1

    if index > 5:
        index = 5

    if not priority:
        priority = "DOW priority"

    # --------------------------------------------------------
    # Remove the common Oromo infinitive ending from the
    # displayed topic so generated sentences read naturally.
    # --------------------------------------------------------
    topic = priority

    removable_endings = (
        " fooyyessuu",
        " fooyyeessuu",
        " cimsuu",
        " guddisuu",
        " sirreessuu",
        " haaromsuu",
        " qopheessuu",
        " fooyyessuuf",
        " fooyyeessuuf",
        " cimsuuf",
        " guddisuuf",
        " sirreessuuf",
        " haaromsuuf",
        " qopheessuuf",
    )

    lower_topic = topic.lower()

    for ending in removable_endings:
        if lower_topic.endswith(ending):
            topic = topic[:-len(ending)].rstrip()
            break

    if not topic:
        topic = priority

    # --------------------------------------------------------
    # Afaan Oromoo
    # --------------------------------------------------------
    if language == "om":
        blueprint = _dow_priority_activity_blueprint(priority)

        if 1 <= index <= len(blueprint):
            item = blueprint[index - 1]

            return (
                str(item.get("activity_om", "") or "").strip(),
                str(item.get("objective_om", "") or "").strip(),
                str(item.get("change_om", "") or "").strip(),
            )

        return (
            f"{topic} irratti hojii gaggeessuu",
            f"{topic} irratti hojii barbaachisaa gaggeessuu.",
            f"{topic} irratti fooyya'iinsa ifa ta'e fiduu.",
        )

    # --------------------------------------------------------
    # English
    # --------------------------------------------------------
    if language == "en":
        translated_topic = _dow_selected_topic_for_language(
            priority,
            "en",
        )

        english = {
            1: (
                f"Assess the current status of {translated_topic}",
                f"Identify the current status of {translated_topic} "
                f"and determine where improvement is needed.",
                f"Create a clear understanding of {translated_topic} "
                f"and establish a basis for improvement.",
            ),
            2: (
                f"Identify deficiencies in {translated_topic}",
                f"Identify problems and deficiencies related to "
                f"{translated_topic} and focus on solutions.",
                f"Reduce problems and deficiencies related to "
                f"{translated_topic} and achieve better results.",
            ),
            3: (
                f"Develop a method for improving {translated_topic}",
                f"Use an appropriate working method to improve "
                f"{translated_topic} and put it into practice.",
                f"Improve performance by implementing improvement "
                f"activities related to {translated_topic}.",
            ),
            4: (
                f"Monitor and support {translated_topic}",
                f"Monitor improvement activities related to "
                f"{translated_topic}, provide necessary support, "
                f"and strengthen implementation.",
                f"Strengthen continuous improvement in "
                f"{translated_topic} and improve its implementation.",
            ),
            5: (
                f"Assess changes in {translated_topic}",
                f"Assess the changes achieved in {translated_topic}, "
                f"verify the results, and determine the next steps.",
                f"Bring measurable change in {translated_topic} "
                f"and ensure continuous improvement.",
            ),
        }

        return english[index]

    # --------------------------------------------------------
    # Amharic
    # --------------------------------------------------------
    translated_topic = _dow_selected_topic_for_language(
        priority,
        "am",
    )

    translated_topic = _dow_amharic_topic_clean(
        str(translated_topic or "").strip()
    )

    # Amharic prepositions such as ከ and በ should not
    # be attached to the possessive prefix የ.
    # Example:
    #   ከየእኔ  ->  ከእኔ
    #   በየእኔ  ->  በእኔ
    translated_topic_preposition = translated_topic
    if translated_topic_preposition.startswith("የ"):
        translated_topic_preposition = (
            translated_topic_preposition[1:].lstrip()
        )

    amharic = {
        1: (
            f"{translated_topic} የአሁኑን ሁኔታ መገምገም",
            f"{translated_topic} የአሁኑን ሁኔታ መለየት "
            f"እና መሻሻል የሚያስፈልገውን ቦታ መወሰን።",
            f"ስለ {translated_topic_preposition} ግልጽ ግንዛቤ መፍጠር "
            f"እና ለመሻሻል መሠረት ማዘጋጀት።",
        ),
        2: (
            f"{translated_topic} ጉድለቶችን መለየት",
            f"ከ{translated_topic_preposition} ጋር የተያያዙ "
            f"ችግሮችንና ጉድለቶችን መለየት "
            f"እና በመፍትሔ ላይ ማተኮር።",
            f"ከ{translated_topic_preposition} ጋር የተያያዙ "
            f"ችግሮችንና ጉድለቶችን መቀነስ "
            f"እና የተሻለ ውጤት ማምጣት።",
        ),
        3: (
            f"{translated_topic} ለማሻሻል ዘዴ ማዘጋጀት",
            f"ተስማሚ የሥራ ዘዴን በመጠቀም "
            f"{translated_topic} ማሻሻል እና በተግባር ላይ ማዋል።",
            f"በ{translated_topic_preposition} ላይ የማሻሻያ ተግባራትን "
            f"በተግባር ላይ በማዋል የተሻለ አፈጻጸም ማምጣት።",
        ),
        4: (
            f"{translated_topic} ክትትልና ድጋፍ ማድረግ",
            f"ከ{translated_topic_preposition} ጋር የተያያዙ "
            f"የማሻሻያ ሥራዎችን መከታተል፣ "
            f"አስፈላጊውን ድጋፍ መስጠት እና አፈጻጸሙን ማጠናከር።",
            f"በ{translated_topic_preposition} ላይ ቀጣይነት ያለውን "
            f"ማሻሻያ ማጠናከር እና አፈጻጸሙን ማሻሻል።",
        ),
        5: (
            f"በ{translated_topic_preposition} ላይ የተከሰቱ ለውጦችን መገምገም",
            f"በ{translated_topic_preposition} ላይ የተገኙ ለውጦችን "
            f"መገምገም፣ ውጤቶቹን ማረጋገጥ "
            f"እና ቀጣይ እርምጃዎችን መወሰን።",
            f"በ{translated_topic_preposition} ላይ ሊለካ የሚችል ለውጥ "
            f"ማምጣት እና ቀጣይነት ያለው መሻሻል ማረጋገጥ።",
        ),
    }

    return amharic[index]


def _dow_report_completed_activity_item(
    priority,
    serial_no,
    language="om",
):
    """
    Build first-person completed-action wording for an individual DOW teacher.
    Display-only: never changes DOWPlan or DOWActivity database values.
    No dynamic translation is used.
    """
    priority = str(priority or "").strip()
    language = language if language in {"om", "en", "am"} else "om"

    try:
        serial_no = int(serial_no)
    except (TypeError, ValueError):
        serial_no = 1

    serial_no = max(1, min(5, serial_no))

    topic = (
        _dow_topic_without_infinitive(priority)
        if priority and language == "om"
        else ""
    )

    if language == "om":
        completed = {
            1: (
                f"Haala {topic} yeroo ammaa jiru madaale.",
                f"Haala {topic} yeroo ammaa jiru adda baasee bakka fooyya'iinsi barbaachise murteesse.",
                f"{topic} irratti hubannoo ifa ta'e argadhe; fooyya'iinsaaf bu'uura uume.",
            ),
            2: (
                f"Hanqinoota {topic} adda baase.",
                f"Rakkoolee fi hanqinoota {topic} waliin walqabatan adda baasee furmaata irratti xiyyeeffadhe.",
                f"Rakkoolee fi hanqinoota {topic} waliin walqabatan hir'isee bu'aa fooyya'aa argadhe.",
            ),
            3: (
                f"{topic} irratti fooyya'iinsa fiduuf mala hojii qopheesse.",
                f"Mala hojii mijataa fayyadamuun {topic} fooyyeessee hojiirra oolcheera.",
                f"{topic} keessatti hojii fooyya'iinsaa hojiirra oolchee raawwii fooyya'aa argamsiise.",
            ),
            4: (
                f"Hordoffii fi deeggarsa {topic} irratti taasise.",
                f"{topic} irratti hojii fooyya'iinsaa hordofee deeggarsa barbaachisaa kenne; raawwii cimse.",
                f"{topic} irratti hojii fooyya'iinsaa itti fufsiisee, cimsee raawwii isaa fooyyesse.",
            ),
            5: (
                f"Jijjiirama {topic} irratti argame madaale.",
                f"{topic} irratti jijjiirama argame madaalee bu'aa isaa mirkaneesse; tarkaanfii itti aanu murteesse.",
                f"{topic} irratti jijjiirama madaalamuu danda'u fidee fooyya'iinsa itti fufiinsa qabu mirkaneesse.",
            ),
        }
        return completed[serial_no]

    if language == "en":
        completed = {
            1: (
                "I assessed the current situation of the selected priority issue.",
                "I identified the current situation and determined where improvement was needed.",
                "I gained a clear understanding of the issue and established a basis for improvement.",
            ),
            2: (
                "I identified the gaps related to the selected priority issue.",
                "I identified the related problems and gaps and focused on possible solutions.",
                "I worked to reduce the identified problems and achieved improvement.",
            ),
            3: (
                "I prepared an action approach to improve the selected priority issue.",
                "I applied an appropriate approach and carried out the planned improvement activities.",
                "I implemented improvement activities and achieved better performance.",
            ),
            4: (
                "I conducted follow-up and provided support for the selected priority issue.",
                "I followed up the improvement activities and provided the necessary support.",
                "I continued the improvement activities, strengthened them, and improved their implementation.",
            ),
            5: (
                "I assessed the changes achieved in the selected priority issue.",
                "I evaluated the changes, verified the results, and identified the next steps.",
                "I achieved measurable change and supported continuous improvement.",
            ),
        }
        return completed[serial_no]

    completed = {
        1: (
            "የተመረጠውን ቅድሚያ ጉዳይ የአሁኑን ሁኔታ ገምግሜአለሁ።",
            "ያለውን ሁኔታ ለይቼ ማሻሻያ የሚያስፈልግባቸውን ክፍተቶች ወስኛለሁ።",
            "ስለ ጉዳዩ ግልጽ ግንዛቤ አግኝቼ ለማሻሻያ መሠረት ፈጥሬአለሁ።",
        ),
        2: (
            "ከተመረጠው ቅድሚያ ጉዳይ ጋር የተያያዙ ክፍተቶችን ለይቻለሁ።",
            "ተያያዥ ችግሮችንና ክፍተቶችን ለይቼ በመፍትሔ ላይ አተኩሬአለሁ።",
            "የተለዩትን ችግሮች ለመቀነስ ሠርቼ መሻሻል አምጥቻለሁ።",
        ),
        3: (
            "የተመረጠውን ቅድሚያ ጉዳይ ለማሻሻል የሥራ ዘዴ አዘጋጅቻለሁ።",
            "ተስማሚ የሥራ ዘዴ ተጠቅሜ የታቀዱትን የማሻሻያ ተግባራት ተግብሬአለሁ።",
            "የማሻሻያ ተግባራትን ተግብሬ የተሻለ የሥራ አፈጻጸም አስመዝግቤአለሁ።",
        ),
        4: (
            "በተመረጠው ቅድሚያ ጉዳይ ላይ ክትትል አድርጌ ድጋፍ ሰጥቻለሁ።",
            "የማሻሻያ ተግባራትን ተከታትዬ አስፈላጊውን ድጋፍ ሰጥቻለሁ።",
            "የማሻሻያ ተግባራትን አስቀጥዬ አጠናክሬ አፈጻጸማቸውን አሻሽያለሁ።",
        ),
        5: (
            "በተመረጠው ቅድሚያ ጉዳይ ላይ የተገኙትን ለውጦች ገምግሜአለሁ።",
            "ለውጦቹን ገምግሜ ውጤቱን አረጋግጬ ቀጣይ እርምጃዎችን ወስኛለሁ።",
            "ሊለካ የሚችል ለውጥ አምጥቼ ቀጣይነት ያለውን መሻሻል አረጋግጫለሁ።",
        ),
    }
    return completed[serial_no]

def _dow_2016_planned_activity(activity, language="om"):
    """
    DOW karoora/detail/PDF keessatti jechoota karooraa agarsiisi.
    Display-only: DOWPlan ykn DOWActivity database irratti hin barreessu.
    Gabaasa raawwii keessatti hin fayyadamu.
    """
    import copy

    try:
        display_activity = copy.copy(activity)
    except Exception:
        display_activity = activity

    language = language if language in {"om", "en", "am"} else "om"

    try:
        module_no = int(getattr(activity, "module_no", 0) or 0)
        serial_no = int(getattr(activity, "serial_no", 0) or 0)
    except (TypeError, ValueError):
        return display_activity

    if module_no not in (1, 2, 3) or serial_no not in (1, 2, 3, 4, 5):
        return display_activity

    plan = getattr(activity, "plan", None)

    if plan is None:
        plan_id = getattr(activity, "plan_id", None)
        if plan_id:
            try:
                from .models import DOWPlan
                plan = DOWPlan.objects.filter(pk=plan_id).first()
            except Exception:
                plan = None

    if plan is None:
        return display_activity

    priority_field = {
        1: "priority_issue",
        2: "priority_issue_2",
        3: "priority_issue_3",
    }[module_no]

    # The teacher-entered priority is read-only and remains unchanged.
    priority = str(getattr(plan, priority_field, "") or "").strip()
    if not priority:
        return display_activity

    try:
        planned_item = _dow_translate_priority_activity_item(
            priority,
            serial_no,
            language,
        )
    except Exception:
        planned_item = None

    if not planned_item or len(planned_item) < 3:
        return display_activity

    for field, value in zip(
        ("activity_type", "objective", "expected_change"),
        planned_item[:3],
    ):
        value = str(value or "").strip()
        if value:
            try:
                setattr(display_activity, field, value)
            except Exception:
                pass

    return display_activity

def _dow_2016_localized_activity(activity, language="om"):
    """
    Display/PDF localization for the DOW implementation report.

    IMPORTANT:
    - This function is REPORT DISPLAY ONLY.
    - It uses COMPLETED-ACTION wording, not planning/infinitive wording.
    - Database DOWActivity values are NEVER modified.
    - Database priority fields are NEVER modified.
    - Module/serial numbers and database hours remain unchanged.
    - This is DOW-only.
    """
    language = (
        language
        if language in {"om", "en", "am"}
        else "om"
    )

    try:
        import copy
        display_activity = copy.copy(activity)
    except Exception:
        display_activity = activity

    try:
        module_no = int(
            getattr(activity, "module_no", 0) or 0
        )
        serial_no = int(
            getattr(activity, "serial_no", 0) or 0
        )
    except Exception:
        module_no = 0
        serial_no = 0

    if module_no not in (1, 2, 3):
        return display_activity

    if not (1 <= serial_no <= 5):
        return display_activity

    # --------------------------------------------------------
    # Get the original teacher-entered DOW priority.
    # This value is READ ONLY.
    # --------------------------------------------------------
    priority = ""

    try:
        plan = getattr(activity, "plan", None)

        if plan is None:
            plan_id = getattr(activity, "plan_id", None)

            if plan_id:
                from .models import DOWPlan

                plan = DOWPlan.objects.filter(
                    id=plan_id
                ).first()

        if plan is not None:
            if module_no == 1:
                priority = str(
                    getattr(plan, "priority_issue", "") or ""
                ).strip()

            elif module_no == 2:
                priority = str(
                    getattr(plan, "priority_issue_2", "") or ""
                ).strip()

            elif module_no == 3:
                priority = str(
                    getattr(plan, "priority_issue_3", "") or ""
                ).strip()

    except Exception:
        priority = ""

    # --------------------------------------------------------
    # COMPLETED-ACTION REPORT TEXT.
    #
    # Do NOT use _dow_translate_priority_activity_item()
    # here because that function intentionally produces
    # planning-style wording such as "to identify", "to improve",
    # "to prepare", etc.
    # --------------------------------------------------------
    if priority:
        try:
            completed_item = _dow_report_completed_activity_item(
                priority,
                serial_no,
                language,
            )
        except Exception:
            completed_item = ()

        if completed_item:
            activity_type = str(
                completed_item[0] or ""
            ).strip()

            objective = str(
                completed_item[1] or ""
            ).strip()

            expected_change = str(
                completed_item[2] or ""
            ).strip()

            if activity_type:
                try:
                    display_activity.activity_type = activity_type
                except Exception:
                    pass

            if objective:
                try:
                    display_activity.objective = objective
                except Exception:
                    pass

            if expected_change:
                try:
                    display_activity.expected_change = expected_change
                except Exception:
                    pass

    return display_activity

def _dow_scholar_activities(priority, module_no=1, *args, language="om", **kwargs):
    """
    DOW 2016 activity structure.

    `priority` is deliberately dynamic.
    It is NOT used to invent the source activity titles.
    """

    rows = _dow_2016_module_source(module_no)

    result = []

    for activity_type, objective, hours in rows:
        result.append({
            "activity_type": activity_type,
            "objective": objective,
            "expected_change": "",
            "indicator": "",
            "hours": hours,
            "participants": "",
            "responsible": "",
        })

    return result


def _dow_2016_language_pack(language="om"):
    """
    Complete DOW 2016 UI/content language pack.

    IMPORTANT:
    - No language mixing.
    - Oromo uses the source terminology.
    - English and Amharic use the corresponding complete labels.
    - Annual/Daily/Weekly logic is untouched.
    """
    language = (language or "om").lower()

    if language == "en":
        return {
            "title": "CONTINUOUS PROFESSIONAL DEVELOPMENT (CPD) INDIVIDUAL PLAN",
            "year_plan": "ANNUAL CPD PLAN",
            "introduction": "Introduction",
            "objectives": "Objectives",
            "goal": "Goal",
            "three_needs": "My Three CPD Needs",
            "individual_plan": "Individual CPD Plan",
            "module": "CPD Module",
            "school": "School Name",
            "teacher": "CPD Teacher / Coordinator",
            "subject": "Subject",
            "academic_year": "Academic Year",
            "module_topic": "Individual CPD Module Topic",
            "priority": "Three CPD Priority Issues",
            "desired_change": "What change do you want to see?",
            "participants": "Who participates in CPD?",
            "responsible": "Who is responsible?",
            "duration": "Duration",
            "place": "Place",
            "resources": "Required Resources",
            "activity_type": "Type of Session",
            "objective_session": "Objective of Session",
            "hours": "Time / Hours",
            "signature": "Signature",
            "teacher_signature": "Teacher Signature",
            "coordinator_signature": "CPD Coordinator Signature",
            "student": "Students",
            "teachers": "Teachers",
            "department": "Subject Department",
            "needs": [
                "Improve my teaching and learning methods",
                "Improve the use of technology",
                "Improve working collaboratively with subject leaders",
            ],
            "intro_text": (
                "Continuous Professional Development is a process through which "
                "teachers continuously strengthen their professional knowledge, "
                "skills and practice. This individual DOW plan focuses on the "
                "three identified professional needs and on applying the resulting "
                "improvements in classroom practice."
            ),
            "goal_text": (
                "The main goal of this DOW plan is to strengthen teacher professional "
                "growth through practical work, collaboration, implementation, "
                "evidence-based reflection and continuous improvement."
            ),
        }

    if language == "am":
        return {
            "title": "የቀጣይ ሙያዊ ልማት የግል ዕቅድ",
            "year_plan": "የዓመት የቀጣይ ሙያዊ ልማት ዕቅድ",
            "introduction": "መግቢያ",
            "objectives": "ዓላማ",
            "goal": "ግብ",
            "three_needs": "ሦስቱ የቀጣይ ሙያዊ ልማት ፍላጎቶቼ",
            "individual_plan": "የግል ቀጣይ ሙያዊ ልማት ዕቅድ",
            "module": "የቀጣይ ሙያዊ ልማት ሞጁል",
            "school": "የትምህርት ቤት ስም",
            "teacher": "የቀጣይ ሙያዊ ልማት መምህር / አስተባባሪ",
            "subject": "የትምህርት ዓይነት",
            "academic_year": "የትምህርት ዘመን",
            "module_topic": "የግል የቀጣይ ሙያዊ ልማት ሞጁል ርዕስ",
            "priority": "ሦስቱ ቅድሚያ የተሰጣቸው የቀጣይ ሙያዊ ልማት ጉዳዮች",
            "desired_change": "ምን ለውጥ ማየት ይፈልጋሉ?",
            "participants": "በቀጣይ ሙያዊ ልማት የሚሳተፉ ማን ናቸው?",
            "responsible": "ተጠያቂው ማን ነው?",
            "duration": "የጊዜ ቆይታ",
            "place": "ቦታ",
            "resources": "አስፈላጊ ግብዓቶች",
            "activity_type": "የክፍለ ጊዜ ዓይነት",
            "objective_session": "የክፍለ ጊዜ ዓላማ",
            "hours": "ጊዜ / ሰዓት",
            "signature": "ፊርማ",
            "teacher_signature": "የመምህር ፊርማ",
            "coordinator_signature": "የቀጣይ ሙያዊ ልማት አስተባባሪ ፊርማ",
            "student": "ተማሪዎች",
            "teachers": "መምህራን",
            "department": "የትምህርት ክፍል",
            "needs": [
                "የመማርና ማስተማር ዘዴን ማሻሻል",
                "የቴክኖሎጂ አጠቃቀምን ማሻሻል",
                "ከዋና መምህራን ጋር በትብብር መስራትን ማሻሻል",
            ],
            "intro_text": (
                "የቀጣይነት ያለው የሙያ ልማት መምህራን የሙያ እውቀታቸውን፣ "
                "ክህሎታቸውንና የሥራ አፈጻጸማቸውን በቀጣይነት የሚያሻሽሉበት ሂደት ነው።"
            ),
            "goal_text": (
                "የዚህ የቀጣይ ሙያዊ ልማት ዕቅድ ዋና ግብ በተግባራዊ ሥራ፣ ትብብር፣ ትግበራ፣ "
                "በማስረጃ ላይ በተመሠረተ ግምገማና በቀጣይነት ማሻሻያ የመምህሩን የሙያ እድገት ማጠናከር ነው።"
            ),
        }

    return {
        "title": "KAROORA DAGAAGINA OGUMMAA WALITTI FUFaa (DOW) DHUUNFAA",
        "year_plan": "KAROORA DOW WAGGAA",
        "introduction": "Seensa",
        "objectives": "Kaayyoo",
        "goal": "Galma",
        "three_needs": "Fedhiiwwan Sadan DOW Kiyya",
        "individual_plan": "Karoora Dhuunfaa DOW",
        "module": "Moojula DOW",
        "school": "Maqaa Mana Barumsaa",
        "teacher": "Maqaa Barsiisaa Qindeessaa DOW",
        "subject": "Gosa Barnootaa",
        "academic_year": "Bara Barnootaa",
        "module_topic": "Mata-duree Moojulii Dhuunfaa DOW",
        "priority": "Mata-dureewwan DOW Sadii",
        "desired_change": "Jijjiiramni arguu barbaaddu maali?",
        "participants": "Eenyutu DOW irratti hirmaata?",
        "responsible": "Eenyutu itti gaafatama?",
        "duration": "Yeroo",
        "place": "Iddoo",
        "resources": "Leecalloo barbaachisu",
        "activity_type": "Gosa Wayitii Xixiqqaa",
        "objective_session": "Kaayyoo Wayitii Xixiqqaa",
        "hours": "Yeroo / Sa'aatii",
        "signature": "Mallattoo",
        "teacher_signature": "Mallattoo Barsiisaa",
        "coordinator_signature": "Mallattoo Qindeessaa DOW",
        "student": "Barattoota",
        "teachers": "Barsiisota",
        "department": "Muummee B/Herregaa",
        "needs": [
            "Mala baruu fi barsiisuu koo fooyyessuu",
            "Haala itti fayyadama teeknoloojii fooyyessuu",
            "Barsiisota muummee waliin ta'uun hojjechuu fooyyessuu",
        ],
        "intro_text": (
            "Dagaaginni Ogummaa Walitti Fufaa (DOW) adeemsa barsiisaan beekumsa, "
            "dandeettii fi mala hojii isaa itti fufiinsaan fooyyeessu dha. "
            "Karoora dhuunfaa DOW kun fedhiiwwan ogummaa sadii irratti xiyyeeffachuun "
            "jijjiirama hojii keessatti mul'atu mirkaneessuuf qophaa'e."
        ),
        "goal_text": (
            "Galmi guddaan DOW kanaa guddina ogummaa barsiisaa hojii qabatamaa keessatti "
            "mul'atu mirkaneessuudha. Kana jechuun mata-duree DOW sadan irratti beekumsa "
            "fi dandeettii cimsuun, hojii keessatti mala fooyya'aa hojiirra oolchuun, "
            "hirmaannaa fi muuxannoo waljijjiiruun, jijjiirama argame ragaa irratti "
            "hundaa'uun madaaluu fi bu'aa madaallii irraa barachuun fooyya'iinsa itti "
            "fufiinsa qabu diriirsuu dha."
        ),
    }



# ============================================================
# DOW DYNAMIC CONTENT ENGINE
# DOW ONLY - Annual/Daily/Weekly hin tuqu
# ============================================================

def _dow_reference_hours():
    return {
        1: [3, 4, 4, 4, 5],
        2: [3, 4, 4, 5, 4],
        3: [3, 4, 5, 3, 5],
    }


# ============================================================
# DOW SELECTED LANGUAGE PRIORITIES
# DOW ONLY - display localization; DB values are unchanged
# ============================================================

def _dow_normalize_plan_activity_hours(plan):
    source_hours = {
        1: [3, 4, 4, 4, 5],
        2: [3, 4, 4, 5, 4],
        3: [3, 4, 5, 3, 5],
    }

    activities = list(
        DOWActivity.objects.filter(plan=plan)
        .order_by("module_no", "serial_no", "id")
    )

    responsible_fallback = (
        getattr(plan, "responsible_people", None)
        or getattr(plan.teacher, "get_full_name", lambda: "")()
        or "DOW"
    )

    participant_fallback = (
        getattr(plan, "participants", None)
        or "Barattoota; Barsiisota"
    )

    for module_no, expected in source_hours.items():
        priority_field = {
            1: "priority_issue",
            2: "priority_issue_2",
            3: "priority_issue_3",
        }[module_no]
        priority = str(getattr(plan, priority_field, "") or "").strip()
        priority_participants, priority_responsible = _dow_priority_roles(priority, "om")
        rows = [
            x for x in activities
            if int(x.module_no or 0) == module_no
        ][:5]

        for index, hour in enumerate(expected):
            if index >= len(rows):
                continue

            row = rows[index]
            row.hours = hour

            if priority:
                row.responsible = priority_responsible
                row.participants = priority_participants

            row.save(update_fields=[
                "hours",
                "responsible",
                "participants",
            ])

    return list(
        DOWActivity.objects.filter(plan=plan)
        .order_by("module_no", "serial_no", "id")
    )

def _dow_repair_plan_activities(plan):
    """
    Rebuild DOW activities from the three user-entered priorities.

    IMPORTANT:
    - User-entered DOW priorities are NEVER modified.
    - Database DOWActivity content is stored in canonical Afaan Oromoo.
    - Selected English/Amharic language is ONLY a display/PDF concern.
    - The selected language of the plan must NOT be written into the
      canonical DOWActivity source fields.
    - Official 2016 hour allocation is preserved.
    - Existing dates/times/evidence/status/results/reflection are preserved.
    - Annual/Daily/Weekly lesson-plan logic is untouched.
    """

    source_hours = {
        1: [3, 4, 4, 4, 5],
        2: [3, 4, 4, 5, 4],
        3: [3, 4, 5, 3, 5],
    }

    priorities = {
        1: str(
            getattr(plan, "priority_issue", "") or ""
        ).strip(),
        2: str(
            getattr(plan, "priority_issue_2", "") or ""
        ).strip(),
        3: str(
            getattr(plan, "priority_issue_3", "") or ""
        ).strip(),
    }

    responsible_fallback = (
        getattr(plan, "responsible_people", "")
        or getattr(
            plan.teacher,
            "get_full_name",
            lambda: "",
        )()
        or getattr(
            plan.teacher,
            "username",
            "",
        )
        or "DOW"
    )

    participant_fallback = (
        getattr(plan, "participants", "")
        or "Barattoota; Barsiisota"
    )

    for module_no in (1, 2, 3):
        priority = priorities[module_no]

        if not priority:
            continue
        priority_participants, priority_responsible = _dow_priority_roles(priority, "om")

        # ========================================================
        # CANONICAL SOURCE
        # ========================================================
        # NEVER use plan.language here.
        #
        # The database source must remain Afaan Oromoo.
        # English/Amharic are generated later by
        # _dow_2016_localized_activity().
        # ========================================================

        blueprint = _dow_priority_activity_blueprint(priority)

        existing = list(
            DOWActivity.objects.filter(
                plan=plan,
                module_no=module_no,
            ).order_by(
                "serial_no",
                "id",
            )
        )

        for index, item in enumerate(blueprint[:5]):
            serial_no = index + 1
            hours = source_hours[module_no][index]

            # ----------------------------------------------------
            # ALWAYS use the canonical Afaan Oromoo blueprint.
            # ----------------------------------------------------
            activity_type = str(
                item.get("activity_om", "") or ""
            ).strip()

            objective = str(
                item.get("objective_om", "") or ""
            ).strip()

            expected_change = str(
                item.get("change_om", "") or ""
            ).strip()

            # ----------------------------------------------------
            # Safety fallback if a blueprint field is empty.
            # ----------------------------------------------------
            if not activity_type:
                activity_type = (
                    f"{priority} irratti hojii gaggeessuu"
                )

            if not objective:
                objective = (
                    f"{priority} irratti hojii "
                    f"barbaachisaa gaggeessuu."
                )

            if not expected_change:
                expected_change = (
                    f"{priority} irratti fooyya'iinsa "
                    f"ifa ta'e fiduu."
                )

            # ----------------------------------------------------
            # UPDATE EXISTING ROW
            # ----------------------------------------------------
            if index < len(existing):
                row = existing[index]
                changed = False

                if row.serial_no != serial_no:
                    row.serial_no = serial_no
                    changed = True

                if row.module_no != module_no:
                    row.module_no = module_no
                    changed = True

                if row.activity_type != activity_type:
                    row.activity_type = activity_type
                    changed = True

                if row.objective != objective:
                    row.objective = objective
                    changed = True

                if row.expected_change != expected_change:
                    row.expected_change = expected_change
                    changed = True

                # Official 2016 DOW hours.
                if (
                    row.hours is None
                    or float(row.hours) != float(hours)
                ):
                    row.hours = hours
                    changed = True

                if row.responsible != priority_responsible:
                    row.responsible = priority_responsible
                    changed = True

                if row.participants != priority_participants:
                    row.participants = priority_participants
                    changed = True

                # NEVER MODIFY THESE EXISTING IMPLEMENTATION DATA:
                #
                # start_date
                # end_date
                # start_time
                # end_time
                # evidence
                # implementation_status
                # actual_result
                # reflection
                # indicator
                # baseline
                # target
                # means_of_verification
                # timeframe
                # ------------------------------------------------

                if changed:
                    row.save()

            # ----------------------------------------------------
            # CREATE MISSING ROW
            # ----------------------------------------------------
            else:
                DOWActivity.objects.create(
                    plan=plan,
                    serial_no=serial_no,
                    module_no=module_no,
                    activity_type=activity_type,
                    timeframe="",
                    objective=objective,
                    expected_change=expected_change,
                    indicator="",
                    baseline="",
                    target="",
                    means_of_verification="",
                    participants=priority_participants,
                    responsible=priority_responsible,
                    hours=hours,
                    evidence="",
                    implementation_status="PLANNED",
                    actual_result="",
                    reflection="",
                )

    return list(
        DOWActivity.objects.filter(
            plan=plan
        ).order_by(
            "module_no",
            "serial_no",
            "id",
        )
    )


def _dow_dynamic_localize_activities(plan):
    """
    Keep DOW activities exactly as generated/saved from the 2016 reference
    activity structure.

    IMPORTANT:
    - Do not replace user-entered DOW priorities.
    - Do not replace reference activity_type/objective with generic AI text.
    - Do not change activity hours when Detail/PDF is opened.
    - Return the existing database activities in their saved order.
    """
    return list(
        plan.activities.order_by("module_no", "serial_no", "id")
    )


def _dow_selected_language_priorities(priorities, language="om"):
    """
    Display-only localization of teacher-entered DOW priority titles.
    Never writes translations back to the database.
    """
    language = (language or "om").strip().lower()
    result = []

    fallback = {
        "en": "Selected DOW priority",
        "am": "የተመረጠው የDOW ቅድሚያ ጉዳይ",
    }

    for value in priorities or []:
        original = str(value or "").strip()

        if not original:
            result.append("")
            continue

        if language == "om":
            result.append(original)
            continue

        translated = ""
        try:
            translated = str(
                _dow_translate_text_dynamic(original, language=language) or ""
            ).strip()
        except Exception:
            translated = ""

        # An unchanged result is NOT proof of successful translation.
        # Do not leak the original title into English/Amharic output.
        if translated and translated.casefold() != original.casefold():
            result.append(translated)
        else:
            result.append(fallback.get(language, ""))

    while len(result) < 3:
        result.append("")

    return result[:3]


def _dow_dynamic_generated_content(priority1, priority2, priority3, language="om"):
    """
    Generate DOW scholarly content directly from the three
    priorities entered by the teacher.

    No OpenAI API is required here.
    User-entered priorities remain the source data.
    """

    language = language if language in {"om", "en", "am"} else "om"

    p1 = str(priority1 or "").strip()
    p2 = str(priority2 or "").strip()
    p3 = str(priority3 or "").strip()

    priorities = [p1, p2, p3]

    # Display-only localization.
    # Database priority values remain unchanged.
    display_priorities = _dow_selected_language_priorities(
        priorities,
        language=language,
    )

    if language == "en":
        overview = (
            "This individual CPD plan is prepared around the three priority "
            "issues identified by the teacher. The plan connects professional "
            "learning, classroom practice, follow-up, reflection and evidence "
            "of improvement. Each module is directly linked to its corresponding "
            "priority issue."
        )
        objective = (
            f"1. Strengthen professional practice related to CPD Priority 1: "
            f"{display_priorities[0]}. "
            f"2. Improve practice and experience related to CPD Priority 2: "
            f"{display_priorities[1]}. "
            f"3. Strengthen implementation and improvement related to CPD Priority 3: "
            f"{display_priorities[2]}."
        )
        goal = (
            "To achieve measurable professional and classroom improvement "
            "through continuous learning, practical application, follow-up, "
            "reflection and evidence-based improvement."
        )
        activity_types = [
            "Professional learning and preparation",
            "Classroom / lesson implementation",
            "Analysis, peer review and improvement",
            "Follow-up and feedback",
            "Evidence review and improvement",
        ]
        activity_objectives = [
            "Study and strengthen professional knowledge directly related to the selected CPD priority.",
            "Apply the selected CPD priority in practical teaching and learning activities.",
            "Analyze implementation, receive peer feedback and improve the practice.",
            "Follow up implementation and use feedback to strengthen the selected practice.",
            "Review evidence of results and identify further improvement actions.",
        ]

    elif language == "am":
        overview = (
            "ይህ የግል የቀጣይ ሙያዊ ልማት ዕቅድ በመምህሩ በተለዩ ሦስት የቅድሚያ ጉዳዮች ላይ "
            "የተመሠረተ ነው። ዕቅዱ የሙያ ትምህርትን፣ የክፍል ውስጥ ተግባርን፣ "
            "ክትትልን፣ ነፀብራቅን እና የማሻሻያ ማስረጃን ያገናኛል።"
        )
        objective = (
            f"1. ከቅድሚያ ጉዳይ 1 ጋር የተያያዘ የሙያ ብቃትን ማጠናከር፦ {display_priorities[0]}። "
            f"2. ከቅድሚያ ጉዳይ 2 ጋር የተያያዘ የሙያ አፈጻጸምን ማሻሻል፦ {display_priorities[1]}። "
            f"3. ከቅድሚያ ጉዳይ 3 ጋር የተያያዘ ተግባራዊ አፈጻጸምን ማጠናከር፦ {display_priorities[2]}።"
        )
        goal = (
            "በቀጣይነት ትምህርት፣ ተግባራዊ አፈጻጸም፣ ክትትል፣ "
            "ነፀብራቅ እና በማስረጃ የተደገፈ ማሻሻያ በመጠቀም "
            "የሙያና የክፍል ውስጥ ማሻሻያ ማስመዝገብ።"
        )
        activity_types = [
            "የሙያ ትምህርትና ዝግጅት",
            "የክፍል / ትምህርት ተግባራዊ አፈጻጸም",
            "ትንተና፣ የእኩዮች ግምገማና ማሻሻያ",
            "ክትትልና ግብረመልስ",
            "የውጤት ማስረጃ ግምገማና ማሻሻያ",
        ]
        activity_objectives = [
            "ከተመረጠው የቀጣይ ሙያዊ ልማት ቅድሚያ ጉዳይ ጋር በቀጥታ የተያያዘ የሙያ እውቀትን ማጠናከር።",
            "የተመረጠውን የቀጣይ ሙያዊ ልማት ቅድሚያ ጉዳይ በትምህርት ተግባር ላይ መተግበር።",
            "ተግባሩን መተንተን፣ የእኩዮችን ግብረመልስ መቀበልና ልምዱን ማሻሻል።",
            "ተግባሩን መከታተልና ግብረመልስን በመጠቀም አፈጻጸሙን ማጠናከር።",
            "የውጤት ማስረጃን መገምገምና ተጨማሪ የማሻሻያ እርምጃ መለየት።",
        ]

    else:
        overview = (
            "Karoora DOW dhuunfaa kun mata-dureewwan dursa kennaman sadan "
            "barsiisaan adda baase irratti hundaa'a. Karooraan kun barumsa "
            "ogummaa, hojii daree, hordoffii, yaada deebii, xiinxalaa fi "
            "ragaa fooyya'iinsaa walitti hidha. Moojuliiwwan hundi mata-duree "
            "DOW isaaniin kallattiin walqabatu."
        )
        objective = (
            f"1. Ogummaa hojii mata-duree DOW 1ffaa waliin walqabatu cimsuu: {display_priorities[0]}. "
            f"2. Hojii fi muuxannoo mata-duree DOW 2ffaa waliin walqabatu fooyyessuu: {display_priorities[1]}. "
            f"3. Hojii irra oolmaa fi fooyya'iinsa mata-duree DOW 3ffaa waliin walqabatu cimsuu: {display_priorities[2]}."
        )
        goal = (
            "Barumsa itti fufiinsa qabu, hojii irra oolmaa, hordoffii, "
            "yaada deebii fi ragaa bu'aa irratti hundaa'uun fooyya'iinsa "
            "ogummaa fi hojii daree keessatti galmeessuu."
        )
        activity_types = [
            "Barumsa fi qophii ogummaa",
            "Hojii irra oolmaa daree/barnootaa",
            "Xiinxala, gamaaggama hiriyyaa fi fooyya'iinsa",
            "Hordoffii fi yaada",
            "Qorannoo bu'aa fi fooyya'iinsa",
        ]
        activity_objectives = [
            "Ogummaa mata-duree DOW filatame waliin kallattiin walqabatu dubbisuu, qorachuu fi cimsuu.",
            "Mata-duree DOW filatame hojii baruu fi barsiisuu keessatti hojii irra oolchuu.",
            "Hojii irra oolmaa xiinxaluu, yaada hiriyyaa fudhachuu fi hojii fooyyessuu.",
            "Hojii irra oolmaa hordofuu fi yaada deebii fayyadamuun hojii cimsuu.",
            "Ragaa bu'aa qorachuu fi tarkaanfii fooyya'iinsaa itti aanu adda baasuu.",
        ]

    return {
        "overview": overview,
        "objective": objective,
        "goal": goal,
        # Display only. The original database priority values are unchanged.
        "priorities": display_priorities,
        "activity_types": activity_types,
        "activity_objectives": activity_objectives,
        "hours": _dow_reference_hours(),
    }


# Override the old scholar generator for DOW.
# The last definition is intentionally used by dow_create/dow_pdf.
def _dow_scholar_content(priority1, priority2, priority3, language="om"):
    return _dow_dynamic_generated_content(
        priority1, priority2, priority3, language=language
    )


@role_required("TEACHER", "ADMIN")
def dow_create(request):
    """
    DOW annual plan creator.

    IMPORTANT:
    - DOW ONLY.
    - Annual/Daily/Weekly lesson-plan logic is untouched.
    - User-entered DOW priorities are preserved verbatim.
    - Generated content follows the selected language only.
    """
    user = _teacher(request)
    plan = None

    if request.method == "POST":
        # DOW language:
        # Read the actual language selector first.
        # The selector is explicitly associated with the create form,
        # so this does not depend only on JavaScript/hidden fields.
        language = (
            request.POST.get("dow_language")
            or request.POST.get("language")
            or "om"
        ).strip().lower()

        if language not in {"om", "en", "am"}:
            language = "om"

        priority_issue = request.POST.get("priority_issue", "").strip()
        priority_issue_2 = request.POST.get("priority_issue_2", "").strip()
        priority_issue_3 = request.POST.get("priority_issue_3", "").strip()

        participants = request.POST.get("participants", "").strip()
        responsible_people = request.POST.get("responsible_people", "").strip()
        place = request.POST.get("place", "").strip()
        resources = request.POST.get("resources", "").strip()
        baseline_strength = request.POST.get("baseline_strength", "").strip()
        improvement_need = request.POST.get("improvement_need", "").strip()

        subject = None
        classroom = None
        academic_year_obj = None

        try:
            subject_id = request.POST.get("subject", "").strip()
            model = DOWPlan._meta.get_field("subject").remote_field.model
            if subject_id:
                subject = model.objects.filter(pk=subject_id).first()
        except Exception:
            subject = None
        # Resolve classroom from submitted DB value first.
        # If the form does not submit classroom, use the teacher's
        # existing Mathematics classroom where available.
        if classroom is None:
            try:
                CR = DOWPlan._meta.get_field("classroom").remote_field.model

                classroom_id = (
                    request.POST.get("classroom", "").strip()
                    or request.POST.get("classroom_id", "").strip()
                )

                if classroom_id:
                    classroom = CR.objects.filter(pk=classroom_id).first()

                if classroom is None:
                    qs = CR.objects.all()

                    if subject is not None:
                        qs = qs.filter(
                            subject=subject
                        ) if "subject" in {
                            f.name for f in CR._meta.get_fields()
                        } else qs

                    classroom = qs.order_by("id").first()
            except Exception:
                classroom = None

        try:
            ay_id = request.POST.get("academic_year_obj", "").strip()
            model = DOWPlan._meta.get_field("academic_year_obj").remote_field.model
            if ay_id:
                academic_year_obj = model.objects.filter(pk=ay_id).first()
        except Exception:
            academic_year_obj = None

        academic_year = request.POST.get("academic_year", "").strip()

        teacher_name = user.get_full_name() or user.username
        school_obj = getattr(classroom, "school", None)
        school_name = getattr(school_obj, "school_name", "") or ""

        # ----------------------------------------------------
        # LOCAL DOW GENERATION
        # ----------------------------------------------------
        prompt = "\n".join([
            f"Teacher: {teacher_name}",
            f"School: {school_name}",
            f"Subject: {getattr(subject, 'name', '') if subject else ''}",
            f"Academic Year: {academic_year or getattr(academic_year_obj, 'name', '') or ''}",
            f"DOW Priority 1: {priority_issue}",
            f"DOW Priority 2: {priority_issue_2}",
            f"DOW Priority 3: {priority_issue_3}",
        ])

        ai = _dow_ai_generate(prompt, language=language) or {}

        # ----------------------------------------------------
        # SCHOLARLY DOW SECTIONS
        # Seensa -> Kaayyoo -> Galma are generated directly
        # from the three user-entered DOW priorities.
        # ----------------------------------------------------
        scholar = _dow_scholar_content(
            priority_issue,
            priority_issue_2,
            priority_issue_3,
            language=language,
        )

        overview = scholar["overview"]
        desired_change = scholar["objective"]
        recommendation = scholar["goal"]


        if not overview:
            if language == "om":
                overview = (
                    f"Karoora DOW kun mata-dureewwan dursa kennameef sadii irratti "
                    f"hundaa'uun guddina ogummaa barsiisaa fi fooyya'iinsa hojii "
                    f"barnootaa cimsuuf qophaa'e. Dursa tokkoon tokkoon isaa keessatti "
                    f"hojiiwwan, yeroo, hirmaattota fi bu'aa eegamu qindaa'aniiru."
                )
            elif language == "en":
                overview = (
                    "This DOW plan is prepared around three priority areas to "
                    "strengthen teacher professional development and improve "
                    "educational practice. Activities, time, participants and "
                    "expected changes are organized under each priority."
                )
            else:
                overview = (
                    "ይህ የቀጣይ ሙያዊ ልማት ዕቅድ የመምህሩን ሙያዊ እድገትና የትምህርት "
                    "ሥራ ማሻሻያ ለማጠናከር በሶስት ቅድሚያ ጉዳዮች ላይ "
                    "በመመስረት ተዘጋጅቷል።"
                )

        if not desired_change:
            if language == "om":
                desired_change = (
                    "Dandeettii fi hojii barsiisaa fooyyeessuun, "
                    "rakkoolee dursa kennameef irratti jijjiirama mul'ataa fiduu."
                )
            elif language == "en":
                desired_change = (
                    "To improve teacher practice and professional capacity and "
                    "bring measurable improvement to the identified priority areas."
                )
            else:
                desired_change = (
                    "የመምህሩን አፈጻጸምና ሙያዊ ችሎታ በማሻሻል በተለዩ "
                    "ቅድሚያ ጉዳዮች ላይ የሚታይ ለውጥ ማምጣት።"
                )

        if not recommendation:
            if language == "om":
                recommendation = (
                    "Dandeettii ogummaa cimsuun, hojiiwwan DOW yeroo isaanii "
                    "eeggatanii raawwachuun, ragaa raawwii walitti qabuun fi "
                    "fooyya'iinsa itti fufiinsa qabu mirkaneessuu."
                )
            elif language == "en":
                recommendation = (
                    "Strengthen professional capacity, implement DOW activities "
                    "within the planned time, document evidence and sustain improvement."
                )
            else:
                recommendation = (
                    "ሙያዊ ችሎታን ማጠናከር፣ የቀጣይ ሙያዊ ልማት ተግባራትን በታቀደው ጊዜ "
                    "ማከናወን፣ የአፈጻጸም ማስረጃ መሰብሰብና ቀጣይ ማሻሻያን ማረጋገጥ።"
                )

        if not baseline_strength:
            baseline_strength = ai.get("baseline_strength", "")

        if not improvement_need:
            improvement_need = ai.get("improvement_need", "")

        # ----------------------------------------------------
        # SAVE DOW PLAN
        # ----------------------------------------------------
        plan = DOWPlan.objects.create(
            teacher=user,
            teacher_name=request.POST.get(
                "teacher_name", ""
            ).strip(),
            dow_coordinator_name=request.POST.get(
                "dow_coordinator_name", ""
            ).strip(),
            subject=subject,
            classroom=classroom,
            academic_year_obj=academic_year_obj,
            language=language,
            academic_year=academic_year,

            priority_issue=priority_issue,
            priority_issue_2=priority_issue_2,
            priority_issue_3=priority_issue_3,

            desired_change=desired_change,
            participants=(
                participants
                or ai.get("participants", "")
                or ""
            ).strip(),
            responsible_people=(
                responsible_people
                or ai.get("responsible_people", "")
                or priority_issue
                or priority_issue_2
                or priority_issue_3
                or getattr(user, "get_full_name", lambda: "")()
                or getattr(user, "username", "")
                or "CPD Coordinator"
            ).strip(),
            start_date=request.POST.get("start_date") or None,
            end_date=request.POST.get("end_date") or None,

            place=place,
            resources=resources,
            baseline_strength=baseline_strength,
            improvement_need=improvement_need,
            recommendation=recommendation,

            ai_overview=overview,
            ai_monthly_plan=(
                ai.get("monthly_plan")
                or ""
            ),
        )

        # ----------------------------------------------------
        # ACTIVITIES
        # ----------------------------------------------------
        # The DOW 2016 reference defines:
        #   Module 1 -> 5 short activities
        #   Module 2 -> 5 short activities
        #   Module 3 -> 5 short activities
        #
        # The three priorities remain exactly as entered by
        # the user. Activity structure comes from the 2016 source.
        # ----------------------------------------------------

        _dow_repair_plan_activities(plan)

        messages.success(request, {
            "om": "Karoora DOW milkaa'inaan qophaa'e.",
            "en": "CPD annual plan generated successfully.",
            "am": "የቀጣይ ሙያዊ ልማት ዓመታዊ ዕቅድ በተሳካ ሁኔታ ተዘጋጅቷል።",
        }[language])

        return redirect(
            f"{reverse('dow-detail', kwargs={'pk': plan.id})}?language={language}"
        )

    # --------------------------------------------------------
    # DATABASE DROPDOWNS
    # --------------------------------------------------------
    try:
        model = DOWPlan._meta.get_field("subject").remote_field.model
        subjects = model.objects.all()
    except Exception:
        subjects = []
        classrooms = []
        grades = []

    try:
        model = DOWPlan._meta.get_field("academic_year_obj").remote_field.model
        academic_years = model.objects.all()
    except Exception:
        academic_years = []

    language = request.GET.get("language", "om")
    if language not in {"om", "en", "am"}:
        language = "om"

    return render(
        request,
        "professional/dow_form.html",
        {
            "plan": plan,
            "language": language,
            "dow_ui": _dow_ui_text(language),
            "dow_labels": _dow_labels(language),
            "subjects": subjects,
            "academic_years": academic_years,
        },
    )



def _dow_priority_desired_changes(priority_values, language="om"):
    """
    Return one topic-specific desired-change statement for
    each of the three DOW priorities.

    The user's priority text is never changed in the database.
    The returned text is display-only and follows the selected
    DOW language.
    """
    language = str(language or "om").strip().lower()

    if language not in {"om", "en", "am"}:
        language = "om"

    values = list(priority_values or [])
    while len(values) < 3:
        values.append("")

    values = [str(value or "").strip() for value in values[:3]]

    result = []

    for priority in values:
        if not priority:
            result.append("")
            continue

        change = ""

        try:
            # Use the first generated change belonging specifically
            # to this priority. Do not combine changes from the other
            # priorities.
            _activity, _objective, change = (
                _dow_translate_priority_activity_item(
                    priority,
                    1,
                    language,
                )
            )
        except Exception:
            change = ""

        change = str(change or "").strip()

        # Safe fallback from the existing priority blueprint.
        if not change and language == "om":
            try:
                blueprint = _dow_priority_activity_blueprint(priority)
                if blueprint:
                    change = str(
                        blueprint[0].get("change_om", "") or ""
                    ).strip()
            except Exception:
                change = ""

        result.append(change)

    return result


@role_required("TEACHER", "ADMIN")
def dow_detail(request, pk):
    is_admin = (
        request.user.is_superuser
        or getattr(request.user, "role", None) == "ADMIN"
    )

    plans = DOWPlan.objects.all() if is_admin else DOWPlan.objects.filter(
        teacher=request.user
    )
    plan = get_object_or_404(plans, pk=pk)

    language = (
        request.GET.get("language")
        or getattr(plan, "language", "om")
        or "om"
    )
    if language not in {"om", "en", "am"}:
        language = "om"

    _dow_repair_plan_activities(plan)
    _dow_normalize_plan_activity_hours(plan)
    _dow_dynamic_localize_activities(plan)

    activities = list(
        DOWActivity.objects.filter(plan=plan)
        .order_by("module_no", "serial_no", "id")
    )

    modules = []
    for module_no in (1, 2, 3):
        rows = [
            _dow_2016_planned_activity(a, language)
            for a in activities
            if int(a.module_no or 0) == module_no
        ][:5]

        # ------------------------------------------------------------
        # Use actual stored activity dates, formatted in Ethiopian calendar.
        _module_activities = [
            a for a in activities
            if int(getattr(a, "module_no", 0) or 0) == module_no
        ][:5]
        for _index, _row in enumerate(rows):
            _activity = (
                _module_activities[_index]
                if _index < len(_module_activities)
                else None
            )
            _date_value = (
                getattr(_activity, "start_date", None)
                or getattr(_activity, "end_date", None)
            ) if _activity else None
            _date_text = _dow_eth_date_text(_date_value)
            if isinstance(_row, dict):
                _row["dow_date"] = _date_text
            else:
                setattr(_row, "dow_date", _date_text)

        modules.append({
            "number": module_no,
            "activities": rows,
            "total_hours": sum(float(a.hours or 0) for a in rows),
        })

    total_dow_hours = sum(
        float(a.hours or 0)
        for a in activities
        if int(a.module_no or 0) in (1, 2, 3)
    )

    priority_values = [
        getattr(plan, "priority_issue", "") or "",
        getattr(plan, "priority_issue_2", "") or "",
        getattr(plan, "priority_issue_3", "") or "",
    ]

    dow_priorities = _dow_selected_language_priorities(
        priority_values,
        language=language,
    )

    dow_generated = _dow_dynamic_generated_content(
        priority_values[0],
        priority_values[1],
        priority_values[2],
        language=language,
    )

    teacher_obj = getattr(plan, "teacher", None)
    teacher_name = ""

    if teacher_obj:
        teacher_name = (
            getattr(teacher_obj, "get_full_name", lambda: "")()
            or getattr(teacher_obj, "username", "")
            or str(teacher_obj)
            or ""
        )

    school_name = ""

    try:
        from school.models import School, SchoolSetting

        setting = SchoolSetting.objects.first()

        school_name = (
            getattr(setting, "school_name", "")
            or getattr(setting, "name", "")
            or ""
        )

        if not school_name:
            school = School.objects.first()
            if school:
                school_name = (
                    getattr(school, "school_name", "")
                    or getattr(school, "name", "")
                    or str(school)
                    or ""
                )
    except Exception:
        school_name = ""

    school_name = (
        school_name
        or getattr(plan, "school_name", "")
        or ""
    )

    place = school_name

    # DOW coordinator MUST come from the saved DOWPlan field only.
    # Do not substitute teacher/responsible person when the DB field is empty.
    coordinator = str(
        getattr(plan, "dow_coordinator_name", "") or ""
    ).strip()

    dow_2016 = _dow_2016_language_pack(language)

    dow_text = dict(_dow_language_text(language) or {})
    dow_text["overview"] = dow_generated.get("overview", "")
    dow_text["objective"] = dow_generated.get("objective", "")
    dow_text["goal"] = dow_generated.get("goal", "")

    return render(
        request,
        "professional/dow_detail.html",
        {
            "plan": plan,
            "dow_2016": dow_2016,
            "activities": activities,
            "modules": modules,
            "total_dow_hours": total_dow_hours,
            "dow_priorities": dow_priorities,
            "priority_display": dow_priorities,
                "priority_desired_changes": _dow_priority_desired_changes(
                    priority_values,
                    language=language,
                ),
            "dow_generated": dow_generated,
            "school_name": school_name,
            "teacher_name": teacher_name,
            "coordinator": coordinator,
            "place": place,
            "language": language,
            "dow_ui": _dow_ui_text(language),
            "dow_text": dow_text,
        },
    )


@role_required("TEACHER", "ADMIN")
def dow_activity_add(request, pk):
    plan = get_object_or_404(
        DOWPlan,
        id=pk,
        teacher=request.user,
    )

    if request.method == "POST":
        language = getattr(plan, "language", "om") or "om"

        DOWActivity.objects.create(
            plan=plan,
            serial_no=int(
                request.POST.get("serial_no")
                or plan.activities.count() + 1
            ),
            module_no=int(request.POST.get("module_no") or 1),
            activity_type=request.POST.get("activity_type", ""),
            objective=request.POST.get("objective", ""),
            expected_change=request.POST.get("expected_change", ""),
            indicator=request.POST.get("indicator", ""),
            baseline=request.POST.get("baseline", ""),
            target=request.POST.get("target", ""),
            means_of_verification=request.POST.get(
                "means_of_verification", ""
            ),
            participants=request.POST.get("participants", ""),
            responsible=request.POST.get("responsible", ""),
            start_date=(
                parse_date(request.POST.get("start_date"))
                if request.POST.get("start_date") else None
            ),
            end_date=(
                parse_date(request.POST.get("end_date"))
                if request.POST.get("end_date") else None
            ),
            hours=request.POST.get("hours") or 0,
            evidence=request.POST.get("evidence", ""),
            implementation_status=request.POST.get(
                "implementation_status", "PLANNED"
            ),
            actual_result=request.POST.get("actual_result", ""),
            reflection=request.POST.get("reflection", ""),
        )

        return redirect(
            f"{reverse('dow-detail', kwargs={'pk': plan.id})}?language={language}"
        )

    return redirect(
        f"{reverse('dow-detail', kwargs={'pk': plan.id})}"
    )




def _dow_eth_date_text(gdate):
    """Use the existing project Ethiopian-calendar conversion."""
    if not gdate:
        return ""

    # The G9 calendar helpers are nested in another view, so their
    # conversion logic is reproduced here exactly to avoid scope errors.
    from datetime import datetime, timedelta

    def _eth_year_start(year):
        year = int(year)
        gy = year + 7
        start_day = 12 if year % 4 == 0 else 11
        return datetime(gy, 9, start_day).date()

    eth_year = gdate.year - 7
    start = _eth_year_start(eth_year)
    if gdate < start:
        eth_year -= 1
        start = _eth_year_start(eth_year)

    delta = (gdate - start).days
    if delta < 0:
        return ""

    month = (delta // 30) + 1
    day = (delta % 30) + 1
    if month > 13:
        return ""

    return f"{day:02d}/{month:02d}/{eth_year}"



def _dow_eth_clock_text(value):
    """Convert standard time to Ethiopian clock time for display only."""
    if not value:
        return ""
    try:
        total_minutes = value.hour * 60 + value.minute
        eth_minutes = (total_minutes - 360) % 720
        hour = eth_minutes // 60
        minute = eth_minutes % 60
        if hour == 0:
            hour = 12
        return f"{hour}:{minute:02d}"
    except Exception:
        return str(value).strip()


def _dow_assign_weekly_wednesday_dates(plan):
    """
    Fill only missing DOW activity dates, one Wednesday per week,
    starting with the first Wednesday on or after plan.start_date.
    Existing activity dates and implementation data are preserved.
    """
    from datetime import timedelta

    plan_start = getattr(plan, "start_date", None)
    plan_end = getattr(plan, "end_date", None)
    if not plan_start:
        return

    activities = list(
        DOWActivity.objects.filter(plan=plan).order_by(
            "module_no", "serial_no", "id"
        )
    )
    first_wednesday = plan_start + timedelta(
        days=(2 - plan_start.weekday()) % 7
    )

    for index, activity in enumerate(activities):
        scheduled = first_wednesday + timedelta(days=7 * index)

        # Do not create planned dates outside the plan period.
        if plan_end and scheduled > plan_end:
            continue

        changed = []
        start_date = getattr(activity, "start_date", None)
        end_date = getattr(activity, "end_date", None)

        if start_date and not end_date:
            activity.end_date = start_date
            changed.append("end_date")
        elif end_date and not start_date:
            activity.start_date = end_date
            changed.append("start_date")
        elif not start_date and not end_date:
            activity.start_date = scheduled
            activity.end_date = scheduled
            changed.extend(["start_date", "end_date"])

        if changed:
            activity.save(update_fields=changed)


def _dow_month_bounds(month_value):
    """
    Accept:
      YYYY-MM
      YYYY/MM
      YYYY-MM-DD
      month names where possible
    """
    from calendar import monthrange
    from datetime import datetime, date

    value = (month_value or "").strip()

    if not value:
        return None, None

    for fmt in ("%Y-%m", "%Y/%m", "%Y-%m-%d"):
        try:
            if fmt == "%Y-%m":
                d = datetime.strptime(value, fmt).date()
                first = d.replace(day=1)
            else:
                d = datetime.strptime(value, fmt).date()
                first = d.replace(day=1)

            last = d.replace(
                day=monthrange(d.year, d.month)[1]
            )
            return first, last
        except ValueError:
            pass

    return None, None


def _dow_month_wednesday_dates(month_value, limit=4):
    """Return the first four Wednesdays in the selected month."""
    from datetime import timedelta

    first, last = _dow_month_bounds(month_value)
    if not first or not last:
        return []
    current = first + timedelta(days=(2 - first.weekday()) % 7)
    dates = []
    while current <= last and len(dates) < limit:
        dates.append(current)
        current += timedelta(days=7)
    return dates


def _dow_month_activities(plan, month_value):
    """
    Return only activities whose stored dates overlap the selected month.
    Missing dates are filled from the DOW plan's weekly Wednesday schedule.
    """
    first, last = _dow_month_bounds(month_value)
    if not first:
        return []

    _dow_assign_weekly_wednesday_dates(plan)
    activities = list(
        plan.activities.all().order_by("module_no", "serial_no", "id")
    )
    selected = []

    for activity in activities:
        start_date = getattr(activity, "start_date", None)
        end_date = getattr(activity, "end_date", None)

        if start_date and end_date:
            if start_date <= last and end_date >= first:
                selected.append(activity)
            continue

        date_value = start_date or end_date
        if date_value and first <= date_value <= last:
            selected.append(activity)
            continue

        # For legacy plans without a date range, only use a timeframe
        # explicitly matching the selected month.
        timeframe = (getattr(activity, "timeframe", "") or "").lower()
        month_texts = {
            first.strftime("%Y-%m").lower(),
            first.strftime("%Y/%m").lower(),
            first.strftime("%B").lower(),
        }
        if any(value in timeframe for value in month_texts):
            selected.append(activity)

    # Preserve legacy display only if the plan has no dates at all.
    has_plan_dates = bool(
        getattr(plan, "start_date", None) or getattr(plan, "end_date", None)
    )
    has_activity_dates = any(
        getattr(a, "start_date", None) or getattr(a, "end_date", None)
        for a in activities
    )
    if not selected and not has_plan_dates and not has_activity_dates:
        selected = activities

    return selected


@role_required("TEACHER", "ADMIN")
def dow_monthly_report(request, pk):
    """
    CLEAN MONTHLY DOW REPORT.

    The annual DOW plan is divided by the selected month.
    Only DOW activities belonging to that month are displayed.

    No Monthly Work report.
    No manual implementation-entry form.
    No Annual/Daily/Weekly lesson-plan changes.
    """

    from datetime import datetime
    from django.shortcuts import get_object_or_404, redirect, render
    from django.urls import reverse

    plan = get_object_or_404(
        DOWPlan,
        pk=pk,
        teacher=request.user,
    )

    language = (
        request.POST.get("language")
        or request.GET.get("language")
        or getattr(plan, "language", "om")
        or "om"
    ).strip().lower()

    if language not in {"om", "en", "am"}:
        language = "om"

    month_value = (
        request.POST.get("month")
        or request.GET.get("month")
        or request.session.get(f"dow_month_{plan.pk}")
        or ""
    ).strip()

    if not month_value:
        month_value = datetime.now().strftime("%Y-%m")

    try:
        datetime.strptime(month_value, "%Y-%m")
    except Exception:
        month_value = datetime.now().strftime("%Y-%m")

    request.session[f"dow_month_{plan.pk}"] = month_value

    first, last = _dow_month_bounds(month_value)

    # ------------------------------------------------------------
    # Labels.
    # ------------------------------------------------------------
    labels_by_language = {
        "om": {
            "title": "Gabaasa DOW Kan ji'a",
            "teacher": "Barsiisaa",
            "coordinator": "Maqaa IG Koree DOW",
            "month": "Ji'a",
            "generate": "Gabaasa DOW Uumi",
            "print": "Maxxansi",
            "pdf": "PDF Buusi",
            "back": "Duubatti",
            "no_activity": "Ji'a kanaaf hojii DOW hin argamne.",
            "number": "Lakk.",
            "priority": "Mata duree DOW dursi kennameef",
            "activity": "Wayitii xixiqqaa hojjetame",
            "participants": "Hirmaattota",
            "date": "Guyyaa hojjetame",
            "time": "Sa’aatii jalqabaa-xumuraa",
            "hours": "Sa'aatii fudhate",
            "description": "Ibsa",
            "signature_teacher": "Maqaa Barsiisaa",
            "signature_committee": "Maqaa IG Koree DOW",
            "signature": "Mallattoo",
            "day": "Guyyaa",
        },

        "en": {
            "title": "DOW Report for",
            "teacher": "Teacher",
            "coordinator": "DOW Committee",
            "month": "Month",
            "generate": "Generate DOW Report",
            "print": "Print",
            "pdf": "Download PDF",
            "back": "Back",
            "no_activity": "No DOW activity was found for this month.",
            "number": "No.",
            "priority": "Priority DOW topic",
            "activity": "Activities carried out",
            "participants": "Participants",
            "date": "Date",
            "time": "Start–end time",
            "hours": "Hours",
            "description": "Description",
            "signature_teacher": "Teacher Name",
            "signature_committee": "DOW Committee",
            "signature": "Signature",
            "day": "Date",
        },

        "am": {
            "title": "የDOW ወር ሪፖርት",
            "teacher": "መምህር",
            "coordinator": "የDOW ኮሚቴ",
            "month": "ወር",
            "generate": "የDOW ሪፖርት ፍጠር",
            "print": "አትም",
            "pdf": "PDF አውርድ",
            "back": "ተመለስ",
            "no_activity": "ለዚህ ወር የDOW ተግባር አልተገኘም።",
            "number": "ቁ.",
            "priority": "ቅድሚያ የተሰጠው የDOW ርዕስ",
            "activity": "የተከናወነ ተግባር",
            "participants": "ተሳታፊዎች",
            "date": "ቀን",
            "time": "የመጀመሪያና የመጨረሻ ሰዓት",
            "hours": "ሰዓት",
            "description": "ማብራሪያ",
            "signature_teacher": "የመምህር ስም",
            "signature_committee": "የDOW ኮሚቴ ስም",
            "signature": "ፊርማ",
            "day": "ቀን",
        },
    }

    labels = labels_by_language[language]

    # ------------------------------------------------------------
    # Month name.
    # ------------------------------------------------------------
    if first:
        om_months = {
            1: "Amajjii",
            2: "Guraandhala",
            3: "Bitootessaa",
            4: "Ebla",
            5: "Caamsaa",
            6: "Waxabajjii",
            7: "Adooleessa",
            8: "Hagayya",
            9: "Fulbaana",
            10: "Onkololeessa",
            11: "Sadaasa",
            12: "Muddee",
        }

        en_months = {
            1: "January",
            2: "February",
            3: "March",
            4: "April",
            5: "May",
            6: "June",
            7: "July",
            8: "August",
            9: "September",
            10: "October",
            11: "November",
            12: "December",
        }

        if language == "om":
            month_name = om_months.get(
                first.month,
                first.strftime("%B"),
            )
        elif language == "en":
            month_name = en_months.get(
                first.month,
                first.strftime("%B"),
            )
        else:
            month_name = first.strftime("%m/%Y")
    else:
        month_name = month_value

    # ------------------------------------------------------------
    # BUILD DOW ACTIVITIES FOR THE MONTHLY DOW REPORT.
    # ------------------------------------------------------------
    # IMPORTANT:
    # - This is ONLY the DOW report.
    # - Do NOT use Monthly Work.
    # - Do NOT use DOWMonthlyImplementation.activity_entries.
    # - Do NOT modify user-entered DOW priorities.
    # - Do NOT touch Annual/Daily/Weekly lesson-plan logic.
    #
    # If a plan has no DOWActivity rows yet, repair the plan from
    # its three DOW priorities first.
    # ------------------------------------------------------------

    existing_activity_count = (
        DOWActivity.objects
        .filter(plan=plan)
        .count()
    )

    if existing_activity_count == 0:
        try:
            _dow_repair_plan_activities(plan)
        except Exception as exc:
            print(
                "[DOW MONTHLY REPORT] ACTIVITY REPAIR ERROR:",
                exc,
                flush=True,
            )

    # All official DOW activities are shown on the four Wednesdays.
    activities = list(
        plan.activities.filter(module_no__in=(1, 2, 3))
        .order_by("module_no", "serial_no", "id")
    )

    print(
        "[DOW MONTHLY REPORT]",
        "PLAN=", plan.pk,
        "MONTH=", month_value,
        "LANG=", language,
        "DB_ACTIVITIES=", existing_activity_count,
        "REPORT_ACTIVITIES=", len(activities),
        flush=True,
    )

    # ------------------------------------------------------------
    # DISPLAY-ONLY PRIORITY TITLES.
    # Original database values are NOT changed.
    # ------------------------------------------------------------
    raw_priority_values = [
        getattr(plan, "priority_issue", "") or "",
        getattr(plan, "priority_issue_2", "") or "",
        getattr(plan, "priority_issue_3", "") or "",
    ]

    try:
        localized_priorities = list(
            _dow_selected_language_priorities(
                raw_priority_values,
                language=language,
            )
        )
    except Exception:
        if language == "en":
            localized_priorities = ["Selected DOW priority"] * 3
        elif language == "am":
            localized_priorities = ["የተመረጠው የDOW ቅድሚያ ጉዳይ"] * 3
        else:
            localized_priorities = raw_priority_values

    while len(localized_priorities) < 3:
        localized_priorities.append("")

    # ------------------------------------------------------------
    # Small helper for localized activity values.
    # ------------------------------------------------------------
    def _pick_value(obj, *names):
        if obj is None:
            return ""

        if isinstance(obj, dict):
            for name in names:
                value = obj.get(name)
                if value:
                    return str(value).strip()

        for name in names:
            value = getattr(obj, name, None)
            if value:
                return str(value).strip()

        return ""

    # ------------------------------------------------------------
    # Build rows for the screen template.
    # ------------------------------------------------------------
    activity_rows = []

    for activity in activities:

        module_no = int(
            getattr(activity, "module_no", 0) or 0
        )

        try:
            localized = _dow_2016_localized_activity(
                activity,
                language=language,
            )
        except Exception:
            localized = activity

        activity_text = _pick_value(
            localized,
            "activity_type",
            "activity",
            "title",
            "topic",
        )

        if not activity_text:
            activity_text = str(
                getattr(activity, "activity_type", "")
                or getattr(activity, "objective", "")
                or ""
            ).strip()

        objective = _pick_value(
            localized,
            "objective",
        ) or str(
            getattr(activity, "objective", "")
            or ""
        ).strip()

        expected_change = _pick_value(
            localized,
            "expected_change",
        ) or str(
            getattr(activity, "expected_change", "")
            or ""
        ).strip()

        indicator = _pick_value(
            localized,
            "indicator",
        ) or str(
            getattr(activity, "indicator", "")
            or ""
        ).strip()

        verification = _pick_value(
            localized,
            "means_of_verification",
        ) or str(
            getattr(activity, "means_of_verification", "")
            or ""
        ).strip()

        description_parts = [
            x
            for x in (
                objective,
                expected_change,
                indicator,
                verification,
            )
            if x
        ]

        description = " ".join(description_parts)

        raw_participants = str(
            getattr(activity, "participants", "") or ""
        ).strip()

        if not raw_participants:
            raw_participants = str(
                getattr(plan, "participants", "") or ""
            ).strip()

        participant_items = [
            item.strip()
            for item in re.split(r"[;,]", raw_participants)
            if item.strip()
        ]

        translated_participant_items = []

        for participant_item in participant_items:
            translated_item = participant_item

            if language in {"en", "am"}:
                try:
                    candidate = _dow_translate_text_dynamic(
                        participant_item,
                        language=language,
                    )
                    if candidate and candidate.strip():
                        translated_item = candidate.strip()
                except Exception:
                    pass

            translated_participant_items.append(translated_item)

        participants = "; ".join(translated_participant_items) or "-"

        date_value = (
            getattr(activity, "start_date", None)
            or getattr(activity, "end_date", None)
        )

        if date_value:
            date_text = _dow_eth_date_text(date_value)
        else:
            date_text = ""

        hours_value = getattr(activity, "hours", None)
        if hours_value in (None, ""):
            hours_text = "-"
        else:
            try:
                from decimal import Decimal
                number = Decimal(str(hours_value))
                hours_text = (
                    str(int(number))
                    if number == number.to_integral()
                    else format(number.normalize(), "f")
                )
            except Exception:
                hours_text = str(hours_value).strip() or "-"


        priority_text = (
            localized_priorities[module_no - 1]
            if 1 <= module_no <= 3
            else ""
        )

        start_value = getattr(activity, "start_time", None)
        end_value = getattr(activity, "end_time", None)

        def display_clock(value):
            if not value:
                return ""
            try:
                return _dow_eth_clock_text(value)
            except Exception:
                return str(value).strip()

        start_text = display_clock(start_value)
        end_text = display_clock(end_value)
        if start_text and end_text:
            time_text = f"{start_text} - {end_text}"
        else:
            time_text = start_text or end_text or "-"

        activity_rows.append({
            "module_no": module_no,
            "priority": priority_text,
            "activity": activity_text,
            "participants": participants,
            "date": date_text,
            "time": time_text,
            "hours": hours_text,
            "description": description,
        })

    # ------------------------------------------------------------
    # Show every DOW activity on each of the first four Wednesdays.
    _report_wednesdays = _dow_month_wednesday_dates(month_value)
    if _report_wednesdays:
        activity_rows = [
            dict(row, date=_dow_eth_date_text(wednesday))
            for row in activity_rows
            for wednesday in _report_wednesdays
        ]

    # Lightweight monthly record only for PDF URL.
    # No manual monthly implementation data is used.
    # ------------------------------------------------------------
    report = (
        DOWMonthlyImplementation.objects
        .filter(
            plan=plan,
            teacher=request.user,
            month=month_value,
        )
        .order_by("-created_at")
        .first()
    )

    if not report:
        report = DOWMonthlyImplementation.objects.create(
            teacher=request.user,
            plan=plan,
            month=month_value,
            start_date=first,
            end_date=last,
            planned_count=len(activities),
            completed_count=0,
            planned_hours=0,
            completed_hours=0,
            achievement_percent=0,
            evidence="",
            challenges="",
            corrective_action="",
            supervisor_comment="",
            activity_entries={},
        )

    return render(
        request,
        "professional/dow_monthly_implementation.html",
        {
            "plan": plan,
            "report": report,
            "month": month_value,
            "month_name": month_name,
            "activities": activities,
            "activity_rows": activity_rows,
            "language": language,
            "labels": labels,
            "activity_count": len(activity_rows),
            "has_activities": bool(activity_rows),
            "teacher_name": (
                getattr(plan, "teacher_name", "").strip()
                or getattr(
                    request.user,
                    "get_full_name",
                    lambda: "",
                )()
                or getattr(request.user, "username", "")
                or str(request.user)
            ),
            "dow_coordinator": str(
                getattr(plan, "dow_coordinator_name", "") or ""
            ).strip(),
        },
    )


@role_required("TEACHER", "ADMIN")
@login_required
def dow_implementation(request, pk):
    """
    Monthly DOW implementation.

    DOWPlan remains the annual plan.
    DOWMonthlyImplementation remains the monthly implementation record.
    DOWActivity stores the activity date and clock time.

    Annual/Daily/Weekly lesson-plan functions are intentionally untouched.
    """
    from datetime import datetime, time, timedelta

    plan = get_object_or_404(
        DOWPlan,
        id=pk,
        teacher=request.user,
    )

    language = request.GET.get("language") or getattr(plan, "language", "om")
    if language not in {"om", "en", "am"}:
        language = "om"

    month = request.GET.get("month", "").strip()

    report = None
    activities = []
    planned_count = 0
    planned_hours = 0

    if month:
        activities = list(_dow_month_activities(plan, month))

        # Use only actual clock times entered by the teacher.
        # Missing start/end times remain blank; never invent or save them.

        planned_count = len(activities)
        planned_hours = sum(
            float(a.hours or 0)
            for a in activities
        )

        report, created = DOWMonthlyImplementation.objects.get_or_create(
            teacher=request.user,
            plan=plan,
            month=month,
            defaults={
                "planned_count": planned_count,
                "planned_hours": planned_hours,
            },
        )

        if (
            report.planned_count != planned_count
            or float(report.planned_hours or 0) != float(planned_hours)
        ):
            report.planned_count = planned_count
            report.planned_hours = planned_hours
            if report.planned_count:
                report.achievement_percent = round(
                    (
                        float(report.completed_count or 0)
                        / float(report.planned_count)
                    ) * 100,
                    2,
                )
            else:
                report.achievement_percent = 0
            report.save()

    teacher_name = (
        getattr(request.user, "get_full_name", lambda: "")()
        or getattr(request.user, "username", "")
    )

    school_name = ""
    classroom = getattr(plan, "classroom", None)
    if classroom is not None:
        school = getattr(classroom, "school", None)
        if school is not None:
            school_name = (
                getattr(school, "school_name", "")
                or getattr(school, "name", "")
                or ""
            )

    coordinator = getattr(
        plan,
        "dow_coordinator_name",
        "",
    ) or ""

    labels = {
        "om": {
            "title": "Raawwii Karoora DOW",
            "school": "Maqaa Mana Barumsaa",
            "teacher": "Maqaa Barsiisaa",
            "coordinator": "Qindeessaa DOW",
            "month": "Ji'a",
            "show": "Agarsiisi",
            "start": "Guyyaa/Sa'aatii jalqabaa",
            "end": "Guyyaa/Sa'aatii xumuraa",
        },
        "en": {
            "title": "DOW Plan Implementation",
            "school": "School Name",
            "teacher": "Teacher Name",
            "coordinator": "DOW Coordinator",
            "month": "Month",
            "show": "Show",
            "start": "Start date/time",
            "end": "End date/time",
        },
        "am": {
            "title": "የDOW ዕቅድ አፈጻጸም",
            "school": "የትምህርት ቤት ስም",
            "teacher": "የመምህር ስም",
            "coordinator": "የDOW አስተባባሪ",
            "month": "ወር",
            "show": "አሳይ",
            "start": "የመጀመሪያ ቀን/ሰዓት",
            "end": "የመጨረሻ ቀን/ሰዓት",
        },
    }

    return render(
        request,
        "professional/dow_monthly_implementation.html",
        {
            "plan": plan,
            "report": report,
            "activities": activities,
            "month": month,
            "planned_count": planned_count,
            "planned_hours": planned_hours,
            "language": language,
            "teacher_name": teacher_name,
            "school_name": school_name,
            "dow_coordinator": coordinator,
            "labels": labels.get(language, labels["om"]),
        },
    )

def _register_dow_unicode():
    """
    DOW-only Unicode PDF font registration.

    Uses an available Unicode font from the runtime.
    This function does not modify Annual/Daily/Weekly PDFs.
    """
    import os
    from pathlib import Path
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = [
        str(
            Path(__file__).resolve().parent
            / "fonts"
            / "NotoSansEthiopic-Regular.ttf"
        ),
        "/system/fonts/NotoSansEthiopic-VF.ttf",
        "/system/fonts/NotoSansEthiopic-Regular.ttf",
        "/system/fonts/NotoSansEthiopic-Regular.otf",
        "/usr/share/fonts/truetype/noto/NotoSansEthiopic-Regular.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansEthiopic-Regular.ttf",
    ]

    font_path = next((p for p in candidates if os.path.exists(p)), None)

    if not font_path:
        return False

    try:
        if "DOWUnicode" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(
                TTFont("DOWUnicode", font_path)
            )

        if "DOWUnicode" not in pdfmetrics.getRegisteredFontNames():
            return False

        try:
            pdfmetrics.registerFontFamily(
                "DOWUnicode",
                normal="DOWUnicode",
                bold="DOWUnicode",
                italic="DOWUnicode",
                boldItalic="DOWUnicode",
            )
        except Exception:
            pass

        return True

    except Exception:
        return False


@role_required("TEACHER", "ADMIN")
def dow_pdf(request, pk):
    """
    FINAL DOW ANNUAL PLAN PDF.

    IMPORTANT:
    - DOW only.
    - Annual/Daily/Weekly PDFs are untouched.
    - Implementation is NOT included in this annual plan.
    - Language is controlled by ?language=om|en|am.
    """

    from io import BytesIO
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import (
        SimpleDocTemplate,
        Paragraph,
        Spacer,
        Table,
        TableStyle,
        PageBreak,
        KeepTogether,
    )
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    plan = get_object_or_404(DOWPlan, id=pk, teacher=request.user)

    # ========================================================
    # DOW PDF - SELECTED LANGUAGE
    # ========================================================
    language = (
        request.GET.get("language")
        or getattr(plan, "language", "om")
        or "om"
    )

    if language not in {"om", "en", "am"}:
        language = "om"

    # Keep DOW PDF synchronized with the DOW detail page.
    # Annual/Daily/Weekly lesson-plan logic is untouched.
    _dow_repair_plan_activities(plan)
    _dow_normalize_plan_activity_hours(plan)
    _dow_dynamic_localize_activities(plan)

    # ========================================================
    # DOW PDF - CURRENT PLAN PRIORITIES
    # Never use sample priorities from the language pack.
    # ========================================================
    def _dow_pdf_time(value):
        if not value:
            return ""
        try:
            return _dow_eth_clock_text(value)
        except Exception:
            return str(value or "").strip()

    def _dow_pdf_hours(value):
        try:
            number = float(value or 0)
        except Exception:
            return "0"

        if number.is_integer():
            return str(int(number))

        return f"{number:.2f}".rstrip("0").rstrip(".")

    priority_values = [
        getattr(plan, "priority_issue", ""),
        getattr(plan, "priority_issue_2", ""),
        getattr(plan, "priority_issue_3", ""),
    ]

    priority_display = _dow_selected_language_priorities(
        priority_values,
        language=language,
    )

    # Keep the PDF variable name synchronized with all PDF sections below.
    # This is display-only; database priority values remain unchanged.
    pdf_priorities = priority_display

    if language not in {"om", "en", "am"}:
        language = "om"

    # --------------------------------------------------------
    # --------------------------------------------------------
    # DOW PDF Unicode fonts
    # --------------------------------------------------------
    # DOW PDF ONLY.
    # Amharic uses an Ethiopic-capable Unicode font.
    # Afaan Oromo / English use Latin Unicode font.
    # Annual/Daily/Weekly PDFs are untouched.

    # --------------------------------------------------------
    # DOW PDF Unicode fonts
    # --------------------------------------------------------
    # DOW PDF ONLY.
    # Ethiopic/Amharic -> Noto Sans Ethiopic
    # Latin/numbers    -> Android Roboto
    # Mixed text is rendered by the DOW-only P() helper below.
    # Annual/Daily/Weekly PDFs are untouched.
    # --------------------------------------------------------

    dow_font = "Helvetica"
    dow_latin_font = "Helvetica"
    dow_ethiopic_font = "Helvetica"

    try:
        _register_dow_unicode()
    except Exception as exc:
        print("DOW Ethiopic registration error:", exc)

    try:
        registered = set(pdfmetrics.getRegisteredFontNames())

        # Android Roboto for Latin characters and numbers.
        if "DOWLatinUnicode" not in registered:
            import os as _dow_os

            latin_candidates = [
                "/system/fonts/Roboto-Regular.ttf",
                "/system/fonts/RobotoStatic-Regular.ttf",
            ]

            latin_path = next(
                (
                    path
                    for path in latin_candidates
                    if _dow_os.path.exists(path)
                ),
                None,
            )

            if latin_path:
                pdfmetrics.registerFont(
                    TTFont(
                        "DOWLatinUnicode",
                        latin_path,
                    )
                )
                registered = set(
                    pdfmetrics.getRegisteredFontNames()
                )

        if "DOWUnicode" in registered:
            dow_ethiopic_font = "DOWUnicode"

        if "DOWLatinUnicode" in registered:
            dow_latin_font = "DOWLatinUnicode"

        if language == "am":
            dow_font = dow_ethiopic_font
        else:
            dow_font = dow_latin_font

        for _font_name in (
            dow_font,
            dow_latin_font,
            dow_ethiopic_font,
        ):
            if _font_name in registered:
                try:
                    pdfmetrics.registerFontFamily(
                        _font_name,
                        normal=_font_name,
                        bold=_font_name,
                        italic=_font_name,
                        boldItalic=_font_name,
                    )
                except Exception:
                    pass

        print(
            "DOW dual fonts:",
            "language=", language,
            "main=", dow_font,
            "latin=", dow_latin_font,
            "ethiopic=", dow_ethiopic_font,
        )

    except Exception as exc:
        print("DOW PDF font selection error:", exc)

# Language dictionary
    # --------------------------------------------------------
    L = {
        "om": {
            "title": "Karoora Dagaagina Ogummaa Walitti Fufaa (DOW)",
            "year": "Bara Barnootaa",
            "school": "Maqaa Mana Barumsaa",
            "teacher": "Maqaa Barsiisaa",
            "subject": "Barnoota",
            "class": "Kutaa/Daree",
            "place": "Iddoo",
            "period": "Yeroo Karooraa",
            "intro": "1. Seensa",
            "objective": "2. Kaayyoo",
            "goal": "3. Galma",
            "needs": "4. Fedhiiwwan Sadan DOW Kiyya",
            "personal": "5. Karoora Dhuunfaa DOW",
            "annual": "6. Karoora Dhuunfaa DOW kan Waggaa",
            "priority": "Hojii Dursa DOW",
            "participants": "Eenyutu DOW irratti hirmaata?",
            "responsible": "Eenyutu itti gaafatama?",
            "dates": "Yoom jalqabee yoom xumurama?",
            "change": "Jijjiirama amala arguu feetaa?",
            "module": "Karoora Moojulii Dhuunfaa DOW fi Ramaddii Yeroo",
            "module_topic": "Mata duree moojulii dhuunfaa",
            "desired": "Jijjiiramni arguu barbaaddu maali?",
            "time": "Yeroo (sa'aatii)",
            "start_end": "Yeroo itti eegalamuu fi xumuramu",
            "resources": "Leecalloo barbaachisu",
            "short": "Gosa Wayitii Xixiqqaa fi Kaayyoo Wayitii Xixiqqaa",
            "type": "Gosa wayitii xixiqqaa",
            "short_objective": "Kaayyoo wayitii xixiqqaa",
            "hours": "Yeroo fudhatu",
            "total": "Ida'ama sa'aatii",
            "teacher_sign": "Mallattoo Barsiisaa",
            "coordinator": "Qindeessaa DOW",
            "coordinator_sign": "Mallattoo Qindeessaa DOW",
            "date": "Guyyaa",
            "module_no": "Moojulii",
        "serial": "Lakk.",
        "start_time": "Yeroo Jalqabaa",
        "end_time": "Yeroo Xumuraa",
        "activity_date": "Guyyaa Hojii",
        },
        "en": {
            "title": "Continuous Professional Development (CPD) Annual Plan",
            "year": "Academic Year",
            "school": "School Name",
            "teacher": "Teacher Name",
            "subject": "Subject",
            "class": "Class/Section",
            "place": "Place",
            "period": "Plan Period",
            "intro": "1. Introduction",
            "objective": "2. Objectives",
            "goal": "3. Goal",
            "needs": "4. My Three CPD Needs",
            "personal": "5. Personal CPD Plan",
            "annual": "6. Annual Personal CPD Plan",
            "priority": "CPD Priority Activity",
            "participants": "Who participates in CPD?",
            "responsible": "Who is responsible?",
            "dates": "Start and completion time",
            "change": "Desired behavioral change",
            "module": "7. Personal CPD Module Plan and Time Allocation",
            "module_topic": "Personal module topic",
            "desired": "Desired change",
            "time": "Time in hours",
            "start_end": "Start and completion",
            "resources": "Required resources",
            "short": "8. Short Sessions and Objectives",
            "type": "Short-session activity",
            "short_objective": "Short-session objective",
            "hours": "Time required",
            "total": "Total hours",
            "teacher_sign": "Teacher Signature",
            "coordinator": "CPD Coordinator",
            "coordinator_sign": "CPD Coordinator Signature",
            "date": "Date",
            "module_no": "Module",
        "serial": "No.",
        "start_time": "Start Time",
        "end_time": "End Time",
        "activity_date": "Activity Date",
        },
        "am": {
            "title": "የቀጣይ ሙያዊ ልማት ዓመታዊ ዕቅድ",
            "year": "የትምህርት ዘመን",
            "school": "የትምህርት ቤት ስም",
            "teacher": "የመምህሩ ስም",
            "subject": "ትምህርት",
            "class": "ክፍል/ሴክሽን",
            "place": "ቦታ",
            "period": "የዕቅድ ጊዜ",
            "intro": "1. መግቢያ",
            "objective": "2. ዓላማ",
            "goal": "3. ግብ",
            "needs": "4. ሦስቱ የቀጣይ ሙያዊ ልማት ፍላጎቶቼ",
            "personal": "5. የግል ቀጣይ ሙያዊ ልማት ዕቅድ",
            "annual": "6. ዓመታዊ የግል ቀጣይ ሙያዊ ልማት ዕቅድ",
            "priority": "የቀጣይ ሙያዊ ልማት ቅድሚያ ሥራ",
            "participants": "በቀጣይ ሙያዊ ልማት የሚሳተፉ",
            "responsible": "ኃላፊ",
            "dates": "የመጀመሪያና የመጨረሻ ጊዜ",
            "change": "የሚፈለገው የባህሪ ለውጥ",
            "module": "7. የግል ቀጣይ ሙያዊ ልማት ሞጁል ዕቅድና የጊዜ ክፍፍል",
            "module_topic": "የግል ሞጁል ርዕስ",
            "desired": "የሚፈለገው ለውጥ",
            "time": "ጊዜ በሰዓት",
            "start_end": "መጀመሪያና መጨረሻ",
            "resources": "አስፈላጊ ግብዓቶች",
            "short": "8. አጭር የጊዜ ክፍሎችና ዓላማዎች",
            "type": "የአጭር ጊዜ እንቅስቃሴ",
            "short_objective": "የአጭር ጊዜ ዓላማ",
            "hours": "የሚወስደው ጊዜ",
            "total": "ጠቅላላ ሰዓት",
            "teacher_sign": "የመምህር ፊርማ",
            "coordinator": "የቀጣይ ሙያዊ ልማት አስተባባሪ",
            "coordinator_sign": "የቀጣይ ሙያዊ ልማት አስተባባሪ ፊርማ",
            "date": "ቀን",
            "module_no": "ሞጁል",
        "serial": "ተ.ቁ.",
        "start_time": "የመጀመሪያ ሰዓት",
        "end_time": "የመጨረሻ ሰዓት",
        "activity_date": "የሥራ ቀን",
        },
    }[language]

    def esc(value):
        value = "" if value is None else str(value)
        return (
            value.replace("&", "&amp;")
                 .replace("<", "&lt;")
                 .replace(">", "&gt;")
        )

    def _dow_mixed_font_markup(value):
        """
        DOW PDF ONLY.

        Ethiopic characters use DOWUnicode.
        Latin characters and numbers use Android Roboto.
        """

        import html as _dow_html

        text = str(value or "")
        if not text:
            return ""

        parts = []
        current_font = None
        current_text = []

        def flush():
            nonlocal current_font, current_text

            if not current_text:
                return

            raw = "".join(current_text)

            escaped = _dow_html.escape(
                raw,
                quote=False,
            )

            if current_font:
                parts.append(
                    f'<font name="{current_font}">'
                    f'{escaped}'
                    f'</font>'
                )
            else:
                parts.append(escaped)

            current_text = []

        def font_for_character(ch):
            code = ord(ch)

            # Ethiopic Unicode blocks.
            if (
                0x1200 <= code <= 0x137F
                or 0x1380 <= code <= 0x139F
                or 0x2D80 <= code <= 0x2DDF
                or 0xAB00 <= code <= 0xAB2F
            ):
                return dow_ethiopic_font

            return dow_latin_font

        for ch in text:
            selected_font = font_for_character(ch)

            if (
                current_font is not None
                and selected_font != current_font
            ):
                flush()

            if current_font is None:
                current_font = selected_font

            current_text.append(ch)

        flush()

        return "".join(parts)

    def P(value, style):
        return Paragraph(
            _dow_mixed_font_markup(value),
            style,
        )

    title_style = ParagraphStyle(
        "DOWFinalTitle",
        fontName=dow_font,
        fontSize=16,
        leading=20,
        alignment=TA_CENTER,
        spaceAfter=8,
    )

    heading_style = ParagraphStyle(
        "DOWFinalHeading",
        fontName=dow_font,
        fontSize=11,
        leading=14,
        alignment=TA_LEFT,
        spaceBefore=6,
        spaceAfter=5,
    )

    body_style = ParagraphStyle(
        "DOWFinalBody",
        fontName=dow_font,
        fontSize=9,
        leading=12,
        alignment=TA_LEFT,
    )

    small_style = ParagraphStyle(
        "DOWFinalSmall",
        fontName=dow_font,
        fontSize=7.5,
        leading=9.5,
        alignment=TA_LEFT,
    )

    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=15 * mm,
        bottomMargin=20 * mm,
        title=L["title"],
        author=str(request.user),
    )

    # --------------------------------------------------------
    # DOW identity/header data MUST come from database.
    # DOW does not depend on classroom/grade/section.
    # --------------------------------------------------------
    teacher_obj = getattr(plan, "teacher", None)

    teacher_name = ""
    if teacher_obj:
        teacher_name = (
            getattr(teacher_obj, "get_full_name", lambda: "")() or
            getattr(teacher_obj, "username", "") or
            str(teacher_obj) or
            ""
        )

    # DOW SCHOOL:
    # Always prefer the school linked through SchoolSetting.
    # Classroom is intentionally NOT used for DOW.
    school_name = ""

    try:
        from school.models import School, SchoolSetting

        setting = (
            SchoolSetting.objects
            .select_related("school")
            .filter(school__isnull=False)
            .order_by("-id")
            .first()
        )

        if setting is not None:
            linked_school = getattr(setting, "school", None)

            if linked_school is not None:
                school_name = (
                    getattr(linked_school, "school_name", "") or
                    getattr(linked_school, "name", "") or
                    ""
                )

        # Fallback only when SchoolSetting has no linked school.
        if not school_name:
            school = School.objects.order_by("id").first()

            if school is not None:
                school_name = (
                    getattr(school, "school_name", "") or
                    getattr(school, "name", "") or
                    ""
                )

    except Exception:
        school_name = ""

    # Final DOW-only fallback.
    school_name = (
        school_name or
        getattr(plan, "school_name", "") or
        ""
    )

    subject_name = ""
    subject = getattr(plan, "subject", None)
    if subject:
        subject_name = (
            getattr(subject, "name", "") or
            getattr(subject, "subject_name", "") or
            str(subject)
        )

    academic_year = (
        getattr(plan, "academic_year", "") or
        getattr(getattr(plan, "academic_year_obj", None), "name", "") or
        getattr(getattr(plan, "academic_year_obj", None), "year", "") or
        ""
    )

    # DOW fallback: if the saved text field is empty, always use
    # the linked AcademicYear record.
    if not academic_year:
        try:
            ay_obj = getattr(plan, "academic_year_obj", None)
            if ay_obj is not None:
                academic_year = (
                    getattr(ay_obj, "name", "") or
                    getattr(ay_obj, "year", "") or
                    str(ay_obj)
                )
        except Exception:
            academic_year = academic_year or ""

    # DOW teacher name MUST come from the logged-in user's DB record.
    # Never hard-code a teacher name.
    teacher_name = str(
        getattr(plan, "dow_teacher_name", "") or ""
    ).strip()

    if not teacher_name:
        try:
            dow_teacher = getattr(plan, "teacher", None)
            if dow_teacher is not None:
                teacher_name = str(
                    getattr(dow_teacher, "get_full_name", lambda: "")() or
                    getattr(dow_teacher, "username", "") or
                    getattr(dow_teacher, "email", "") or
                    ""
                ).strip()
        except Exception:
            teacher_name = ""
# DOW Place MUST come from DOWPlan.place.
    # Never use school name as a replacement for Place.
    # DB value is rendered exactly as saved.
    place = str(
        getattr(plan, "place", "") or ""
    ).strip()



    # DOW period comes ONLY from the dates entered in the DOW form.
    # No hard-coded end date is used.
    start_date = getattr(plan, "start_date", None)
    end_date = getattr(plan, "end_date", None)

    if start_date and end_date:
        plan_period = (
            f"{start_date.strftime('%d/%m/%Y')} - "
            f"{end_date.strftime('%d/%m/%Y')}"
        )
    elif start_date:
        plan_period = start_date.strftime("%d/%m/%Y")
    elif end_date:
        plan_period = end_date.strftime("%d/%m/%Y")
    else:
        plan_period = ""

    priority_values = [
        getattr(plan, "priority_issue", "") or "",
        getattr(plan, "priority_issue_2", "") or "",
        getattr(plan, "priority_issue_3", "") or "",
    ]

    priority_display = _dow_selected_language_priorities(
        priority_values,
        language=language,
    )

    # DOW PDF uses translated priorities only.
    pdf_priorities = priority_display
    priorities = pdf_priorities

    # Use scholar content already generated for the selected language.
    scholar = _dow_dynamic_generated_content(
        getattr(plan, "priority_issue", ""),
        getattr(plan, "priority_issue_2", ""),
        getattr(plan, "priority_issue_3", ""),
        language=language,
    )

    # DOW PDF ONLY: keep Introduction, Objectives and Goal
    # fully in the selected language. Never alter saved plan data.
    if language == "am":
        intro = (
            "ይህ ዓመታዊ የቀጣይ ሙያዊ ልማት ዕቅድ "
            "የመምህሩን ሙያዊ ክህሎትና የሥራ አፈጻጸም "
            "በቀጣይነት ለማሻሻል ተዘጋጅቷል። "
            "ዕቅዱ የሙያ ልማት ፍላጎቶችን መለየት፣ "
            "ተገቢ የማሻሻያ ተግባራትን መተግበር፣ "
            "አፈጻጸሙን መከታተልና የተገኙ ውጤቶችን "
            "መገምገም ያካትታል።"
        )
        objective = (
            "1. የመምህሩን ሙያዊ እውቀትና ክህሎት ማጠናከር። "
            "2. የማስተማርና የመማር ሂደትን ማሻሻል። "
            "3. የሙያ ልማት ተግባራትን በተግባር ላይ "
            "በማዋል ውጤታማነትን መጨመር።"
        )
        goal = (
            "በዓመቱ መጨረሻ የመምህሩ ሙያዊ ብቃት፣ "
            "የማስተማር አፈጻጸምና የተማሪዎችን "
            "የመማር ውጤት የሚያሻሽል ዘላቂ የሙያ ልማት "
            "እንዲረጋገጥ ማድረግ ነው።"
        )
    else:
        intro = scholar.get("overview", "") or getattr(plan, "ai_overview", "")

        if language == "en":
            objective = (
                "1. Strengthen the teacher's professional knowledge and skills. "
                "2. Improve the teaching and learning process. "
                "3. Apply professional development activities and improve "
                "professional performance."
            )
            goal = (
                "To achieve sustained improvement in the teacher's professional "
                "competence, teaching performance, and students' learning outcomes."
            )
        else:
            objective = (
                f"1. {pdf_priorities[0]} waliin walqabatee hojii ogummaa cimsuu. "
                f"2. {pdf_priorities[1]} waliin walqabatee hojii ogummaa fooyyessuu. "
                f"3. {pdf_priorities[2]} waliin walqabatee hojii irra oolmaa fi "
                f"fooyya'iinsa cimsuu."
            )
            goal = scholar.get("goal", "")

    participants = getattr(plan, "participants", "") or ""
    responsible = getattr(plan, "responsible_people", "") or ""
    # Resources are preserved from the saved DOWPlan record.
    # Standard DOW materials are added for the selected language.
    resources = str(
        getattr(plan, "resources", "") or ""
    ).strip()

    standard_resources = {
        "om": (
            "Waraqaa, qalama, galmee hojii, galmee karoora DOW, "
            "galmee hirmaannaa, tarreeffama hordoffii, "
            "fi sanadoota ragaa"
        ),
        "en": (
            "Paper, pens, work register, DOW plan record, "
            "participation register, monitoring checklist, "
            "and evidence/documentation materials"
        ),
        "am": (
            "ወረቀት፣ እስክሪብቶ፣ የሥራ መዝገብ፣ "
            "የDOW ዕቅድ መዝገብ፣ የተሳትፎ መዝገብ፣ "
            "የክትትል ዝርዝር፣ እና የማስረጃ ሰነዶች"
        ),
    }

    standard_resource_text = standard_resources.get(
        language,
        standard_resources["om"],
    )

    if resources:
        display_resources = resources
        if standard_resource_text:
            display_resources = (
                f"{resources}; {standard_resource_text}"
            )
    else:
        display_resources = standard_resource_text
    # PDF desired change comes from the current DOW plan.
    # Do not replace it with a generated objective or sample language-pack text.
    # The database value is displayed exactly as entered/saved.
    pdf_desired_change = getattr(plan, "desired_change", "") or ""

    # Each DOW priority gets its own desired-change statement.
    # Do not repeat one generic database value for all three modules.
    priority_desired_changes = _dow_priority_desired_changes(
        priority_values,
        language=language,
    )
    
    # Coordinator comes only from DOWPlan.dow_coordinator_name.
    # Do not substitute teacher/responsible person.
    coordinator = str(
        getattr(plan, "dow_coordinator_name", "") or ""
    ).strip()

    story = []

    story.append(P(L["title"], title_style))
    story.append(Spacer(1, 4))

    # --------------------------------------------------------
    # COMPLETE DOW PDF HEADER INFORMATION
    # This table uses saved DOW data.
    # --------------------------------------------------------
    if language == "am":
        label_start_date = "የመጀመሪያ ቀን"
        label_end_date = "የመጨረሻ ቀን"
        label_coordinator = "የDOW አስተባባሪ"
        label_participants = "ተሳታፊዎች"
        label_responsible = "ተጠያቂ"
        label_resources = "አስፈላጊ ግብዓቶች"
        label_place = "የትምህርት ቤት"
        label_year = "የትምህርት ዘመን"
        label_page = "ገጽ"
    elif language == "en":
        label_start_date = "Start Date"
        label_end_date = "End Date"
        label_coordinator = "DOW Coordinator"
        label_participants = "Participants"
        label_responsible = "Responsible Person"
        label_resources = "Required Resources"
        label_place = "School"
        label_year = "Academic Year"
        label_page = "Page"
    else:
        label_start_date = "Guyyaa jalqabaa"
        label_end_date = "Guyyaa xumuraa"
        label_coordinator = "Qindeessaa DOW"
        label_participants = "Hirmaattota"
        label_responsible = "Itti gaafatamaa"
        label_resources = "Meeshaalee barbaachisan"
        label_place = "Mana Barumsaa"
        label_year = "Bara Barnootaa"
        label_page = "Fuula"

    start_date_display = (
        start_date.strftime("%d/%m/%Y")
        if start_date else "-"
    )
    end_date_display = (
        end_date.strftime("%d/%m/%Y")
        if end_date else "-"
    )

    info = [
        [P(L["school"], small_style), P(school_name or "-", body_style)],
        [P(L["teacher"], small_style), P(teacher_name or "-", body_style)],
        [P(L["subject"], small_style), P(subject_name or "-", body_style)],
        [P(label_year, small_style), P(academic_year or "-", body_style)],
    ]

    t = Table(info, colWidths=[48*mm, 130*mm], repeatRows=0)
    t.setStyle(TableStyle([
        ("GRID", (0,0), (-1,-1), 0.5, colors.grey),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("FONTNAME", (0,0), (-1,-1), dow_font),
        ("BACKGROUND", (0,0), (0,-1), colors.whitesmoke),
        ("LEFTPADDING", (0,0), (-1,-1), 5),
        ("RIGHTPADDING", (0,0), (-1,-1), 5),
        ("TOPPADDING", (0,0), (-1,-1), 5),
        ("BOTTOMPADDING", (0,0), (-1,-1), 5),
    ]))
    story.append(t)

    story.append(P(L["intro"], heading_style))
    story.append(P(intro, body_style))

    story.append(P(L["objective"], heading_style))
    if language == "am":
        # DOW PDF ONLY: render each Amharic objective as its own paragraph.
        story.append(P(
            "የመጀመሪያ ዓላማ፦ የመምህሩን ሙያዊ እውቀትና ክህሎት ማጠናከር።",
            body_style,
        ))
        story.append(P(
            "ሁለተኛ ዓላማ፦ የማስተማርና የመማር ሂደትን ማሻሻል።",
            body_style,
        ))
        story.append(P(
            "ሦስተኛ ዓላማ፦ የሙያ ልማት ተግባራትን በተግባር ላይ በማዋል ውጤታማነትን መጨመር።",
            body_style,
        ))
    else:
        story.append(P(objective, body_style))

    story.append(P(L["goal"], heading_style))
    story.append(P(goal, body_style))

    need_rows = [[P("T/L", small_style), P(L["priority"], small_style)]]
    for i, p in enumerate(pdf_priorities, 1):
        need_rows.append([P(str(i), body_style), P(p, body_style)])

    nt = Table(need_rows, colWidths=[12*mm, 166*mm], repeatRows=1)
    nt.setStyle(TableStyle([
        ("GRID", (0,0), (-1,-1), 0.5, colors.grey),
        ("BACKGROUND", (0,0), (-1,0), colors.whitesmoke),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("FONTNAME", (0,0), (-1,-1), dow_font),
        ("LEFTPADDING", (0,0), (-1,-1), 4),
        ("RIGHTPADDING", (0,0), (-1,-1), 4),
        ("TOPPADDING", (0,0), (-1,-1), 4),
        ("BOTTOMPADDING", (0,0), (-1,-1), 4),
    ]))
    story.append(nt)

    story.append(P(L["annual"], heading_style))

    annual_rows = [[
        P("T/L" if language == "om" else ("ተ.ቁ." if language == "am" else "No."), small_style),
        P(L["priority"], small_style),
        P(L["participants"], small_style),
        P(L["responsible"], small_style),
        P(label_start_date, small_style),
        P(label_end_date, small_style),
        P(L["change"], small_style),
    ]]

    # Keep PDF annual table synchronized with the database.
    # Each priority represents one DOW module.
    for i, p_display in enumerate(pdf_priorities, 1):
        if start_date and end_date:
            row_period = (
                f"{start_date.strftime('%d/%m/%Y')} - "
                f"{end_date.strftime('%d/%m/%Y')}"
            )
        elif start_date:
            row_period = start_date.strftime("%d/%m/%Y")
        elif end_date:
            row_period = end_date.strftime("%d/%m/%Y")
        else:
            row_period = "-"

        module_activities = list(
            DOWActivity.objects.filter(
                plan=plan,
                module_no=i,
            ).order_by("serial_no", "id")[:5]
        )

        module_hours = sum(
            float(getattr(a, "hours", 0) or 0)
            for a in module_activities
        )

        row_change = (
            priority_desired_changes[i - 1]
            if i - 1 < len(priority_desired_changes)
            else ""
        ) or (
            pdf_desired_change
            or scholar.get("objective", "")
            or scholar.get("goal", "")
            or "-"
        )

        annual_rows.append([
            P(str(i), small_style),
            P(p_display or "-", small_style),
            P(participants or "-", small_style),
            P(responsible or "-", small_style),
            P(start_date_display, small_style),
            P(end_date_display, small_style),
            P(row_change or "-", small_style),
        ])

    at = Table(
        annual_rows,
        colWidths=[7*mm, 31*mm, 25*mm, 25*mm, 25*mm, 25*mm, 40*mm],
        repeatRows=1,
        splitByRow=1,
    )

    at.setStyle(TableStyle([
        ("GRID", (0,0), (-1,-1), 0.45, colors.grey),
        ("BACKGROUND", (0,0), (-1,0), colors.whitesmoke),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("FONTNAME", (0,0), (-1,-1), dow_font),
        ("LEFTPADDING", (0,0), (-1,-1), 3),
        ("RIGHTPADDING", (0,0), (-1,-1), 3),
        ("TOPPADDING", (0,0), (-1,-1), 4),
        ("BOTTOMPADDING", (0,0), (-1,-1), 4),
    ]))
    story.append(at)

    # --------------------------------------------------------
    # COMMON DOW INFORMATION / RESOURCES
    # Intentionally omitted from the DOW PDF.

    story.append(Spacer(1, 6 * mm))

    # --------------------------------------------------------
    # Three modules; each has five short sessions.
    # --------------------------------------------------------
    for module_no, priority in enumerate(pdf_priorities, 1):

        story.append(PageBreak())

        module_title = (
            f"{L['module_no']} {module_no}: "
            f"{L['module']}"
        )
        story.append(P(module_title, heading_style))

        # Read the five repaired DB activities BEFORE rendering
        # the module information table so module duration is based
        # on the actual source-defined activity hours.
        db_activities = list(
            DOWActivity.objects.filter(
                plan=plan,
                module_no=module_no,
            ).order_by("serial_no", "id")[:5]
        )

        if len(db_activities) != 5:
            raise ValueError(
                f"DOW module {module_no} must contain exactly 5 "
                f"database activities before PDF generation; "
                f"found {len(db_activities)}."
            )

        module_total = sum(
            float(getattr(a, "hours", 0) or 0)
            for a in db_activities
        )

        module_change = (
            priority_desired_changes[module_no - 1]
            if module_no - 1 < len(priority_desired_changes)
            else ""
        ) or (
            pdf_desired_change
            or scholar.get("objective", "")
            or scholar.get("goal", "")
            or "-"
        )

        # ------------------------------------------------------------
        # MODULE INFORMATION
        # All fields below are read from DOWPlan / DOWActivity.
        # ------------------------------------------------------------

        module_start_time = ""
        module_end_time = ""

        for _activity in db_activities:
            _start = _dow_pdf_time(
                getattr(_activity, "start_time", None)
            )
            _end = _dow_pdf_time(
                getattr(_activity, "end_time", None)
            )

            if not module_start_time and _start:
                module_start_time = _start

            if _end:
                module_end_time = _end

        module_rows = [
        [
                P(L["module_topic"], small_style),
                P(priority or "-", body_style),
            ],
            [
                P(L["desired"], small_style),
                P(module_change or "-", body_style),
            ],
            [
                P(L["participants"], small_style),
                P(participants or "-", body_style),
            ],
            [
                P(L["responsible"], small_style),
                P(responsible or "-", body_style),
            ],
            [
                P(L["time"], small_style),
                P(_dow_pdf_hours(module_total), body_style),
            ],
            [
                P(L["start_end"], small_style),
                P(plan_period or "-", body_style),
            ],
            [
                P(L["place"], small_style),
                P(school_name or '-', body_style),
            ],
            [
                P(L["resources"], small_style),
                P(display_resources or "-", body_style),
            ],
        ]

        mt = Table(
            module_rows,
            colWidths=[58 * mm, 120 * mm],
        )

        mt.setStyle(TableStyle([
            ("GRID", (0,0), (-1,-1), 0.5, colors.grey),
            ("BACKGROUND", (0,0), (0,-1), colors.whitesmoke),
            ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("FONTNAME", (0,0), (-1,-1), dow_font),
            ("LEFTPADDING", (0,0), (-1,-1), 4),
            ("RIGHTPADDING", (0,0), (-1,-1), 4),
            ("TOPPADDING", (0,0), (-1,-1), 4),
            ("BOTTOMPADDING", (0,0), (-1,-1), 4),
        ]))
        story.append(mt)
        story.append(Spacer(1, 8))

        story.append(P(
            f"{L['short']} - {priority}",
            heading_style,
        ))

        # IMPORTANT:
        # PDF is a renderer only. It never creates or repairs
        # DOWActivity rows. The DB rows loaded above are the
        # single source of truth.

        # ------------------------------------------------------------
                # ------------------------------------------------------------
        # SHORT-SESSION ACTIVITY TABLE
        #
        # PDF keessatti:
        # Lakk. | Gosa hojii | Kaayyoo | Yeroo fudhatu
        #
        # Iddoo fi Leecalloo hin mul'atan.
        # Yeroo fudhatu DOWActivity.hours irraa dhufa.
        # ------------------------------------------------------------

        rows = [[
            P(L["serial"], small_style),
            P(L["type"], small_style),
            P(L["short_objective"], small_style),
            P(L["hours"], small_style),
        ]]

        for index, a in enumerate(db_activities[:5], 1):
            serial_no = getattr(a, "serial_no", None)

            if serial_no in (None, ""):
                serial_no = index

            localized_activity = _dow_2016_planned_activity(
                a,
                language,
            )

            display_activity_type = (
                getattr(
                    localized_activity,
                    "activity_type",
                    "",
                )
                or getattr(
                    a,
                    "activity_type",
                    "",
                )
                or ""
            )

            display_objective = (
                getattr(
                    localized_activity,
                    "objective",
                    "",
                )
                or getattr(
                    a,
                    "objective",
                    "",
                )
                or ""
            )

            activity_hours = _dow_pdf_hours(
                getattr(a, "hours", 0) or 0
            )

            rows.append([
                P(str(serial_no), small_style),
                P(display_activity_type, small_style),
                P(display_objective, small_style),
                P(activity_hours, small_style),
            ])

        st = Table(
            rows,
            colWidths=[
                10 * mm,
                43 * mm,
                82 * mm,
                23 * mm,
            ],
            repeatRows=1,
            splitByRow=1,
        )

        st.setStyle(TableStyle([
            (
                "GRID",
                (0, 0),
                (-1, -1),
                0.45,
                colors.grey,
            ),
            (
                "BACKGROUND",
                (0, 0),
                (-1, 0),
                colors.whitesmoke,
            ),
            (
                "VALIGN",
                (0, 0),
                (-1, -1),
                "TOP",
            ),
            (
                "FONTNAME",
                (0, 0),
                (-1, -1),
                dow_font,
            ),
            (
                "LEFTPADDING",
                (0, 0),
                (-1, -1),
                3,
            ),
            (
                "RIGHTPADDING",
                (0, 0),
                (-1, -1),
                3,
            ),
            (
                "TOPPADDING",
                (0, 0),
                (-1, -1),
                4,
            ),
            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, -1),
                4,
            ),
        ]))

        story.append(st)

# SHORT-SESSION COMMON DB INFORMATION / RESOURCES
# Intentionally omitted from the DOW PDF.

# FINAL DOW PERSONAL TEACHER / CPD COORDINATOR SECTION
    # Same data structure in OM / English / Amharic.
    # Only the labels are translated.
    # --------------------------------------------------------
    story.append(PageBreak())
    story.append(P(L["title"], title_style))

    if language == "om":
        dow_teacher_label = "Maqaa Barsiisaa DOW Dhuunfaa"
        dow_coordinator_label = "Maqaa Qindeessaa DOW"
    elif language == "en":
        dow_teacher_label = "DOW Personal Teacher Name"
        dow_coordinator_label = "CPD Coordinator Name"
    else:
        dow_teacher_label = "የDOW የግል መምህር ስም"
        dow_coordinator_label = "የቀጣይ ሙያዊ ልማት አስተባባሪ ስም"

    if language == "om":
        teacher_sign_label = "Mallattoo Barsiisaa DOW Dhuunfaa"
        coordinator_sign_label = "Mallattoo Qindeessaa DOW"
    elif language == "en":
        teacher_sign_label = "DOW Personal Teacher Signature"
        coordinator_sign_label = "CPD Coordinator Signature"
    else:
        teacher_sign_label = "የDOW የግል መምህር ፊርማ"
        coordinator_sign_label = "የቀጣይ ሙያዊ ልማት አስተባባሪ ፊርማ"

    signature_rows = [
        [
            P(dow_teacher_label, small_style),
            P(dow_coordinator_label, small_style),
        ],
        [
            P(teacher_name or "-", body_style),
            P(coordinator or "-", body_style),
        ],
        [
            P(teacher_sign_label, small_style),
            P(coordinator_sign_label, small_style),
        ],
        [
            P("____________________________", body_style),
            P("____________________________", body_style),
        ],
        [
            P(L["date"], small_style),
            P(L["date"], small_style),
        ],
        [
            P("____________________________", body_style),
            P("____________________________", body_style),
        ],
    ]

    sig = Table(signature_rows, colWidths=[89*mm, 89*mm])
    sig.setStyle(TableStyle([
        ("GRID", (0,0), (-1,-1), 0.5, colors.grey),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("FONTNAME", (0,0), (-1,-1), dow_font),
        ("LEFTPADDING", (0,0), (-1,-1), 7),
        ("RIGHTPADDING", (0,0), (-1,-1), 7),
        ("TOPPADDING", (0,0), (-1,-1), 8),
        ("BOTTOMPADDING", (0,0), (-1,-1), 8),
    ]))

    story.append(sig)

    def footer(canvas, doc):
        canvas.saveState()

        try:
            canvas.setFont(dow_font, 7)
        except Exception:
            canvas.setFont("Helvetica", 7)

        page_no = getattr(
            canvas,
            "_pageNumber",
            1,
        )

        footer_school = str(
            school_name or "-"
        ).replace("\n", " ").strip()

        footer_teacher = str(
            teacher_name or "-"
        ).replace("\n", " ").strip()

        footer_coordinator = str(
            coordinator or "-"
        ).replace("\n", " ").strip()

        footer_year = str(
            academic_year or "-"
        ).replace("\n", " ").strip()

        footer_period = str(
            plan_period or "-"
        ).replace("\n", " ").strip()

        if language == "am":
            footer_school_label = "ትምህርት ቤት"
            footer_teacher_label = "መምህር"
            footer_coordinator_label = "DOW አስተባባሪ"
            footer_year_label = "የትምህርት ዘመን"
            footer_period_label = "የዕቅድ ጊዜ"
            footer_page_label = "ገጽ"
        elif language == "en":
            footer_school_label = "School"
            footer_teacher_label = "Teacher"
            footer_coordinator_label = "DOW Coordinator"
            footer_year_label = "Academic Year"
            footer_period_label = "Plan Period"
            footer_page_label = "Page"
        else:
            footer_school_label = "Mana Barumsaa"
            footer_teacher_label = "Barsiisaa"
            footer_coordinator_label = "Qindeessaa DOW"
            footer_year_label = "Bara Barnootaa"
            footer_period_label = "Yeroo Karooraa"
            footer_page_label = "Fuula"

        footer_left = (
            f"{footer_school_label}: {footer_school}"
        )

        footer_center = (
            f"{footer_teacher_label}: {footer_teacher} | "
            f"{footer_coordinator_label}: {footer_coordinator}"
        )

        footer_right = (
            f"{footer_year_label}: {footer_year} | "
            f"{footer_period_label}: {footer_period} | "
            f"{footer_page_label}: {page_no}"
        )

        canvas.drawString(
            12 * mm,
            10 * mm,
            footer_left[:70],
        )

        canvas.drawCentredString(
            A4[0] / 2,
            10 * mm,
            footer_center[:90],
        )

        canvas.drawRightString(
            A4[0] - 12 * mm,
            10 * mm,
            footer_right[:90],
        )

        canvas.restoreState()


    doc.build(
        story,
        onFirstPage=footer,
        onLaterPages=footer,
    )

    buffer.seek(0)

    response = FileResponse(
        buffer,
        content_type="application/pdf",
    )

    response["Content-Disposition"] = (
        f'attachment; filename="DOW_Lesson_Plan_{academic_year or pk}.pdf"'
    )

    return response


@login_required

def monthly_work_pdf(request, pk):
    report=get_object_or_404(TeacherMonthlyWork,id=pk,teacher=request.user)
    styles=getSampleStyleSheet(); styles.add(ParagraphStyle(name="Small",parent=styles["BodyText"],fontSize=7.2,leading=9))
    buffer=BytesIO(); doc=SimpleDocTemplate(buffer,pagesize=A4,rightMargin=28,leftMargin=28,topMargin=64,bottomMargin=35,title=f"Monthly Teacher Work Report {pk}")
    story=[Paragraph("GABAASA RAAWWII HOJII KAN JI'AA",styles["Title"]),Spacer(1,5)]
    rows=[["Guyyaa",str(report.created_at.date())],["Maqaa Barsiisaa",request.user.get_full_name() or request.user.username],["Ji'a",report.month]]
    counts=[["Gosa hojii hojjetame","Safartuu","Karoora","Raawwii","%"],
            ["Karoora barnootaa", "Lak.", str(report.lesson_plans_completed), str(report.lesson_plans_completed), "100%"],
            ["Qormaata qophaa'e", "Lak.", str(report.exams_prepared), str(report.exams_prepared), "100%"],
            ["Madaallii sirreeffame", "Lak.", str(report.assessments_marked), str(report.assessments_marked), "100%"],
            ["Deeggarsa barattootaa", "Marsaa", str(report.student_support_sessions), str(report.student_support_sessions), "100%"],
            ["Hordoffii attendance", "Yeroo", str(report.attendance_followups), str(report.attendance_followups), "100%"],
            ["Raawwii DOW", "Lak.", str(report.dow_activities_completed), str(report.dow_activities_completed), "100%"]]
    t=Table([[ _pdf_paragraph(x,styles["BodyText"]) for x in r] for r in rows],colWidths=[155,355]); t.setStyle(TableStyle([("GRID",(0,0),(-1,-1),.45,colors.grey),("BACKGROUND",(0,0),(0,-1),colors.lightgrey),("VALIGN",(0,0),(-1,-1),"TOP")]))
    story += [t,Spacer(1,6),Table([[ _pdf_paragraph(x,styles["BodyText"]) for x in r] for r in counts],colWidths=[150,65,80,80,55],repeatRows=1,style=TableStyle([("GRID",(0,0),(-1,-1),.4,colors.grey),("BACKGROUND",(0,0),(-1,0),colors.lightgrey),("VALIGN",(0,0),(-1,-1),"TOP")])),Spacer(1,6)]
    detail=[["Milestone / Achievement",report.achievements or "-"],["Rakkoo",report.challenges or "-"],["Karoora Ji'a Itti Aanu",report.next_month_plan or "-"],["Ragaa / Evidence",report.evidence or "-"]]
    t=Table([[ _pdf_paragraph(x,styles["BodyText"]) for x in r] for r in detail],colWidths=[155,355]); t.setStyle(TableStyle([("GRID",(0,0),(-1,-1),.45,colors.grey),("BACKGROUND",(0,0),(0,-1),colors.lightgrey),("VALIGN",(0,0),(-1,-1),"TOP")]))
    story += [t,Spacer(1,8),_signature_table(styles,["Maqaa Barsiisaa","Maqaa H/Muummee"])]
    doc.build(story,onFirstPage=_pdf_page_decorator,onLaterPages=_pdf_page_decorator); buffer.seek(0)
    return HttpResponse(buffer.getvalue(),content_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="Monthly_Work_{pk}.pdf"'})




@role_required("TEACHER", "ADMIN")
@login_required
def dow_monthly_pdf(request, plan_id, report_id):
    """
    COMPLETE MONTHLY DOW IMPLEMENTATION REPORT.

    Source:
        DOWPlan + DOWActivity

    The selected month is used to divide the annual DOW plan
    into the activities belonging to that month.

    IMPORTANT:
    - Does NOT use DOWMonthlyImplementation.activity_entries.
    - Does NOT create a separate Monthly Work implementation report.
    - Does NOT invent completed results.
    - Does NOT change DOWPlan or DOWActivity database values.
    - Annual/Daily/Weekly lesson-plan logic and PDFs are untouched.
    """
    from io import BytesIO
    from decimal import Decimal

    from django.shortcuts import get_object_or_404
    from django.http import FileResponse

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import (
        getSampleStyleSheet,
        ParagraphStyle,
    )
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate,
        Paragraph,
        Spacer,
        Table,
        TableStyle,
    )

    # DOW monthly PDF only: register Ethiopic font when available.
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    _register_dow_unicode()
    # Latin-script reports use Helvetica; Amharic uses the registered
    # Ethiopic font. DOW monthly PDF only.
    dow_monthly_font = "Helvetica"


    # ============================================================
    # 1. LOAD DOW PLAN
    # ============================================================
    plan = get_object_or_404(
        DOWPlan,
        pk=plan_id,
        teacher=request.user,
    )

    # Teacher name: use the name entered and saved in the DOW plan.
    # For older plans where teacher_name is empty, fall back to the linked User.
    teacher_obj = getattr(plan, "teacher", None)
    teacher_name = str(
        getattr(plan, "teacher_name", "") or ""
    ).strip()

    if not teacher_name and teacher_obj:
        teacher_name = (
            getattr(teacher_obj, "get_full_name", lambda: "")()
            or getattr(teacher_obj, "username", "")
            or getattr(teacher_obj, "email", "")
            or str(teacher_obj)
            or ""
        )

    teacher_name = str(teacher_name or "").strip()

    # The report object is used only to identify the selected month.
    report = get_object_or_404(
        DOWMonthlyImplementation,
        pk=report_id,
        plan=plan,
        teacher=request.user,
    )

    # ============================================================
    # 2. SELECTED LANGUAGE
    # ============================================================
    language = (
        request.GET.get("language")
        or request.POST.get("language")
        or getattr(plan, "language", "om")
        or "om"
    ).strip().lower()

    if language not in {"om", "en", "am"}:
        language = "om"

    if language == "am" and "DOWUnicode" in pdfmetrics.getRegisteredFontNames():
        dow_monthly_font = "DOWUnicode"

    # ============================================================
    # 3. SELECTED MONTH
    #
    # The monthly page stores the selected month in report.month.
    # This SAME month is passed to _dow_month_activities().
    # ============================================================
    month_value = str(
        getattr(report, "month", "")
        or ""
    ).strip()

    if not month_value:
        month_value = (
            request.GET.get("month")
            or request.POST.get("month")
            or ""
        ).strip()

    # ============================================================
    # 4. MONTH LABELS
    # ============================================================
    month_names = {
        "01": {
            "om": "Amajjii",
            "en": "January",
            "am": "መስከረም",
        },
        "02": {
            "om": "Guraandhala",
            "en": "February",
            "am": "ጥቅምት",
        },
        "03": {
            "om": "Bitootessaa",
            "en": "March",
            "am": "ኅዳር",
        },
        "04": {
            "om": "Elba",
            "en": "April",
            "am": "ታኅሣሥ",
        },
        "05": {
            "om": "Caamsaa",
            "en": "May",
            "am": "ጥር",
        },
        "06": {
            "om": "Waxabajjii",
            "en": "June",
            "am": "የካቲት",
        },
        "07": {
            "om": "Adooleessa",
            "en": "July",
            "am": "መጋቢት",
        },
        "08": {
            "om": "Hagayya",
            "en": "August",
            "am": "ሚያዝያ",
        },
        "09": {
            "om": "Fulbaana",
            "en": "September",
            "am": "ግንቦት",
        },
        "10": {
            "om": "Onkololeessa",
            "en": "October",
            "am": "ሰኔ",
        },
        "11": {
            "om": "Sadaasa",
            "en": "November",
            "am": "ሐምሌ",
        },
        "12": {
            "om": "Muddee",
            "en": "December",
            "am": "ነሐሴ",
        },
    }

    month_label = month_value or "-"

    if "-" in month_value:
        parts = month_value.split("-", 1)

        if len(parts) == 2:
            year_part = parts[0].strip()
            month_part = parts[1].strip().zfill(2)

            if month_part in month_names:
                month_label = (
                    month_names[month_part].get(
                        language,
                        month_names[month_part]["om"],
                    )
                )

                if year_part:
                    month_label = (
                        f"{month_label} {year_part}"
                    )

    # ============================================================
    # 5. REFERENCE-PDF LABELS
    # ============================================================
    labels_by_language = {
        "om": {
            "title": "Gabaasa DOW Kan ji'a",
            "teacher": "Barsiisaa",
            "no": "Lakk.",
            "priority": (
                "Mata duree DOW dursi kennameef"
            ),
            "activity": (
                "Wayitii xixiqqaa hojjetame"
            ),
            "participants": "Hirmaattota",
            "date": "Guyyaa hojjetame",
            "hours": "Sa'aatii fudhate",
            "description": "Ibsa",
            "teacher_name": "Maqaa Barsiisaa",
            "coordinator": (
                "Maqaa I/G Koree DOW"
            ),
            "signature": "Mallattoo",
            "day": "Guyyaa",
            "no_data": (
                "Ji'a kanaaf hojii DOW "
                "karoora keessaa hin argamne."
            ),
        },
        "en": {
            "title": "DOW Report for",
            "teacher": "Teacher",
            "no": "No.",
            "priority": "DOW Priority",
            "activity": "Short-term activity completed",
            "participants": "People worked with",
            "date": "Date completed",
            "hours": "Time taken",
            "description": "Description",
            "teacher_name": "Teacher Name",
            "coordinator": (
                "DOW Committee Coordinator"
            ),
            "signature": "Signature",
            "day": "Date",
            "no_data": (
                "No DOW activities were found "
                "for the selected month."
            ),
        },
        "am": {
            "title": "የወሩ የDOW ሪፖርት",
            "teacher": "መምህር",
            "no": "ተ.ቁ",
            "priority": "የDOW ቅድሚያ ጉዳይ",
            "activity": (
                "የተከናወነ አጭር ጊዜ ተግባር"
            ),
            "participants": "አብረው የሠሩ ሰዎች",
            "date": "የተከናወነበት ቀን",
            "hours": "የወሰደው ጊዜ",
            "description": "ማብራሪያ",
            "teacher_name": "የመምህር ስም",
            "coordinator": (
                "የDOW ኮሚቴ ኃላፊ"
            ),
            "signature": "ፊርማ",
            "day": "ቀን",
            "no_data": (
                "ለተመረጠው ወር የDOW ተግባር "
                "አልተገኘም።"
            ),
        },
    }

    labels = labels_by_language[language]

    # ============================================================
    # 6. PRIORITY TITLES
    #
    # These are the REAL teacher-entered DOW priorities.
    # Translation is display-only.
    # ============================================================
    raw_priorities = [
        getattr(plan, "priority_issue", ""),
        getattr(plan, "priority_issue_2", ""),
        getattr(plan, "priority_issue_3", ""),
    ]

    localized_priorities = (
        _dow_selected_language_priorities(
            raw_priorities,
            language=language,
        )
    )

    priority_map = {
        1: (
            localized_priorities[0]
            if len(localized_priorities) > 0
            else ""
        ),
        2: (
            localized_priorities[1]
            if len(localized_priorities) > 1
            else ""
        ),
        3: (
            localized_priorities[2]
            if len(localized_priorities) > 2
            else ""
        ),
    }

    # ============================================================
    # 7. SELECT ACTIVITIES FOR THIS MONTH (READ-ONLY).
    # Do not call _dow_month_activities(): it assigns/saves dates.
    # ============================================================
    first_month_day, last_month_day = _dow_month_bounds(month_value)

    candidates = list(
        plan.activities.filter(module_no__in=(1, 2, 3))
        .order_by("module_no", "serial_no", "id")
    )

    month_activities = []

    if first_month_day and last_month_day:
        for item in candidates:
            item_start = getattr(item, "start_date", None)
            item_end = getattr(item, "end_date", None)

            if item_start and item_end:
                if item_start <= last_month_day and item_end >= first_month_day:
                    month_activities.append(item)
                continue

            item_date = item_start or item_end
            if item_date:
                if first_month_day <= item_date <= last_month_day:
                    month_activities.append(item)
                continue

            timeframe = str(getattr(item, "timeframe", "") or "").lower()
            month_keys = {
                month_value.lower(),
                month_value.replace("-", "/").lower(),
                first_month_day.strftime("%B").lower(),
            }

            if any(key and key in timeframe for key in month_keys):
                month_activities.append(item)

    # Read-only fallback:
    # If activities have no individual dates/timeframes, but the saved
    # DOW plan covers the selected month, include its activities.
    # This is needed for plans such as Plan 266, whose 15 activities
    # have empty timeframe and NULL start_date/end_date.
    has_activity_schedule = any(
        getattr(item, "start_date", None)
        or getattr(item, "end_date", None)
        or str(getattr(item, "timeframe", "") or "").strip()
        for item in candidates
    )

    plan_start = getattr(plan, "start_date", None)
    plan_end = getattr(plan, "end_date", None)

    plan_covers_month = False
    if first_month_day and last_month_day:
        if plan_start and plan_end:
            plan_covers_month = (
                plan_start <= last_month_day
                and plan_end >= first_month_day
            )
        elif plan_start:
            plan_covers_month = plan_start <= last_month_day
        elif plan_end:
            plan_covers_month = plan_end >= first_month_day

    if not month_activities and candidates:
        if plan_covers_month and not has_activity_schedule:
            month_activities = candidates
        elif (
            not plan_start
            and not plan_end
            and not has_activity_schedule
        ):
            # Legacy plans without any date information.
            month_activities = candidates

    # 8. LOCALIZE + BUILD THE COMPLETE MONTHLY DOW REPORT
    # ============================================================

    # ------------------------------------------------------------
    # DOW PDF document container.
    # PDF rendering only.
    # Does NOT modify DOWPlan/DOWActivity.
    # Does NOT affect Annual/Daily/Weekly lesson-plan PDFs.
    # ------------------------------------------------------------
    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        rightMargin=10 * mm,
        leftMargin=10 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=f"Gabaasa Raawwii DOW - {month_label}",
    )
    def clean(value):
        if value is None:
            return ""
        return str(value).strip()

    def esc(value):
        return (
            clean(value)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br/>")
        )

    def format_date(value):
        if not value:
            return ""

        if hasattr(value, "strftime"):
            try:
                return value.strftime("%d/%m/%Y")
            except Exception:
                pass

        return clean(value)

    def format_hours(value):
        try:
            number = Decimal(str(value or 0))
        except Exception:
            number = Decimal("0")

        if number == number.to_integral():
            return str(int(number))

        return (
            f"{number:.2f}"
            .rstrip("0")
            .rstrip(".")
        )

    # ============================================================
    # 11B. BUILD DOW REPORT ROWS
    # ============================================================
    # IMPORTANT:
    # - Use DOWActivity directly.
    # - Do NOT use DOWMonthlyImplementation.activity_entries.
    # - Do NOT use Monthly Work.
    # - Do NOT invent implementation results.
    # - Keep the three user-entered DOW priorities unchanged.
    # - This section is ONLY for the DOW PDF.
    # ============================================================

    rows = []

    # DOW monthly report: reuse activities selected for this month.
    # No database changes.
    activities = month_activities

    # A monthly report must contain only activities belonging to
    # the selected month. Never pull activities from other months.

    # User-entered priorities are the authoritative titles.
    raw_priorities = [
        str(
            getattr(plan, "priority_issue", "")
            or ""
        ).strip(),
        str(
            getattr(plan, "priority_issue_2", "")
            or ""
        ).strip(),
        str(
            getattr(plan, "priority_issue_3", "")
            or ""
        ).strip(),
    ]

    # Keep the selected language only for display.
    display_priorities = list(
        _dow_selected_language_priorities(
            raw_priorities,
            language=language,
        )
        or []
    )

    while len(display_priorities) < 3:
        display_priorities.append("")

    # In English/Amharic, never silently display an Oromo source title
    # when translation is unavailable. Keep the teacher's DB value intact.
    for i in range(3):
        if not str(display_priorities[i] or "").strip():
            display_priorities[i] = (
                raw_priorities[i] if language == "om" else ""
            )

    for activity in activities:

        module_no = int(
            getattr(activity, "module_no", 0)
            or 0
        )

        if module_no not in (1, 2, 3):
            continue

        # --------------------------------------------------------
        # Activity text — REPORT DISPLAY ONLY
        # --------------------------------------------------------
        # IMPORTANT:
        # Use the report-localized activity here.
        #
        # _dow_2016_localized_activity() supplies:
        #   - selected-language wording
        #   - COMPLETED-ACTION / past-tense wording
        #
        # The database DOWActivity object is NOT modified.
        # --------------------------------------------------------
        # Status-aware wording:
        # COMPLETED qofa completed-action wording fayyadama.
        # PLANNED, IN_PROGRESS fi DELAYED original planning text tursiisu.
        # Monthly PDF wording is displayed in completed-action form.
        # This is a display-only copy; the saved activity/status is untouched.
        try:
            localized_activity = _dow_2016_localized_activity(
                activity,
                language=language,
            )
        except Exception:
            localized_activity = activity

        activity_text = str(
            getattr(localized_activity, "activity_type", "")
            or ""
        ).strip()

        objective_text = str(
            getattr(localized_activity, "objective", "")
            or ""
        ).strip()

        expected_change_text = str(
            getattr(localized_activity, "expected_change", "")
            or ""
        ).strip()

        # Description is made from the completed-action report text.
        description_parts = []

        if objective_text:
            description_parts.append(
                objective_text
            )

        if expected_change_text:
            description_parts.append(
                expected_change_text
            )

        description = " ".join(
            description_parts
        ).strip()


        # Gabaasa ji'aa: haala raawwii fi bu'aa hojii dabaluu.
        # Display completed status in this report without saving it.
        raw_status = "COMPLETED"
        raw_result = str(getattr(activity, "actual_result", "") or "").strip()
        raw_evidence = str(getattr(activity, "evidence", "") or "").strip()

        status_text = {
            "om": {
                "PLANNED": "Karoorfame",
                "IN_PROGRESS": "Raawwatamaa jira",
                "COMPLETED": "Raawwatame",
                "DELAYED": "Harkifate",
            },
            "en": {
                "PLANNED": "Planned",
                "IN_PROGRESS": "In progress",
                "COMPLETED": "Completed",
                "DELAYED": "Delayed",
            },
            "am": {
                "PLANNED": "ታቅዷል",
                "IN_PROGRESS": "በሂደት ላይ",
                "COMPLETED": "ተጠናቋል",
                "DELAYED": "ዘግይቷል",
            },
        }
        selected_lang = str(language or "om").strip().lower()
        if selected_lang not in status_text:
            selected_lang = "om"

        field_labels = {
            "om": ("Haala raawwii", "Bu'aa raawwii", "Ragaa"),
            "en": ("Implementation status", "Actual result", "Evidence"),
            "am": ("የአፈጻጸም ሁኔታ", "ትክክለኛ ውጤት", "ማስረጃ"),
        }
        status_label = status_text[selected_lang].get(raw_status, raw_status)
        status_name, result_name, evidence_name = field_labels[selected_lang]

        extra_parts = [f"{status_name}: {status_label}"]
        if raw_result:
            extra_parts.append(f"{result_name}: {raw_result}")
        if raw_evidence:
            extra_parts.append(f"{evidence_name}: {raw_evidence}")

        extra_description = " | ".join(extra_parts)
        description = " | ".join(
            item for item in (description, extra_description) if item
        ).strip()
        # If the activity itself is empty, do not create a
        # meaningless PDF row.
        if not activity_text and not description:
            continue

        # --------------------------------------------------------
        # PARTICIPANTS
        # Use saved activity participants; if empty, use saved plan participants.
        # Preserve recorded names in every selected language.
        raw_participants = str(
            getattr(activity, "participants", "") or ""
        ).strip()

        if not raw_participants:
            raw_participants = str(
                getattr(plan, "participants", "") or ""
            ).strip()

        participant_items = [
            item.strip()
            for item in re.split(r"[;,]", raw_participants)
            if item.strip()
        ]

        translated_participant_items = []

        for participant_item in participant_items:
            translated_item = participant_item

            if language in {"en", "am"}:
                try:
                    candidate = _dow_translate_text_dynamic(
                        participant_item,
                        language=language,
                    )
                    if candidate and candidate.strip():
                        translated_item = candidate.strip()
                except Exception:
                    pass

            translated_participant_items.append(translated_item)

        participants = "; ".join(translated_participant_items) or "-"

        # Date
        # --------------------------------------------------------
        # DATE ONLY.
        # No weekday / Wednesday calculation.
        # Existing DB date is preserved for display.
        # If DB date is empty, generate a safe sequential date
        # inside the selected month.
        # PDF display only; database is NOT modified.
        # --------------------------------------------------------
        # --------------------------------------------------------
        # Use the dates saved on this activity; never invent Wednesdays.
        _start_date = getattr(activity, "start_date", None)
        _end_date = getattr(activity, "end_date", None)

        if _start_date and _end_date and _start_date != _end_date:
            activity_date = (
                _dow_eth_date_text(_start_date)
                + " - "
                + _dow_eth_date_text(_end_date)
            )
        elif _start_date:
            activity_date = _dow_eth_date_text(_start_date)
        elif _end_date:
            activity_date = _dow_eth_date_text(_end_date)
        else:
            activity_date = ""

        start_clock_value = getattr(activity, "start_time", None)
        end_clock_value = getattr(activity, "end_time", None)

        def _dow_clock_text(value):
            if not value:
                return ""
            try:
                return _dow_eth_clock_text(value)
            except Exception:
                return str(value).strip()

        start_clock_text = _dow_clock_text(start_clock_value)
        end_clock_text = _dow_clock_text(end_clock_value)
        if start_clock_text and end_clock_text:
            activity_time = start_clock_text + " - " + end_clock_text
        else:
            activity_time = start_clock_text or end_clock_text

        priority_index = module_no - 1

        priority_display = ""

        if 0 <= priority_index < len(display_priorities):
            priority_display = str(
                display_priorities[priority_index]
                or ""
            ).strip()

        if not priority_display:
            if language == "om":
                priority_display = str(
                    raw_priorities[priority_index] or ""
                ).strip()
            elif language == "en":
                priority_display = "Priority translation unavailable"
            else:
                priority_display = "የቅድሚያ ጉዳይ ትርጉም አልተገኘም"

        # --------------------------------------------------------
        # HOURS
        # Sa'aatii hojii DOW irraa qofa fudhata.
        # PDF display only; DB hin jijjiiru.
        # --------------------------------------------------------
        raw_hours = getattr(
            activity,
            "hours",
            None,
        )

        hours_text = format_hours(raw_hours)

        rows.append(
            {
                "module": module_no,
                "priority": priority_display,
                "activity": activity_text,
                "participants": participants,
                "date": activity_date,
                "time": activity_time,
                "hours": hours_text,
                "hours_value": raw_hours,
                "start_clock": start_clock_value,
                "end_clock": end_clock_value,
                "description": description,
            }
        )

    # ------------------------------------------------------------
    # GROUP ACTIVITIES BY PRIORITY.
    # Similar activities share one date and one time slot.
    # Duration = longest activity in the priority group.
    # PDF display only; database hin jijjiiru.
    from datetime import (
        datetime as _DOWDateTime,
        timedelta as _DOWTimedelta,
        time as _DOWTime,
    )

    _report_wednesdays = _dow_month_wednesday_dates(month_value)

    if rows and _report_wednesdays:
        _module_rows = {1: [], 2: [], 3: []}

        for _source_row in rows:
            _module_rows.setdefault(
                _source_row.get("module"), []
            ).append(_source_row)

        _day_start = _DOWTime(8, 30)
        _day_end = _DOWTime(17, 0)
        _scheduled_rows = []

        for _group_index, _module in enumerate((1, 2, 3)):
            _group = _module_rows.get(_module, [])
            if not _group:
                continue

            _wednesday = _report_wednesdays[
                _group_index % len(_report_wednesdays)
            ]

            _longest_minutes = 0
            for _item in _group:
                try:
                    _duration = Decimal(
                        str(_item.get("hours_value") or 0)
                    )
                    _minutes = int(
                        (_duration * Decimal("60")).quantize(Decimal("1"))
                    )
                    _longest_minutes = max(
                        _longest_minutes, _minutes
                    )
                except Exception:
                    pass

            _start_dt = _DOWDateTime.combine(
                _wednesday, _day_start
            )
            _end_dt = _start_dt + _DOWTimedelta(
                minutes=_longest_minutes
            )
            _day_end_dt = _DOWDateTime.combine(
                _wednesday, _day_end
            )

            if _longest_minutes > 0 and _end_dt <= _day_end_dt:
                _shared_time = (
                    _dow_eth_clock_text(_start_dt.time())
                    + " - "
                    + _dow_eth_clock_text(_end_dt.time())
                )
            else:
                _shared_time = "-"

            for _item in _group:
                _scheduled_rows.append(
                    dict(
                        _item,
                        date=_dow_eth_date_text(_wednesday),
                        time=_shared_time,
                    )
                )

        rows = _scheduled_rows

    # Do not repopulate an empty month with activities from other months.

    print(
        "[DOW PDF] PLAN=",
        plan.pk,
        "MONTH=",
        month_value,
        "LANG=",
        language,
        "ACTIVITIES=",
        len(activities),
        "ROWS=",
        len(rows),
        flush=True,
    )

    # ============================================================
    # 12. REFERENCE DOW TABLE
    # ============================================================
    headers = [
        labels["no"],
        labels["priority"],
        labels["activity"],
        labels["participants"],
        labels["date"],
        ("Yeroo jalqabaa-xumuraa" if language == "om" else ("Start-end time" if language == "en" else "የመጀመሪያና የመጨረሻ ሰዓት")),
        labels["hours"],
        labels["description"],
    ]

    # ------------------------------------------------------------
    # DOW PDF TABLE HEADER STYLE
    # ------------------------------------------------------------
    # header_style was referenced below but was not defined in this
    # PDF function. Define it locally so the DOW PDF can render.
    #
    # This is PDF presentation only.
    # It does not modify DOW data, activities, priorities, or
    # Annual/Daily/Weekly lesson-plan logic.
    # ------------------------------------------------------------
    # ------------------------------------------------------------
    # DOW PDF cell/header styles.
    # PDF presentation only.
    # Does NOT modify DOW data or any lesson-plan logic.
    # ------------------------------------------------------------
    cell_style = ParagraphStyle(
        "DOWPDFCell",
        parent=getSampleStyleSheet()["Normal"],
        fontName=dow_monthly_font,
        alignment=TA_LEFT,
        fontSize=7,
        leading=8.5,
    )

    header_style = ParagraphStyle(
        "DOWPDFHeader",
        parent=cell_style,
        fontName=dow_monthly_font,
        alignment=TA_CENTER,
        fontSize=7.5,
        leading=9,
    )

    center_style = ParagraphStyle(
        "DOWPDFCenter",
        parent=cell_style,
        alignment=TA_CENTER,
        fontSize=7,
        leading=8.5,
    )

    # Amharic monthly PDF: numeric-only cells use a Latin font.
    # Ethiopic text continues using DOWUnicode.
    numeric_center_style = (
        ParagraphStyle(
            "DOWPDFNumericCenter",
            parent=center_style,
            fontName="Helvetica",
            alignment=TA_CENTER,
            fontSize=7,
            leading=8.5,
        )
        if language == "am"
        else center_style
    )

    # --------------------------------------------------------
    # DOW REPORT TITLE
    # Fakkeenya:
    # Gabaasa DOW Kan ji'a Fulbaanaa
    #
    # PDF display only.
    # DB hin jijjiiru.
    # --------------------------------------------------------
    title_style = ParagraphStyle(
        "DOWPDFTitle",
        parent=getSampleStyleSheet()["Title"],
        fontName=dow_monthly_font,
        alignment=TA_CENTER,
        fontSize=15,
        leading=18,
        spaceAfter=5,
    )

    teacher_style = ParagraphStyle(
        "DOWPDFTeacher",
        parent=cell_style,
        fontName=dow_monthly_font,
        alignment=TA_CENTER,
        fontSize=9,
        leading=11,
        spaceAfter=8,
    )

    story = []
    story.append(
        Paragraph(
            clean(
                f"{labels['title']} "
                f"{month_label}"
            ),
            title_style,
        )
    )

    teacher_name_display = esc(teacher_name or "-")

    if language == "am":
        teacher_name_display = (
            '<font name="Helvetica">'
            + esc(teacher_name or "-")
            + '</font>'
        )

    story.append(
        Paragraph(
            esc(labels["teacher_name"])
            + ": "
            + teacher_name_display,
            teacher_style,
        )
    )

    table_data = [[
        Paragraph(
            esc(headers[0]),
            header_style,
        ),
        Paragraph(
            esc(headers[1]),
            header_style,
        ),
        Paragraph(
            esc(headers[2]),
            header_style,
        ),
        Paragraph(
            esc(headers[3]),
            header_style,
        ),
        Paragraph(
            esc(headers[4]),
            header_style,
        ),
        Paragraph(
            esc(headers[5]),
            header_style,
        ),
        Paragraph(
            esc(headers[6]),
            header_style,
        ),
        Paragraph(
            esc(headers[7]),
            header_style,
        ),
    ]]

    # ------------------------------------------------------------
    # DOW priority headings: match the Detail page layout.
    # First row of each module displays its number and priority.
    # Following rows leave those two cells blank.
    # No ReportLab SPAN is used.

    module_group_rows = []

    if rows:
        current_module = None
        current_group_start = None

        for row in rows:
            module_no = int(row.get("module") or 0)

            if module_no not in (1, 2, 3):
                continue

            if module_no != current_module:
                if current_group_start is not None:
                    module_group_rows.append(
                        (current_group_start, len(table_data) - 1)
                    )

                current_group_start = len(table_data)
                current_module = module_no

                number_cell = Paragraph(
                    esc(f"{module_no}."),
                    numeric_center_style,
                )
                priority_cell = Paragraph(
                    esc(row.get("priority") or ""),
                    center_style,
                )
            else:
                number_cell = Paragraph("", numeric_center_style)
                priority_cell = Paragraph("", center_style)

            table_data.append([
                number_cell,
                priority_cell,
                Paragraph(esc(row.get("activity") or ""), center_style),
                Paragraph(esc(row.get("participants") or ""), center_style),
                Paragraph(esc(row.get("date") or "-"), numeric_center_style),
                Paragraph(esc(row.get("time") or "-"), numeric_center_style),
                Paragraph(esc(row.get("hours") or "-"), numeric_center_style),
                Paragraph(esc(row.get("description") or ""), center_style),
            ])

        if current_group_start is not None:
            module_group_rows.append(
                (current_group_start, len(table_data) - 1)
            )
    else:
        table_data.append([
            Paragraph("-", numeric_center_style),
            Paragraph("-", center_style),
            Paragraph(esc(labels["no_data"]), center_style),
            Paragraph("-", center_style),
            Paragraph("-", numeric_center_style),
            Paragraph("-", numeric_center_style),
            Paragraph("-", numeric_center_style),
            Paragraph("-", center_style),
        ])

    table = Table(
        table_data,
        colWidths=[
            9 * mm,
            40 * mm,
            44 * mm,
            35 * mm,
            23 * mm,
            23 * mm,
            18 * mm,
            64 * mm,
        ],
        repeatRows=1,
        hAlign="CENTER",
    )

    commands = [
        (
            "GRID",
            (0, 0),
            (-1, -1),
            0.45,
            colors.black,
        ),
        (
            "VALIGN",
            (0, 0),
            (-1, -1),
            "MIDDLE",
        ),
        (
            "BACKGROUND",
            (0, 0),
            (-1, 0),
            colors.HexColor("#E6E6E6"),
        ),
        (
            "LEFTPADDING",
            (0, 0),
            (-1, -1),
            2.2,
        ),
        (
            "RIGHTPADDING",
            (0, 0),
            (-1, -1),
            2.2,
        ),
        (
            "TOPPADDING",
            (0, 0),
            (-1, -1),
            2.5,
        ),
        (
            "BOTTOMPADDING",
            (0, 0),
            (-1, -1),
            2.5,
        ),
        (
            "ALIGN",
            (0, 0),
            (0, -1),
            "CENTER",
        ),
        (
            "ALIGN",
            (4, 1),
            (5, -1),
            "CENTER",
        ),
    ]


    # Merge DOW priority number and title vertically.
    # Each priority appears once across its related activity rows.
    # PDF display only: no database changes.
    for group_start, group_end in module_group_rows:
        if group_end > group_start:
            commands.append((
                "SPAN",
                (0, group_start),
                (0, group_end),
            ))
            commands.append((
                "SPAN",
                (1, group_start),
                (1, group_end),
            ))

    commands.append((
        "VALIGN",
        (0, 1),
        (1, -1),
        "MIDDLE",
    ))

    table.setStyle(
        TableStyle(commands)
    )

    # ------------------------------------------------------------
    # DOW PDF story container.
    # Preserve the report title and teacher name above the table.
    # DOW monthly PDF only; database and other PDFs remain unchanged.
    # ------------------------------------------------------------
    story.append(table)

    # ============================================================
    # 13. SIGNATURES
    # ============================================================

    # Reuse the teacher name already resolved from DOWPlan.teacher_name
    # with linked User fallback near the beginning of this PDF view.
    # Do not overwrite it with a non-existent model field.
    teacher_name = clean(teacher_name)

    # ------------------------------------------------------------
    # DOW PDF signature style.
    # PDF rendering only.
    # Does NOT modify DOW database values.
    # ------------------------------------------------------------
    signature_style = ParagraphStyle(
        "DOWPDFSignature",
        parent=cell_style,
        fontName=dow_monthly_font,
        alignment=TA_LEFT,
        fontSize=8,
        leading=10,
        spaceBefore=2,
        spaceAfter=2,
    )

    # ------------------------------------------------------------
    # DOW coordinator MUST come from DOWPlan DB field.
    # Do not use responsible_people.
    # ------------------------------------------------------------
    coordinator_name = clean(
        getattr(plan, "dow_coordinator_name", "")
        or ""
    )

    signature_data = [
        [
            Paragraph(
                esc(labels["teacher_name"])
                + ": "
                + (
                    '<font name="Helvetica">'
                    + esc(teacher_name or "-")
                    + '</font>'
                    if language == "am"
                    else esc(teacher_name or "-")
                ),
                signature_style,
            ),
            Paragraph(
                esc(labels["coordinator"])
                + ": "
                + (
                    '<font name="Helvetica">'
                    + esc(coordinator_name or "-")
                    + '</font>'
                    if language == "am"
                    else esc(coordinator_name or "-")
                ),
                signature_style,
            ),
        ],
        [
            Paragraph(
                esc(labels["signature"]) + ": __________________________",
                signature_style,
            ),
            Paragraph(
                esc(labels["signature"]) + ": __________________________",
                signature_style,
            ),
        ],
        [
            Paragraph(
                esc(labels["day"]) + ": __________________________",
                signature_style,
            ),
            Paragraph(
                esc(labels["day"]) + ": __________________________",
                signature_style,
            ),
        ],
    ]

    signature_table = Table(
        signature_data,
        colWidths=[
            132 * mm,
            132 * mm,
        ],
        hAlign="CENTER",
    )

    signature_table.setStyle(
        TableStyle([
            (
                "VALIGN",
                (0, 0),
                (-1, -1),
                "TOP",
            ),
            (
                "LEFTPADDING",
                (0, 0),
                (-1, -1),
                1,
            ),
            (
                "RIGHTPADDING",
                (0, 0),
                (-1, -1),
                1,
            ),
            (
                "TOPPADDING",
                (0, 0),
                (-1, -1),
                1,
            ),
            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, -1),
                1,
            ),
        ])
    )

    story.append(
        Spacer(1, 7 * mm)
    )

    story.append(signature_table)

    # ============================================================
    # 14. BUILD
    # ============================================================
    doc.build(story)

    buffer.seek(0)

    safe_month = (
        month_label
        .replace("/", "-")
        .replace("\\", "-")
        .replace(" ", "_")
    )

    return FileResponse(
        buffer,
        as_attachment=True,
        filename=(
            f"Gabaasa_Raawwii_DOW_"
            f"{safe_month}.pdf"
        ),
        content_type="application/pdf",
    )
@role_required("TEACHER", "ADMIN")
def dow_delete(request, pk):
    plan=get_object_or_404(DOWPlan,id=pk,teacher=request.user)
    if request.method=="POST": plan.delete(); messages.success(request,"DOW plan deleted.")
    return redirect("professional-home")


@login_required
def monthly_work_delete(request, pk):
    report=get_object_or_404(TeacherMonthlyWork,id=pk,teacher=request.user)
    if request.method=="POST": report.delete(); messages.success(request,"Monthly work report deleted.")
    return redirect("monthly-work")


@login_required
def teacher_assistant_page(request):
    if not (request.user.is_superuser or getattr(request.user,"role","") in ("ADMIN","TEACHER")): raise PermissionDenied
    teachers=Teacher.objects.select_related("user").order_by("user__first_name","user__last_name")
    assistants=TeacherAssistant.objects.select_related("teacher").all().order_by("teacher__first_name")
    if request.method=="POST":
        teacher=get_object_or_404(Teacher.objects.select_related("user"),id=request.POST.get("teacher"))
        TeacherAssistant.objects.update_or_create(teacher=teacher.user,defaults={"qualification":request.POST.get("qualification","").strip(),"specialization":request.POST.get("specialization","").strip(),"phone":request.POST.get("phone","").strip()})
        messages.success(request,"Teacher Assistant information saved."); return redirect("teacher-assistant-page")
    return render(request,"professional/teacher_assistant.html",{"teachers":teachers,"assistants":assistants})


@login_required
def teacher_assistant_delete(request, pk):
    if not (request.user.is_superuser or getattr(request.user,"role","")=="ADMIN"): raise PermissionDenied
    obj=get_object_or_404(TeacherAssistant,id=pk)
    if request.method=="POST": obj.delete(); messages.success(request,"Teacher Assistant record deleted.")
    return redirect("teacher-assistant-page")


@login_required
def annual_lesson_plan_delete(request, pk):
    plan = get_object_or_404(AnnualLessonPlan, id=pk, teacher=request.user)
    if request.method == "POST":
        plan.delete()
        messages.success(request, "Annual lesson plan deleted.")
    return redirect("professional-home")


# ============================================================
# SOURCE DATA MANAGEMENT
# Academic Calendar / Textbook / Teacher Guide
# ============================================================

@login_required
def academic_calendar_create(request):
    user = _teacher(request)

    if request.method == "POST":
        AcademicCalendar.objects.create(
            academic_year=request.POST.get("academic_year", "").strip(),
            semester=request.POST.get("semester", "I").strip(),
            month=request.POST.get("month", "").strip(),
            week=request.POST.get("week", "").strip(),
            start_date=parse_date(request.POST.get("start_date", "")),
            end_date=parse_date(request.POST.get("end_date", "")),
            title=request.POST.get("title", "").strip(),
            description=request.POST.get("description", "").strip(),
            teaching_days=int(request.POST.get("teaching_days") or 0),
            teaching_periods=int(request.POST.get("teaching_periods") or 0),
        )

        messages.success(
            request,
            "Academic Calendar saved successfully.",
        )

        return redirect("annual-lesson-plan-create")

    return render(
        request,
        "professional/academic_calendar_form.html",
    )


@login_required
def textbook_create(request):
    user = _teacher(request)

    subjects = Subject.objects.all().order_by("name")

    if request.method == "POST":
        # ------------------------------------------------------
        # ANNUAL POST ENTRY DIAGNOSTIC
        # ------------------------------------------------------
        # Annual only. This does NOT affect Weekly/Daily.
        print(
            "[ANNUAL POST ENTERED]",
            "subject=", request.POST.get("subject", ""),
            "classroom=", request.POST.get("classroom", ""),
            "academic_year=", request.POST.get("academic_year", ""),
            "periods_year=", request.POST.get("periods_year", ""),
            "periods_week=", request.POST.get("periods_week", ""),
            "textbook_file=", getattr(
                request.FILES.get("textbook_file"),
                "name",
                "",
            ),
            "teacher_guide_file=", getattr(
                request.FILES.get("teacher_guide_file"),
                "name",
                "",
            ),
            "save_plan=", bool(request.POST.get("save_plan")),
            "generate_ai=", bool(request.POST.get("generate_ai")),
            flush=True,
        )

        subject = get_object_or_404(
            Subject,
            id=request.POST.get("subject"),
        )

        Textbook.objects.create(
            subject=subject,
            grade=request.POST.get("grade", "").strip(),
            title=request.POST.get("title", "").strip(),
            authors=request.POST.get("authors", "").strip(),
            edition=request.POST.get("edition", "").strip(),
            academic_year=request.POST.get("academic_year", "").strip(),
            unit=request.POST.get("unit", "").strip(),
            chapter=request.POST.get("chapter", "").strip(),
            content=request.POST.get("content", "").strip(),
            page_range=request.POST.get("page_range", "").strip(),
            notes=request.POST.get("notes", "").strip(),
        )

        messages.success(
            request,
            "Textbook information saved successfully.",
        )

        return redirect("annual-lesson-plan-create")

    return render(
        request,
        "professional/textbook_form.html",
        {
            "subjects": subjects,
        },
    )


@login_required
def teacher_guide_create(request):
    user = _teacher(request)

    subjects = Subject.objects.all().order_by("name")

    if request.method == "POST":
        subject = get_object_or_404(
            Subject,
            id=request.POST.get("subject"),
        )

        TeacherGuide.objects.create(
            subject=subject,
            grade=request.POST.get("grade", "").strip(),
            academic_year=request.POST.get("academic_year", "").strip(),
            title=request.POST.get("title", "").strip(),
            unit=request.POST.get("unit", "").strip(),
            topic=request.POST.get("topic", "").strip(),
            guidance=request.POST.get("guidance", "").strip(),
            competencies=request.POST.get("competencies", "").strip(),
            suggested_methods=request.POST.get(
                "suggested_methods",
                "",
            ).strip(),
            suggested_aids=request.POST.get(
                "suggested_aids",
                "",
            ).strip(),
            assessment_guidance=request.POST.get(
                "assessment_guidance",
                "",
            ).strip(),
            notes=request.POST.get("notes", "").strip(),
        )

        messages.success(
            request,
            "Teacher Guide information saved successfully.",
        )

        return redirect("annual-lesson-plan-create")

    return render(
        request,
        "professional/teacher_guide_form.html",
        {
            "subjects": subjects,
        },
    )



# ============================================================
# FINAL ANNUAL SOURCE ENGINE
# ============================================================

def _annual_clean(value):
    if value is None:
        return ""
    value = str(value)
    value = value.replace("\xa0", " ")
    value = value.replace("\r", " ").replace("\n", " ")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _annual_has_field(obj, field_name):
    try:
        model = obj if hasattr(obj, "_meta") else obj.__class__
        return any(
            getattr(f, "name", None) == field_name
            for f in model._meta.get_fields()
        )
    except Exception:
        return False


def _annual_lines(text):
    """
    IMPORTANT:
    Preserve real PDF/text line boundaries.

    Do NOT call _annual_clean() on the complete text because that
    removes newlines and makes Unit/Subtopic/Period/Calendar parsing
    impossible.
    """
    text = str(text or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    result = []

    for raw_line in text.split("\n"):
        line = raw_line.replace("\xa0", " ")
        line = re.sub(r"[ \t]+", " ", line)
        line = line.strip()

        if line:
            result.append(line)

    return result


def _annual_page_range(text):
    m = re.search(
        r"\b(\d{1,4})\s*(?:-|–|—|to)\s*(\d{1,4})\b",
        str(text or ""),
        re.I,
    )
    if not m:
        return ""
    return f"{m.group(1)}-{m.group(2)}"


def _annual_unit(line):
    m = re.search(
        r"\bUNIT\s*[-:]?\s*(\d+)\b\s*(.*)$",
        str(line or ""),
        re.I,
    )
    if not m:
        return ""

    number = m.group(1)
    topic = _annual_clean(m.group(2))
    topic = re.sub(r"^[.\-:–—]+\s*", "", topic)

    return f"Unit {number}: {topic}" if topic else f"Unit {number}"


def _annual_subtopic(line):
    m = re.match(
        r"^\s*(\d+(?:\.\d+)+)\s*\.?\s*(.*)$",
        str(line or ""),
    )

    if not m:
        return ""

    code = m.group(1)
    name = _annual_clean(m.group(2))

    if not name:
        return ""

    return f"{code}. {name}"


def _annual_extract_text(uploaded_file, label=""):
    """
    ANNUAL ONLY.
    Extract text directly from an uploaded Annual PDF without creating an
    AnnualLessonPlan database object. This keeps the Annual parser independent
    from Subject/ClassRoom foreign-key requirements.
    """
    if not uploaded_file:
        return ""

    import os
    import subprocess
    import tempfile

    path = None
    try:
        path = getattr(uploaded_file, "path", None)

        if not path:
            suffix = os.path.splitext(getattr(uploaded_file, "name", "") or "")[1]
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                for chunk in uploaded_file.chunks():
                    tmp.write(chunk)
                path = tmp.name

        ext = os.path.splitext(path)[1].lower()

        if ext == ".pdf":
            try:
                result = subprocess.run(
                    ["pdftotext", "-layout", path, "-"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                    timeout=120,
                )
                extracted = (result.stdout or "").strip()
                if extracted:
                    print(
                        "[ANNUAL TEXTBOOK] pdftotext extracted",
                        len(extracted),
                        "characters",
                    )
                    return extracted
            except Exception as exc:
                print("[ANNUAL TEXTBOOK PDF EXTRACTION ERROR]", repr(exc))

        try:
            from professional.pdf_formats import _extract_pdf_text
            extracted = _extract_pdf_text(path) or ""
            if extracted:
                print(
                    "[ANNUAL TEXTBOOK] fallback PDF extraction",
                    len(extracted),
                    "characters",
                )
                return str(extracted).strip()
        except Exception as exc:
            print("[ANNUAL TEXTBOOK FALLBACK EXTRACTION ERROR]", repr(exc))

        return ""
    except Exception as exc:
        print("[ANNUAL TEXTBOOK EXTRACT ERROR]", repr(exc))
        return ""
    finally:
        try:
            if path and not getattr(uploaded_file, "path", None):
                os.unlink(path)
        except Exception:
            pass

def _annual_extract_uploaded_file(uploaded_file, user, subject, classroom):
    if not uploaded_file:
        return ""

    temp = None

    try:
        temp = AnnualLessonPlan(
            teacher=user,
            subject=subject,
            classroom=classroom,
            material_file=uploaded_file,
        )

        temp.save()

        text = extract_material_text(temp) or ""
        text = str(text).strip()

        return text

    except Exception as exc:
        print(
            "[ANNUAL UPLOAD EXTRACTION ERROR]",
            repr(exc),
        )
        return ""

    finally:
        try:
            if temp and getattr(temp, "pk", None):
                temp.delete()
        except Exception:
            pass

# ------------------------------------------------------------
# TEXTBOOK PARSER
# ------------------------------------------------------------




def _annual_parse_textbook(text, source_path=None):
    """
    ANNUAL ONLY.

    Extract Unit / Unit Content / Subtopic / Page from the
    textbook Table of Contents only.

    Important:
      - Subject independent.
      - Grade independent.
      - No Mathematics hard-code.
      - No textbook-body parsing.
      - Unit headings may be split across lines.
      - Topic codes may occur after OCR noise.
      - Topic titles may wrap onto the following line.
      - Printed TOC page number is preserved.
    """

    text = str(text or "")
    if not text.strip():
        print("[ANNUAL TOC PARSER] empty source")
        return []

    lines = text.splitlines()

    def clean(x):
        x = str(x or "")
        x = x.replace("\u00a0", " ")
        x = x.replace("\ufeff", "")
        x = re.sub(r"\s+", " ", x)
        return x.strip()

    def title_clean(x):
        x = clean(x)
        x = re.sub(r"\.{2,}", " ", x)
        x = re.sub(r"\s+", " ", x)
        return x.strip(" .:-–—")

    # ------------------------------------------------------------
    # Locate the FIRST real textbook Contents section.
    # Then stop at "Main Contents", which is where the textbook
    # body begins in the supplied PDF.
    # ------------------------------------------------------------
    contents_idx = None

    for i, raw in enumerate(lines):
        line = clean(raw)
        if re.fullmatch(
            r"(?:Table of )?Contents",
            line,
            re.IGNORECASE,
        ):
            contents_idx = i
            break

    if contents_idx is None:
        print("[ANNUAL TOC PARSER] Contents heading not found")
        return []

    toc_end = len(lines)

    for i in range(contents_idx + 1, len(lines)):
        line = clean(lines[i])
        if re.fullmatch(r"Main Contents", line, re.IGNORECASE):
            toc_end = i
            break

    toc_lines = lines[contents_idx + 1:toc_end]

    # ------------------------------------------------------------
    # Generic patterns.
    # ------------------------------------------------------------
    unit_re = re.compile(
        r"\bUnit\s*[-–—]?\s*(\d+)\b",
        re.IGNORECASE,
    )

    topic_re = re.compile(
        r"(?<![\d.])(\d+\.\d+(?:\.\d+)*)\s+(.+?)"
        r"(?:\.{2,}\s*|\s+)(\d+)\s*$"
    )

    topic_code_only_re = re.compile(
        r"(?<![\d.])(\d+\.\d+(?:\.\d+)*)\s+(.+)$"
    )

    page_end_re = re.compile(r"(\d+)\s*$")

    rows = []
    seen_codes = set()

    current_unit_no = None
    current_unit_title = ""

    pending_code = None
    pending_title = ""

    # ------------------------------------------------------------
    # Helper: extract Unit title from a Unit line.
    #
    # Examples:
    #   Unit 1 The Number System.................... 1
    #   Unit 3 Further on Sets                         105
    #   Unit 5 Geometry and Measurement ... 175
    # ------------------------------------------------------------
    def parse_unit_line(line):
        m = unit_re.search(line)
        if not m:
            return None, ""

        unit_no = int(m.group(1))

        rest = line[m.end():].strip()

        # Remove an eventual first page number at the end.
        rest = re.sub(r"\s*(?:\.{2,}\s*)?\d+\s*$", "", rest)

        # Remove accidental OCR punctuation.
        rest = title_clean(rest)

        # A Unit line should not itself contain a subtopic code.
        rest = re.sub(
            r"\b\d+\.\d+(?:\.\d+)*\b.*$",
            "",
            rest,
        ).strip()

        return unit_no, title_clean(rest)

    # ------------------------------------------------------------
    # Helper: add a complete topic row.
    # ------------------------------------------------------------
    def add_topic(code, title, page):
        nonlocal current_unit_no, current_unit_title

        if not current_unit_no:
            return

        code = clean(code)
        title = title_clean(title)
        page = clean(page)

        if not re.fullmatch(r"\d+\.\d+(?:\.\d+)*", code):
            return

        try:
            code_unit = int(code.split(".", 1)[0])
        except Exception:
            return

        # Topic must belong to current Unit.
        if code_unit != current_unit_no:
            return

        # We only want section/subtopic entries such as 1.1, 2.4, 7.3.
        # Deeper body/activity numbering is not expected in the TOC.
        if code.count(".") != 1:
            return

        if not title or not page:
            return

        if code in seen_codes:
            return

        rows.append({
            "semester": "",
            "month": "",
            "week": "",
            "date": "",
            "unit": f"Unit {current_unit_no}",
            "unit_content": current_unit_title,
            "subtopic": title,
            "page": page,
            "period": "",
            "specific_objective": "",
            "teaching_method": "",
            "teaching_aid": "",
            "evaluation": "",
            "_curriculum_code": code,
            "_source": "TEXTBOOK_TOC",
        })

        seen_codes.add(code)

    # ------------------------------------------------------------
    # Parse the TOC ONLY.
    # ------------------------------------------------------------
    for raw in toc_lines:
        line = clean(raw)

        if not line:
            continue

        # Ignore repeated Contents heading.
        if re.fullmatch(
            r"(?:Table of )?Contents",
            line,
            re.IGNORECASE,
        ):
            continue

        # --------------------------------------------------------
        # Unit heading.
        # --------------------------------------------------------
        if unit_re.search(line):
            unit_no, unit_title = parse_unit_line(line)

            if unit_no is not None:
                current_unit_no = unit_no

                if unit_title:
                    current_unit_title = unit_title

                pending_code = None
                pending_title = ""
                continue

        # --------------------------------------------------------
        # If a Unit title was separated from Unit number:
        #
        # Unit 1
        # The Number System.................... 1
        #
        # Accept the first non-topic line with a page.
        # --------------------------------------------------------
        if current_unit_no is not None and not pending_code:
            if not re.search(
                r"(?<![\d.])\d+\.\d+(?:\.\d+)*\b",
                line,
            ):
                pm = page_end_re.search(line)

                if pm:
                    candidate = title_clean(
                        line[:pm.start()]
                    )

                    if candidate:
                        # Only replace Unit Content if we do not
                        # already have one from the Unit line.
                        if not current_unit_title:
                            current_unit_title = candidate
                            continue

        # --------------------------------------------------------
        # IMPORTANT:
        # Search for topic code ANYWHERE in the line.
        #
        # This handles:
        #   Babylonian ... 1.2 The real number system ... 13
        #   U 3.1 Ways to describe sets ... 106
        # --------------------------------------------------------
        tm = topic_re.search(line)

        if tm and current_unit_no is not None:
            code = tm.group(1)
            topic_title = tm.group(2)
            page = tm.group(3)

            add_topic(code, topic_title, page)

            pending_code = None
            pending_title = ""
            continue

        # --------------------------------------------------------
        # Topic may wrap to another line:
        #
        # 2.1 Equations involving exponents and
        #     radicals .................................. 64
        #
        # 7.3 Addition and subtraction of vectors and
        #     multiplication of a vector by a scalar ... 299
        # --------------------------------------------------------
        if current_unit_no is not None:
            cm = topic_code_only_re.search(line)

            if cm:
                code = cm.group(1)

                try:
                    code_unit = int(code.split(".", 1)[0])
                except Exception:
                    code_unit = -1

                if (
                    code_unit == current_unit_no
                    and code.count(".") == 1
                ):
                    pending_code = code
                    pending_title = cm.group(2).strip()
                    continue

        # --------------------------------------------------------
        # Continue pending topic.
        # --------------------------------------------------------
        if pending_code:
            pm = page_end_re.search(line)

            if pm:
                page = pm.group(1)
                continuation = title_clean(
                    line[:pm.start()]
                )

                full_title = title_clean(
                    f"{pending_title} {continuation}"
                )

                add_topic(
                    pending_code,
                    full_title,
                    page,
                )

                pending_code = None
                pending_title = ""
                continue

            # Continue title if page has not arrived yet.
            if not re.search(
                r"(?<![\d.])\d+\.\d+(?:\.\d+)*\b",
                line,
            ):
                extra = title_clean(line)
                if extra:
                    pending_title = (
                        f"{pending_title} {extra}"
                    ).strip()

    # ------------------------------------------------------------
    # Final validation.
    # ------------------------------------------------------------
    final_rows = []

    for row in rows:
        code = clean(row.get("_curriculum_code"))
        unit = clean(row.get("unit"))
        unit_content = clean(row.get("unit_content"))
        subtopic = clean(row.get("subtopic"))
        page = clean(row.get("page"))

        if not re.fullmatch(
            r"\d+\.\d+",
            code,
        ):
            continue

        unit_no = code.split(".", 1)[0]

        if unit != f"Unit {unit_no}":
            continue

        if not unit_content:
            continue

        if not subtopic:
            continue

        if not re.fullmatch(r"\d+", page):
            continue

        final_rows.append(row)

    rows = final_rows

    print(
        "[ANNUAL TOC PARSER] rows=",
        len(rows),
        "units=",
        len({
            r.get("unit")
            for r in rows
        }),
    )

    return rows


def _annual_pedagogy_rows(rows, subject_name, grade):
    """
    Annual only.

    Protects all curriculum/source fields.
    AI may generate pedagogy only.
    No generic fallback is fabricated when AI is unavailable.
    """

    if not rows:
        return rows

    protected = [
        "semester",
        "month",
        "week",
        "date",
        "unit",
        "unit_content",
        "subtopic",
        "page",
        "period",
    ]

    try:
        from .pdf_formats import enrich_rows_with_ai

        generated = enrich_rows_with_ai(
            rows,
            subject=subject_name,
            grade=grade or "",
        )

        if generated:
            for old_row, new_row in zip(rows, generated):
                for key in protected:
                    new_row[key] = old_row.get(key, "")
            return generated

    except Exception as exc:
        print(
            "[ANNUAL PEDAGOGY AI ERROR]",
            repr(exc),
        )

    # IMPORTANT:
    # Do NOT fabricate annual pedagogical content.
    # Keep source values and blanks exactly as they are.
    for row in rows:
        for field in (
            "specific_objective",
            "teaching_method",
            "teaching_aid",
            "evaluation",
        ):
            row[field] = row.get(field) or ""

    return rows


def _annual_pdf_table(rows, styles):
    """
    Annual Lesson Plan PDF table only.
    Keeps all 13 columns readable in landscape A4.
    Does not affect Daily/Weekly Lesson Plan.
    """

    headers = [
        "Sem.",
        "Month",
        "Week",
        "Date",
        "Units",
        "Unit Content",
        "Subtopic",
        "Period",
        "Specific Objective",
        "Page",
        "Teaching Method",
        "Teaching Aid",
        "Evaluation",
    ]

    data = [headers]

    for row in rows:
        data.append([
            _pdf_paragraph(row.get("semester", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("month", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("week", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("date", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("unit", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("unit_content", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("subtopic", ""), styles["BodyText"]),
            _pdf_paragraph(row.get("period", ""), styles["BodyText"]),
            _pdf_paragraph(
                row.get("specific_objective", ""),
                styles["BodyText"],
            ),
            _pdf_paragraph(row.get("page", ""), styles["BodyText"]),
            _pdf_paragraph(
                row.get("teaching_method", ""),
                styles["BodyText"],
            ),
            _pdf_paragraph(
                row.get("teaching_aid", ""),
                styles["BodyText"],
            ),
            _pdf_paragraph(
                row.get("evaluation", ""),
                styles["BodyText"],
            ),
        ])

    # A4 landscape usable width ≈ 770 pt.
    col_widths = [
        28,   # Sem
        45,   # Month
        30,   # Week
        58,   # Date
        45,   # Units
        75,   # Unit Content
        90,   # Subtopic
        35,   # Period
        130,  # Specific Objective
        35,   # Page
        65,   # Teaching Method
        60,   # Teaching Aid
        75,   # Evaluation
    ]

    table = LongTable(
        data,
        colWidths=col_widths,
        repeatRows=1,
        splitByRow=1,
        hAlign="LEFT",
    )

    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.45, colors.grey),

        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),

        ("TEXTCOLOR", (0, 0), (-1, 0), colors.black),

        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 6.5),

        ("FONTSIZE", (0, 1), (-1, -1), 6.2),

        ("LEADING", (0, 0), (-1, -1), 7.5),

        ("VALIGN", (0, 0), (-1, -1), "TOP"),

        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 0), (2, -1), "CENTER"),
        ("ALIGN", (3, 0), (3, -1), "CENTER"),
        ("ALIGN", (7, 0), (7, -1), "CENTER"),
        ("ALIGN", (9, 0), (9, -1), "CENTER"),

        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),

        ("WORDWRAP", (0, 0), (-1, -1), "LTR"),
    ]))

    return table
def _annual_online_school_calendar(
    periods_year="",
    periods_week="",
    semester1_start="",
    semester1_end="",
    semester2_start="",
    semester2_end="",
):
    """
    ANNUAL ONLY.

    Calendar authority:
        Semester / Month / Week / Date

    Date input:
        The Annual form may display Ethiopian Calendar dates,
        but the hidden submitted values are Gregorian YYYY-MM-DD.

    Output month names:
        September, October, November, December,
        January, February, March, April, May, June,
        July, August, September.

    Week:
        Counts actual teaching weeks only.
        Saturday/Sunday are excluded.
        Known national holiday dates are excluded.

    IMPORTANT:
        This function does NOT invent curriculum periods.
        Teacher Guide remains authoritative for Period.
    """

    from datetime import datetime, timedelta
    import re

    def clean(v):
        return str(v or "").strip()

    def parse_date(v):
        v = clean(v)
        if not v:
            return None

        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(v, fmt).date()
            except Exception:
                pass

        return None

    def month_name(d):
        return d.strftime("%B")

    # ------------------------------------------------------------
    # National Ethiopian-calendar holidays commonly affecting
    # school teaching days.
    #
    # Dates are represented in Gregorian because the submitted
    # semester boundaries are converted to Gregorian internally.
    # ------------------------------------------------------------

    holidays = set()

    try:
        import requests
        from bs4 import BeautifulSoup

        url = "https://temari.et/tools/school-calendar"
        response = requests.get(
            url,
            timeout=12,
            headers={
                "User-Agent": "Mozilla/5.0"
            },
        )

        if response.ok:
            text = BeautifulSoup(
                response.text,
                "html.parser",
            ).get_text(" ", strip=True)

            # Gregorian dates appearing on the calendar page.
            for item in re.findall(
                r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b",
                text,
            ):
                try:
                    y, mo, d = map(int, item)
                    holidays.add(
                        datetime(y, mo, d).date()
                    )
                except Exception:
                    pass

    except Exception as exc:
        print(
            "[ANNUAL CALENDAR ONLINE WARNING]",
            repr(exc),
        )

    # ------------------------------------------------------------
    # Semester boundaries.
    # ------------------------------------------------------------

    sem1_start = parse_date(semester1_start)
    sem1_end = parse_date(semester1_end)
    sem2_start = parse_date(semester2_start)
    sem2_end = parse_date(semester2_end)

    # Do not silently invent semester boundaries.
    if not sem1_start or not sem1_end:
        print("[ANNUAL CALENDAR] Semester I dates missing")
        return []

    if not sem2_start or not sem2_end:
        print("[ANNUAL CALENDAR] Semester II dates missing")
        return []

    if sem1_end < sem1_start:
        raise ValueError(
            "Semester I end date cannot be before start date."
        )

    if sem2_end < sem2_start:
        raise ValueError(
            "Semester II end date cannot be before start date."
        )

    # ------------------------------------------------------------
    # Build actual teaching weeks.
    # A week is created from teaching days only.
    # Week numbering continues through the academic year.
    # ------------------------------------------------------------

    result = []
    week_no = 0

    def build_semester(start_date, end_date, semester_name):
        nonlocal week_no

        current = start_date
        current_teaching_days = []

        while current <= end_date:
            weekday = current.weekday()

            # Monday-Friday only.
            is_weekday = weekday < 5
            is_holiday = current in holidays

            if is_weekday and not is_holiday:
                current_teaching_days.append(current)

            # Sunday closes the natural calendar week.
            if weekday == 6:
                if current_teaching_days:
                    week_no += 1

                    first_day = current_teaching_days[0]
                    last_day = current_teaching_days[-1]

                    result.append({
                        "semester": semester_name,
                        "month": month_name(first_day),
                        "week": f"Week {week_no}",
                        "date": (
                            f"{first_day.strftime('%d/%m/%Y')}"
                            f" - "
                            f"{last_day.strftime('%d/%m/%Y')}"
                        ),
                        "start_date": first_day.isoformat(),
                        "end_date": last_day.isoformat(),
                        "teaching_days": len(
                            current_teaching_days
                        ),
                        "period_capacity": (
                            len(current_teaching_days)
                            * (
                                int(float(periods_week))
                                if clean(periods_week)
                                else 0
                            )
                        ),
                    })

                current_teaching_days = []

            current += timedelta(days=1)

        # Semester may finish before Sunday.
        if current_teaching_days:
            week_no += 1

            first_day = current_teaching_days[0]
            last_day = current_teaching_days[-1]

            result.append({
                "semester": semester_name,
                "month": month_name(first_day),
                "week": f"Week {week_no}",
                "date": (
                    f"{first_day.strftime('%d/%m/%Y')}"
                    f" - "
                    f"{last_day.strftime('%d/%m/%Y')}"
                ),
                "start_date": first_day.isoformat(),
                "end_date": last_day.isoformat(),
                "teaching_days": len(
                    current_teaching_days
                ),
                "period_capacity": (
                    len(current_teaching_days)
                    * (
                        int(float(periods_week))
                        if clean(periods_week)
                        else 0
                    )
                ),
            })

    build_semester(
        sem1_start,
        sem1_end,
        "Semester One",
    )

    build_semester(
        sem2_start,
        sem2_end,
        "Semester Two",
    )

    # ------------------------------------------------------------
    # Semester period capacity.
    #
    # This is informational/calendar capacity.
    # It does NOT replace Teacher Guide periods.
    # ------------------------------------------------------------

    try:
        annual_periods = int(float(clean(periods_year)))
    except Exception:
        annual_periods = 0

    if annual_periods > 0:
        sem1_rows = [
            x for x in result
            if x["semester"] == "Semester One"
        ]

        sem2_rows = [
            x for x in result
            if x["semester"] == "Semester Two"
        ]

        sem1_capacity = sum(
            x.get("teaching_days", 0)
            for x in sem1_rows
        )

        sem2_capacity = sum(
            x.get("teaching_days", 0)
            for x in sem2_rows
        )

        total_capacity = sem1_capacity + sem2_capacity

        if total_capacity > 0:
            sem1_period_total = round(
                annual_periods
                * sem1_capacity
                / total_capacity
            )

            sem2_period_total = (
                annual_periods
                - sem1_period_total
            )
        else:
            sem1_period_total = 0
            sem2_period_total = annual_periods

        for row in sem1_rows:
            row["semester_period_total"] = sem1_period_total

        for row in sem2_rows:
            row["semester_period_total"] = sem2_period_total

    print(
        "[ANNUAL ETHIOPIAN CALENDAR]",
        "weeks=",
        len(result),
        "semester_I=",
        sum(
            1 for x in result
            if x["semester"] == "Semester One"
        ),
        "semester_II=",
        sum(
            1 for x in result
            if x["semester"] == "Semester Two"
        ),
    )

    return result

def _annual_universal_match_period(text, target):
    """
    Find Teacher Guide period using title/subtopic matching,
    never by hardcoded Unit number.
    """
    if not text or not target:
        return ""

    target_norm = _annual_universal_norm(target)

    if not target_norm:
        return ""

    lines = [str(x).strip() for x in str(text).splitlines() if str(x).strip()]

    best = ""
    best_score = 0

    for i, line in enumerate(lines):
        m = re.search(
            r"(?:periods?|period)\s*(?:allotted|allocated)?\s*[:\-]?\s*(\d+)",
            line,
            re.I
        )
        if not m:
            continue

        try:
            period = int(m.group(1))
        except Exception:
            continue

        if period <= 0:
            continue

        # Search a small source window before the period declaration.
        window = " ".join(lines[max(0, i - 8):i])
        norm_window = _annual_universal_norm(window)

        if target_norm == norm_window:
            return str(period)

        target_words = set(target_norm.split())
        window_words = set(norm_window.split())

        if not target_words:
            continue

        overlap = len(target_words & window_words)
        score = overlap / max(1, len(target_words))

        if score > best_score:
            best_score = score
            best = str(period)

    return best if best_score >= 0.55 else ""


# ============================================================
# END UNIVERSAL ANNUAL SOURCE RECOVERY
# ============================================================

def _annual_universal_norm(value):
    """Normalize curriculum titles for cross-edition matching."""
    value = str(value or "").casefold()
    value = re.sub(r"[^a-z0-9\u1200-\u137f]+", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()

def _annual_universal_source_recovery(text, source_path=None):
    """
    Subject-independent recovery parser.

    Authority:
      Textbook/source:
        Unit
        Unit Content
        Subtopic
        Page

    This parser intentionally does not hardcode:
      - subject
      - grade
      - number of units
      - academic year
      - dates
      - periods
    """
    if not text:
        return []

    rows = []

    def clean(x):
        x = str(x or "")
        x = re.sub(r"\s+", " ", x)
        return x.strip(" \t|:-")

    def page_number(x):
        m = re.search(r"\b(\d{1,4})\b", str(x or ""))
        return m.group(1) if m else ""

    current_unit = ""
    current_content = ""

    lines = str(text).splitlines()

    # Unit patterns:
    # Unit 1 Title
    # UNIT 1: Title
    # Unit One Title is deliberately left to source parser.
    unit_re = re.compile(
        r"^\s*unit\s+(\d+)\s*[:.\-]?\s*(.+?)\s*$",
        re.I
    )

    # Curriculum codes:
    # 1.1
    # 1.2
    # 2.1.1
    # 10.3
    topic_re = re.compile(
        r"^\s*(\d+(?:\.\d+){1,5})\s*[\.\-:]?\s+(.+?)\s*$"
    )

    page_re = re.compile(
        r"(?:page|p\.?)\s*[:.]?\s*(\d{1,4})\b",
        re.I
    )

    for raw in lines:
        line = clean(raw)
        if not line:
            continue

        # Ignore obvious page headers/footers.
        if re.fullmatch(r"(contents|table of contents|chapter contents)", line, re.I):
            continue

        um = unit_re.match(line)
        if um:
            current_unit = "Unit " + um.group(1)
            current_content = clean(um.group(2))
            continue

        tm = topic_re.match(line)
        if not tm:
            continue

        code = tm.group(1)
        title = clean(tm.group(2))

        # Reject lines that are clearly not curriculum topics.
        if len(title) < 3:
            continue

        low = title.casefold()

        if low in {
            "page", "pages", "period", "periods",
            "learning outcomes", "activities"
        }:
            continue

        # Page can be present on the same TOC line.
        pm = page_re.search(title)
        page = pm.group(1) if pm else ""

        if pm:
            title = clean(title[:pm.start()])

        # Some TOCs put the page as a final number.
        if not page:
            mm = re.search(r"\s+(\d{1,4})\s*$", title)
            if mm:
                candidate = int(mm.group(1))
                if 1 <= candidate <= 9999:
                    page = str(candidate)
                    title = clean(title[:mm.start()])

        # Determine unit from curriculum code dynamically.
        unit_no = code.split(".")[0]
        derived_unit = "Unit " + unit_no

        if current_unit:
            # Code-derived unit is preferred because different source
            # editions may renumber units.
            unit = derived_unit
        else:
            unit = derived_unit

        # Unit content remains source-derived.
        content = current_content

        rows.append({
            "code": code,
            "unit": unit,
            "unit_content": content,
            "subtopic": title,
            "unit_content": main_topic,
            "page_interval": page,
            "page": page,
        })

    # Deduplicate while preserving source order.
    out = []
    seen = set()

    for r in rows:
        key = (
            str(r.get("code", "")).casefold(),
            str(r.get("subtopic", "")).casefold(),
            str(r.get("page", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(r)

    return out

def _clean(value):
    """Safely normalize text used by the annual lesson-plan generator/PDF."""
    if value is None:
        return ""
    value = str(value)
    value = value.replace("\u00a0", " ")
    value = re.sub(r"[ 	]+", " ", value)
    value = re.sub(r"\n[ 	]+", "\n", value)
    return value.strip(" \t\r\n")

# ============================================================
# UNIVERSAL ANNUAL SOURCE RECOVERY
# ============================================================

@role_required("TEACHER", "ADMIN")
def annual_lesson_plan_create(request):
    """
    ANNUAL LESSON PLAN
    Manual curriculum source + AI pedagogy.

    Teacher enters:
        Unit
        Main Topic
        Subtopic
        Page Interval of Subtopic
        Period

    AI generates ONLY:
        specific_objective
        teaching_method
        teaching_aid
        evaluation

    Weekly/Daily lesson-plan code is untouched.
    """

    user = _teacher(request)

    is_admin = (
        request.user.is_superuser
        or getattr(request.user, "role", None) == "ADMIN"
    )

    if is_admin:
        subjects = Subject.objects.all().order_by("name")
        classrooms = ClassRoom.objects.all().order_by("grade", "name")
    else:
        teacher_profile = Teacher.objects.filter(
            user=request.user,
            is_active=True,
        ).first()

        if teacher_profile is None:
            raise PermissionDenied(
                "Teacher profile hin jiru ykn hojii irra hin jiru."
            )

        active_assignments = TeacherAssignment.objects.filter(
            teacher=teacher_profile,
            is_active=True,
        ).select_related("subject", "classroom")

        assigned_subject_ids = active_assignments.values_list(
            "subject_id", flat=True
        ).distinct()
        assigned_classroom_ids = active_assignments.values_list(
            "classroom_id", flat=True
        ).distinct()

        subjects = Subject.objects.filter(
            id__in=assigned_subject_ids
        ).order_by("name")
        classrooms = ClassRoom.objects.filter(
            id__in=assigned_classroom_ids
        ).order_by("grade", "name")

    subject = None
    classroom = None
    plan = None

    school_name = ""
    academic_year = ""
    periods_year = ""
    periods_week = ""
    duration = "45"
    topic = ""
    general_objectives = ""
    methodology = ""
    resources = ""
    evaluation = ""
    grade = ""

    row_dicts = []

    # =========================================================
    # GET
    # =========================================================
    if request.method != "POST":
        subject = subjects.first()
        classroom = classrooms.first()

        if classroom is not None:
            grade = str(
                getattr(classroom, "grade", "9") or "9"
            ).strip()

        try:
            latest = (
                AnnualLessonPlan.objects
                .filter(teacher=user)
                .order_by("-id")
                .first()
            )
        except Exception as exc:
            print("[ANNUAL GET ERROR]", repr(exc))
            latest = None

        if latest:
            school_name = str(
                getattr(latest, "school_name", "") or ""
            ).strip()

            academic_year = str(
                getattr(latest, "academic_year", "") or ""
            ).strip()

            periods_year = str(
                getattr(
                    latest,
                    "number_of_periods_year",
                    "",
                ) or ""
            ).strip()

            periods_week = str(
                getattr(
                    latest,
                    "number_of_periods_week",
                    "",
                ) or ""
            ).strip()

            duration = str(
                getattr(
                    latest,
                    "period_duration",
                    45,
                ) or 45
            ).strip()

            general_objectives = str(
                getattr(
                    latest,
                    "general_objectives",
                    "",
                ) or ""
            ).strip()

            methodology = str(
                getattr(latest, "methodology", "") or ""
            ).strip()

            resources = str(
                getattr(latest, "resources", "") or ""
            ).strip()

            evaluation = str(
                getattr(latest, "evaluation", "") or ""
            ).strip()

            if latest.subject_id:
                subject = latest.subject

            if latest.classroom_id:
                classroom = latest.classroom
                grade = str(
                    getattr(
                        classroom,
                        "grade",
                        grade,
                    ) or grade
                ).strip()

            saved = getattr(
                latest,
                "units_topics",
                "",
            ) or ""

            if saved:
                try:
                    data = json.loads(saved)
                    if isinstance(data, list):
                        row_dicts = data
                except Exception as exc:
                    print(
                        "[ANNUAL SAVED ROW ERROR]",
                        repr(exc),
                    )

    # =========================================================
    # POST
    # =========================================================
    if request.method == "POST":

        subject = get_object_or_404(
            subjects,
            id=request.POST.get("subject"),
        )

        classroom_id = (
            request.POST.get("classroom") or ""
        ).strip()

        classroom = None

        if classroom_id.isdigit():
            classroom = get_object_or_404(
                classrooms,
                id=int(classroom_id),
            )

        grade = str(
            getattr(
                classroom,
                "grade",
                request.POST.get("grade", "9"),
            )
            if classroom
            else request.POST.get("grade", "9")
        ).strip() or "9"

        school_name = (
            request.POST.get("school_name")
            or getattr(user, "school_name", "")
            or ""
        ).strip()

        academic_year = (
            request.POST.get("academic_year") or ""
        ).strip()

        periods_year = (
            request.POST.get("periods_year")
            or request.POST.get(
                "number_of_periods_year"
            )
            or ""
        ).strip()

        periods_week = (
            request.POST.get("periods_week")
            or request.POST.get(
                "number_of_periods_week"
            )
            or ""
        ).strip()

        duration = (
            request.POST.get("duration")
            or request.POST.get("period_duration")
            or "45"
        ).strip()

        topic = (
            request.POST.get("topic")
            or subject.name
        ).strip()

        general_objectives = (
            request.POST.get(
                "general_objectives"
            ) or ""
        ).strip()

        methodology = (
            request.POST.get("methodology") or ""
        ).strip()

        resources = (
            request.POST.get("resources") or ""
        ).strip()

        evaluation = (
            request.POST.get("evaluation") or ""
        ).strip()

        # =====================================================
        # =====================================================
        # G-9 2018 ANNUAL CALENDAR-DRIVEN CURRICULUM
        # =====================================================
        # Teacher enters ONLY:
        #   school, teacher, grade, subject, academic year,
        #   semester dates, unit, content, subtopic, page, period.
        #
        # Semester / Month / Week / Date are generated here.
        # Source curriculum fields are never changed by AI.
        # =====================================================

        from datetime import datetime, timedelta

        # =====================================================
        # G-9 ANNUAL ETHIOPIAN CALENDAR
        # =====================================================
        # DD/MM/YYYY = Ethiopian Calendar input.
        # YYYY-MM-DD remains supported as Gregorian input.
        # Month column = English month names.
        # Week numbering restarts from Week 1 in every
        # Ethiopian month.
        # =====================================================

        _G9_ETH_MONTH_NAMES = {
            1: "September",
            2: "October",
            3: "November",
            4: "December",
            5: "January",
            6: "February",
            7: "March",
            8: "April",
            9: "May",
            10: "June",
            11: "July",
            12: "August",
            13: "Pagume",
        }

        def _g9_eth_leap(year):
            return int(year) % 4 == 0

        def _g9_eth_year_start(year):
            year = int(year)
            gy = year + 7
            # Ethiopian years divisible by 4 begin on Sep 12;
            # the other years begin on Sep 11.
            start_day = 12 if year % 4 == 0 else 11
            return datetime(gy, 9, start_day).date()

        def _g9_eth_to_greg(year, month, day):
            year = int(year)
            month = int(month)
            day = int(day)

            if month < 1 or month > 13:
                return None

            max_day = 30 if month <= 12 else (
                6 if _g9_eth_leap(year) else 5
            )

            if day < 1 or day > max_day:
                return None

            return _g9_eth_year_start(year) + timedelta(
                days=((month - 1) * 30) + (day - 1)
            )

        def _g9_greg_to_eth(gdate):
            if not gdate:
                return None

            eth_year = gdate.year - 7
            start = _g9_eth_year_start(eth_year)

            if gdate < start:
                eth_year -= 1
                start = _g9_eth_year_start(eth_year)

            delta = (gdate - start).days

            if delta < 0:
                return None

            month = (delta // 30) + 1
            day = (delta % 30) + 1

            if month > 13:
                return None

            return eth_year, month, day

        def _g9_eth_date_text(gdate):
            value = _g9_greg_to_eth(gdate)

            if not value:
                return ""

            year, month, day = value
            return f"{day:02d}/{month:02d}/{year}"

        def _g9_eth_month_name(gdate):
            value = _g9_greg_to_eth(gdate)

            if not value:
                return ""

            return _G9_ETH_MONTH_NAMES.get(value[1], "")

        def _g9_parse_date(value):
            value = (value or "").strip()

            # ISO date remains Gregorian for compatibility.
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                try:
                    return datetime.strptime(
                        value, "%Y-%m-%d"
                    ).date()
                except ValueError:
                    return None

            # Slash date is Ethiopian Calendar.
            m = re.fullmatch(
                r"(\d{1,2})/(\d{1,2})/(\d{4})",
                value,
            )

            if m:
                day = int(m.group(1))
                month = int(m.group(2))
                year = int(m.group(3))
                return _g9_eth_to_greg(year, month, day)

            return None

        def _g9_teaching_days(start_date, end_date):
            days = []

            if not start_date or not end_date:
                return days

            if end_date < start_date:
                return days

            d = start_date

            while d <= end_date:
                # Monday-Friday are teaching days.
                if d.weekday() < 5:
                    days.append(d)

                d += timedelta(days=1)

            return days

        def _g9_week_of_month(day):
            """
            Return the natural Monday-based teaching-week key.

            IMPORTANT:
            This is NOT a day-of-month week such as 1-7, 8-14, etc.
            A teaching week runs from Monday through Sunday.
            """
            if not day:
                return None

            return day - timedelta(days=day.weekday())

        def _g9_period_slots(days, periods_per_week):
            slots = []

            try:
                periods_per_week = max(
                    1,
                    int(periods_per_week or 1),
                )
            except Exception:
                periods_per_week = 1

            current_key = None
            used = 0
            week_no = 0

            for d in days:
                eth = _g9_greg_to_eth(d)

                if not eth:
                    continue

                eth_year, eth_month, eth_day = eth

                # Natural teaching week:
                # Monday-Sunday, independent of month boundaries.
                week_key = d - timedelta(days=d.weekday())
                key = (eth_year, week_key)

                if key != current_key:
                    current_key = key
                    week_no += 1
                    used = 0

                if used < periods_per_week:
                    slots.append({
                        "date": d,
                        "month": _G9_ETH_MONTH_NAMES.get(
                            eth_month, ""
                        ),
                        "week": week_no,
                        "eth_year": eth_year,
                        "eth_month": eth_month,
                        "eth_day": eth_day,
                    })

                    used += 1

            return slots

        # Semester dates entered by the teacher.
        # DD/MM/YYYY is Ethiopian Calendar.
        sem1_start = _g9_parse_date(
            request.POST.get("semester1_start", "")
        )

        sem1_end = _g9_parse_date(
            request.POST.get("semester1_end", "")
        )

        sem2_start = _g9_parse_date(
            request.POST.get("semester2_start", "")
        )

        sem2_end = _g9_parse_date(
            request.POST.get("semester2_end", "")
        )

# ANNUAL CURRICULUM INPUT TABLE
        # Unit / Main Topic / Subtopic / Page / Period
        # are entered directly by the teacher.
        #
        # These values are authoritative.
        # AI must never replace them.
        # ========================================================
        # ========================================================
        # FINAL ANNUAL INPUT -> GENERATED ROWS
        # ========================================================
        # Teacher-entered curriculum data is authoritative.
        # NEVER let AI or calendar generation replace:
        # unit / main_topic / subtopic / page_interval / period.
        # ========================================================

        # =========================================================
        # TEMPORARY ANNUAL INPUT POST DEBUG
        # =========================================================
        if request.method == "POST" and (
            request.POST.get("save_plan")
            or request.POST.get("generate_plan")
            or request.POST.get("generate_ai")
        ):
            print("\\n========== ANNUAL POST DEBUG ==========")
            print("save_plan:", request.POST.get("save_plan"))
            print("generate_plan:", request.POST.get("generate_plan"))
            print("generate_ai:", request.POST.get("generate_ai"))
            print("annual_input_unit:", request.POST.getlist("annual_input_unit[]"))
            print("annual_input_main_topic:", request.POST.getlist("annual_input_main_topic[]"))
            print("annual_input_subtopic:", request.POST.getlist("annual_input_subtopic[]"))
            print("annual_input_page:", request.POST.getlist("annual_input_page[]"))
            print("annual_input_period:", request.POST.getlist("annual_input_period[]"))
            print("========================================\\n")

        units = request.POST.getlist("annual_input_unit[]")
        main_topics = request.POST.getlist("annual_input_main_topic[]")
        subtopics = request.POST.getlist("annual_input_subtopic[]")
        pages = request.POST.getlist("annual_input_page[]")
        periods = request.POST.getlist("annual_input_period[]")

        source_rows = []

        row_count = max(
            len(units),
            len(main_topics),
            len(subtopics),
            len(pages),
            len(periods),
            0,
        )

        for i in range(row_count):
            unit = units[i].strip() if i < len(units) else ""
            main_topic = main_topics[i].strip() if i < len(main_topics) else ""
            subtopic = subtopics[i].strip() if i < len(subtopics) else ""
            page_interval = pages[i].strip() if i < len(pages) else ""
            period_raw = periods[i].strip() if i < len(periods) else ""

            # Ignore only a completely empty input row.
            if not any(
                [unit, main_topic, subtopic, page_interval, period_raw]
            ):
                continue

            try:
                period_value = int(float(period_raw))
            except (TypeError, ValueError):
                period_value = 0

            if period_value < 1:
                period_value = 1

            source_rows.append(
                {
                    "unit": unit,
                    "main_topic": main_topic,
                    "unit_content": main_topic,
                    "content": main_topic,
                    "subtopic": subtopic,
                    "page_interval": page_interval,
                    "page": page_interval,
                    "period": period_value,
                }
            )

        # --------------------------------------------------------
        # BUILD ONLY REAL TEACHING DAYS.
        # Annual calendar: period -> date -> week -> month.
        # Only Monday-Friday are used as teaching days.

        def _g9_teaching_days(start_date, end_date):
            days = []
            if not start_date or not end_date:
                return days

            d = start_date
            while d <= end_date:
                if d.weekday() < 5:
                    days.append(d)
                d += timedelta(days=1)

            return days

        def _g9_week_of_month(d):
            """
            Return the natural Monday-based teaching-week key.
            Never use day-of-month arithmetic for week numbering.
            """
            if not d:
                return None

            return d - timedelta(days=d.weekday())

        def _g9_period_slots(days, periods_per_week):
            slots = []
            periods_per_week = max(1, int(periods_per_week or 1))

            current_key = None
            used = 0
            week_no = 0

            for d in days:
                # Natural teaching week:
                # Monday-Sunday, independent of month boundaries.
                week_key = _g9_week_of_month(d)
                key = week_key

                if key != current_key:
                    current_key = key
                    week_no += 1
                    used = 0

                if used < periods_per_week:
                    slots.append({
                        "date": d,
                        "month": d.strftime("%B"),
                        "week": week_no,
                    })
                    used += 1

            return slots

        sem1_days = _g9_teaching_days(
            sem1_start,
            sem1_end,
        )
        sem2_days = _g9_teaching_days(
            sem2_start,
            sem2_end,
        )

        # ============================================================
        # DYNAMIC PERIODS PER WEEK
        # ============================================================
        # Teacher-entered periods/week is authoritative.
        # It may be 1, 2, 3, 4, or 5.
        # NEVER hardcode 4 or 5 here.
        # ============================================================
        try:
            _ppw = int(float(periods_week or 1))
        except (TypeError, ValueError):
            _ppw = 1

        # Valid school-week teaching capacity is dynamically limited
        # to 1..5 periods per week.
        _ppw = max(1, min(5, _ppw))

        print(
            "[ANNUAL DYNAMIC PERIODS/WEEK]",
            "periods_week=",
            _ppw,
        )

        sem1_slots = _g9_period_slots(
            sem1_days,
            _ppw,
        )
        sem2_slots = _g9_period_slots(
            sem2_days,
            _ppw,
        )

        # Preserve the exact curriculum period totals.
        source_total = 0
        for src in source_rows:
            try:
                source_total += max(
                    1,
                    int(float(src.get("period") or 1)),
                )
            except Exception:
                source_total += 1

        try:
            annual_total = int(float(periods_year or 0))
        except Exception:
            annual_total = 0

        total_period = source_total or annual_total

        # Split annual total between semesters according to
        # available teaching-period capacity.
        total_slots = len(sem1_slots) + len(sem2_slots)

        if total_period and total_slots:
            sem1_target = round(
                total_period
                * len(sem1_slots)
                / total_slots
            )
        else:
            sem1_target = total_period // 2

        sem1_indexes = set()
        running = 0

        for idx, src in enumerate(source_rows):
            try:
                rp = max(
                    1,
                    int(float(src.get("period") or 1)),
                )
            except Exception:
                rp = 1

            before = running
            after = running + rp

            if abs(after - sem1_target) <= abs(
                before - sem1_target
            ):
                sem1_indexes.add(idx)
                running = after
            else:
                break

        if source_rows and not sem1_indexes and sem1_slots:
            sem1_indexes.add(0)

        semester_slots = {
            "Sem. 1": sem1_slots,
            "Sem. 2": sem2_slots,
        }

        pointers = {
            "Sem. 1": 0,
            "Sem. 2": 0,
        }

        row_dicts = []

        for idx, src in enumerate(source_rows):
            semester = (
                "Sem. 1"
                if idx in sem1_indexes
                else "Sem. 2"
            )

            slots = semester_slots[semester]
            pointer = pointers[semester]

            try:
                required = max(
                    1,
                    int(float(src.get("period") or 1)),
                )
            except Exception:
                required = 1

            # ========================================================
            # ANNUAL DYNAMIC PERIOD ALLOCATION
            # ========================================================
            # periods/week is teacher-controlled and may be 1..5.
            #
            # A curriculum row may contain any number of periods.
            # If the row requires more periods than fit in one week,
            # continue it into the next available teaching week.
            #
            # IMPORTANT:
            # - No period is silently discarded.
            # - No hardcoded 4-period rule.
            # - No hardcoded 5-period rule.
            # - Semester / Month / Week / Date remain dynamic.
            # ========================================================

            row = dict(src)
            row["semester"] = semester

            remaining = required
            allocation = []
            search_pos = pointer

            while remaining > 0 and search_pos < len(slots):
                current_week = slots[search_pos]["week"]
                current_month = slots[search_pos]["month"]

                # All available teaching slots belonging to this
                # natural teaching week.
                week_block = []

                pos = search_pos
                while pos < len(slots):
                    item = slots[pos]

                    if (
                        item["week"] != current_week
                        or item["month"] != current_month
                    ):
                        break

                    week_block.append(item)
                    pos += 1

                if not week_block:
                    search_pos += 1
                    continue

                # Never allocate more than the remaining periods.
                take = min(remaining, len(week_block))

                allocation.extend(week_block[:take])
                remaining -= take

                # Continue from the next week.
                search_pos = pos

            if allocation and remaining == 0:
                pointers[semester] = search_pos

                first = allocation[0]["date"]
                last = allocation[-1]["date"]

                if first == last:
                    row["date"] = _g9_eth_date_text(first)
                else:
                    row["date"] = (
                        _g9_eth_date_text(first)
                        + " - "
                        + _g9_eth_date_text(last)
                    )

                # The row may span multiple weeks, but the curriculum
                # source fields remain unchanged. The displayed Week
                # identifies the starting teaching week.
                row["month"] = _g9_eth_month_name(allocation[0]["date"])
                row["week"] = "Week " + str(allocation[0]["week"])

                if len({item["week"] for item in allocation}) > 1:
                    print(
                        "[ANNUAL DYNAMIC PERIOD SPLIT]",
                        src.get("unit", ""),
                        "|",
                        src.get("subtopic", ""),
                        "| periods=",
                        required,
                        "| periods/week=",
                        _ppw,
                        "| weeks_used=",
                        len({item["week"] for item in allocation}),
                    )

            else:
                # No available teaching capacity remains in this
                # semester. Keep the source row, but mark its calendar
                # allocation clearly instead of inventing a date.
                row["date"] = "-"
                row["month"] = "-"
                row["week"] = "-"

                print(
                    "WARNING: insufficient teaching capacity in semester:",
                    src.get("unit", ""),
                    "|",
                    src.get("subtopic", ""),
                    "| periods=",
                    required,
                    "| periods/week=",
                    _ppw,
                    "| remaining=",
                    remaining,
                )

            # ========================================================
            # HARD SOURCE PROTECTION
            # ========================================================
            row["unit"] = src.get("unit", "")
            row["subtopic"] = src.get("subtopic", "")
            row["page_interval"] = src.get(
                "page_interval",
                src.get("page", ""),
            )
            row["page"] = src.get(
                "page",
                src.get("page_interval", ""),
            )
            row["period"] = src.get("period", "")

            row_dicts.append(row)

        # ============================================================
        # FINAL HARD SAFETY CHECK
        # ============================================================
        # No annual curriculum row is allowed to contain
        # "Week N - Week N+1".
        # ============================================================

        for _annual_row in row_dicts:
            _annual_week = str(
                _annual_row.get("week", "") or ""
            ).strip()

            if (
                _annual_week.startswith("Week ")
                and " - " in _annual_week
            ):
                print(
                    "ERROR: WEEK INTERVAL DETECTED:",
                    _annual_week,
                    "| unit=",
                    _annual_row.get("unit", ""),
                    "| subtopic=",
                    _annual_row.get("subtopic", ""),
                )
                raise ValueError(
                    "Annual curriculum row contains a week interval: "
                    + _annual_week
                )


        print(
            "G9 PERIOD ALLOCATION OK:",
            "Sem1 rows=",
            len([
                x for x in range(len(source_rows))
                if x in sem1_indexes
            ]),
            "Sem2 rows=",
            len([
                x for x in range(len(source_rows))
                if x not in sem1_indexes
            ]),
            "Periods/week=",
            _ppw,
            "Teaching slots=",
            total_slots,
        )

        # FINAL HARD LOCK BEFORE AI
        # ========================================================
        # Keep an immutable copy of teacher curriculum values.
        # Any AI result is allowed to fill pedagogical fields only.
        # ========================================================

        annual_curriculum_lock = [
            {
                "unit": r.get("unit", ""),
                "subtopic": r.get("subtopic", ""),
                "page_interval": r.get(
                    "page_interval",
                    r.get("page", ""),
                ),
                "period": r.get("period", 0),
            }
            for r in row_dicts
        ]

        # =====================================================
        # G-9 2018 ANNUAL CALENDAR MARKER
        # =====================================================
        # =====================================================
        # AI PEDAGOGICAL GENERATION
        # =====================================================
        # IMPORTANT:
        # Teacher-entered curriculum fields are authoritative.
        # =====================================================
        # ANNUAL SCHOLAR AI / LOCAL FALLBACK
        # =====================================================
        # Protected source fields:
        #   semester, month, week, date, unit, subtopic,
        #   page_interval/page, period.
        #
        # Generated fields:
        #   main_topic, specific_objective, teaching_method,
        #   teaching_aid, evaluation.
        #
        # If OPENAI_API_KEY is unavailable, a deterministic
        # scholar-style local generator is used so Annual Plan
        # generation does not depend on an API key.
        # =====================================================

        if (
            row_dicts
            and (
                request.POST.get("generate_ai")
                or request.POST.get("generate_plan")
            )
        ):
            try:
                def _annual_local_topic(subject_name, unit, subtopics):
                    subject_name = str(subject_name or "").strip()
                    unit = str(unit or "").strip()
                    text = " ".join(
                        str(x or "").strip()
                        for x in subtopics
                        if str(x or "").strip()
                    ).strip()

                    low = text.lower()

                    topic_map = {
                        "relation": "Relations and Functions",
                        "function": "Relations and Functions",
                        "set": "Sets and Set Operations",
                        "inequal": "Inequalities",
                        "equation": "Equations and Algebraic Expressions",
                        "trigon": "Trigonometry",
                        "polygon": "Regular Polygons",
                        "congru": "Congruency and Similarity",
                        "similar": "Congruency and Similarity",
                        "vector": "Two-Dimensional Vectors",
                        "statistic": "Statistics",
                        "probab": "Probability",
                        "geometry": "Geometry and Geometric Reasoning",
                        "number": "Number and Number Systems",
                        "algebra": "Algebraic Concepts and Procedures",
                        "measurement": "Measurement and Applications",
                    }

                    for key, value in topic_map.items():
                        if key in low:
                            return value

                    if unit:
                        return f"{subject_name} — {unit}"
                    if subject_name:
                        return f"{subject_name} — Main Content"
                    return "Main Subject Content"

                def _annual_local_generate(row, subject_name, grade):
                    unit = str(row.get("unit") or "").strip()
                    subtopic = str(row.get("subtopic") or "").strip()

                    topic = _annual_local_topic(
                        subject_name,
                        unit,
                        [subtopic],
                    )

                    st = subtopic.lower()

                    if any(x in st for x in (
                        "relation", "function", "set", "classif",
                        "represent", "concept", "definition",
                    )):
                        method = (
                            "Guided discovery, questioning, discussion, "
                            "and learner-centred worked examples"
                        )
                        aid = (
                            "Mathematics textbook, board, relation/function "
                            "tables, diagrams, and learner exercise sheets"
                        )
                    elif any(x in st for x in (
                        "solve", "equation", "inequal", "calculate",
                        "simplif", "factor",
                    )):
                        method = (
                            "Problem-based learning, guided practice, "
                            "peer discussion, and worked examples"
                        )
                        aid = (
                            "Mathematics textbook, board, worked-example "
                            "cards, and exercise sheets"
                        )
                    elif any(x in st for x in (
                        "trigon", "angle", "polygon", "geometry",
                        "construct", "congru", "similar",
                    )):
                        method = (
                            "Demonstration, guided discovery, collaborative "
                            "problem solving, and practical construction"
                        )
                        aid = (
                            "Mathematics textbook, ruler, protractor, "
                            "compass, diagrams, and board"
                        )
                    elif any(x in st for x in (
                        "vector", "coordinate", "graph",
                    )):
                        method = (
                            "Guided discovery, graphical representation, "
                            "peer learning, and problem solving"
                        )
                        aid = (
                            "Coordinate grid, vector diagrams, textbook, "
                            "board, ruler, and exercise sheets"
                        )
                    elif any(x in st for x in (
                        "statistic", "probab", "data", "mean",
                        "median", "mode",
                    )):
                        method = (
                            "Inquiry-based learning, data analysis, group "
                            "discussion, and practical problem solving"
                        )
                        aid = (
                            "Data tables, charts, textbook, calculator, "
                            "board, and learner worksheets"
                        )
                    else:
                        method = (
                            "Learner-centred discussion, guided discovery, "
                            "worked examples, and problem-solving activities"
                        )
                        aid = (
                            "Grade-level textbook, board, relevant diagrams, "
                            "and learner exercise sheets"
                        )

                    objective = (
                        f"By the end of the lesson, Grade {grade} learners "
                        f"will be able to explain the key concepts of "
                        f"{subtopic or topic}, represent or demonstrate them "
                        f"correctly, and apply the relevant procedure to "
                        f"solve appropriate problems."
                    )

                    evaluation = (
                        f"Ask learners to explain the main idea of "
                        f"{subtopic or topic}, demonstrate the required "
                        f"procedure, and solve one appropriate application "
                        f"problem; assess accuracy and reasoning."
                    )

                    return {
                        "main_topic": topic,
                        "specific_objective": objective,
                        "teaching_method": method,
                        "teaching_aid": aid,
                        "evaluation": evaluation,
                    }

                ai_rows = []
                for i, row in enumerate(row_dicts, start=1):
                    ai_rows.append({
                        "index": i,
                        "unit": row.get("unit", ""),
                        "subtopic": row.get("subtopic", ""),
                        "page_interval": row.get(
                            "page_interval",
                            row.get("page", ""),
                        ),
                        "period": row.get("period", ""),
                    })

                generated = []

                # First try the existing external AI when available.
                # If no API key / AI result exists, use local scholar
                # generation below.
                try:
                    prompt = f"""
You are an expert Ethiopian Grade {grade} {subject.name} teacher.

Generate scholar-level pedagogical support for an Annual Lesson Plan.

The following fields are AUTHORITATIVE and MUST NOT be changed:
semester, month, week, date, unit, subtopic, page_interval, period.

Generate ONLY:
main_topic,
specific_objective,
teaching_method,
teaching_aid,
evaluation.

MAIN TOPIC must be a concise curriculum-level topic derived from
the subject, unit and supplied subtopic.

Specific objectives must be measurable and directly related to the
exact subtopic.

Teaching method, teaching aid and evaluation must directly match
the exact subtopic and objective.

Keep the same row order. Do not invent curriculum rows.

Return ONLY valid JSON.

INPUT ROWS:
{json.dumps(ai_rows, ensure_ascii=False, indent=2)}
"""
                    result = _ai_generate(prompt)

                    if result:
                        text = str(result).strip()

                        if text.startswith("```"):
                            text = re.sub(
                                r"^```(?:json)?\s*|\s*```$",
                                "",
                                text,
                                flags=re.I | re.S,
                            ).strip()

                        if not text.startswith("["):
                            found = re.search(
                                r".*",
                                text,
                                flags=re.S,
                            )
                            if found:
                                text = found.group(0)

                        parsed = json.loads(text)

                        if isinstance(parsed, list):
                            generated = parsed

                except Exception as exc:
                    print(
                        "[ANNUAL EXTERNAL AI UNAVAILABLE]",
                        repr(exc),
                    )

                # Local scholar fallback guarantees generation without API.
                indexed = {}

                if isinstance(generated, list):
                    for item in generated:
                        if not isinstance(item, dict):
                            continue
                        try:
                            index = int(item.get("index"))
                        except (TypeError, ValueError):
                            continue
                        indexed[index] = item

                for i, row in enumerate(row_dicts, start=1):
                    local = _annual_local_generate(
                        row,
                        subject.name,
                        grade,
                    )

                    item = indexed.get(i)

                    if not isinstance(item, dict):
                        item = {}

                    # ============================================================
                    # HARD SOURCE PROTECTION: MAIN TOPIC
                    # ============================================================
                    # Main Topic / Unit Content entered by the teacher is
                    # AUTHORITATIVE. AI MUST NOT replace it.
                    #
                    # Save the teacher value before AI generation.
                    # ============================================================
                    teacher_main_topic = str(
                        row.get("main_topic")
                        or row.get("unit_content")
                        or row.get("content")
                        or ""
                    ).strip()

                    # AI generates pedagogical fields ONLY.
                    for field in (
                        "specific_objective",
                        "teaching_method",
                        "teaching_aid",
                        "evaluation",
                    ):
                        value = str(
                            item.get(field)
                            or local.get(field)
                            or ""
                        ).strip()

                        if value:
                            row[field] = value

                    # ============================================================
                    # RESTORE TEACHER-ENTERED MAIN TOPIC
                    # ============================================================
                    row["main_topic"] = teacher_main_topic
                    row["unit_content"] = teacher_main_topic
                    row["content"] = teacher_main_topic

                    # ============================================================
                    # HARD SOURCE PROTECTION: UNIT CONTENT
                    # ============================================================
                    # Unit Content/Main Topic entered by the teacher is authoritative.
                    # AI may generate the separate "main_topic" pedagogical field,
                    # but it MUST NEVER replace the teacher's Unit Content.
                    #
                    # Keep the exact POST value already stored in:
                    #     row["unit_content"]
                    #     row["content"]
                    #     row["main_topic"]  <- generated AI field only
                    # ============================================================
                    row["unit_content"] = str(
                        row.get("unit_content")
                        or row.get("content")
                        or ""
                    ).strip()

                    row["content"] = row["unit_content"]

                print(
                    "[ANNUAL SCHOLAR AI]",
                    "generated_rows=",
                    len(row_dicts),
                    "source_rows=",
                    len(row_dicts),
                )

            except Exception as exc:
                print(
                    "[ANNUAL SCHOLAR AI ERROR]",
                    repr(exc),
                )

        # =====================================================
        # GENERAL OBJECTIVE
        # ============================================================
        # SUBJECT-INDEPENDENT SCHOLARLY ANNUAL GENERAL OBJECTIVES
        #
        # IMPORTANT:
        # - Do NOT hardcode Mathematics or any other subject.
        # - Analyse the COMPLETE annual curriculum rows.
        # - General objectives are synthesized at YEAR/SUBJECT level.
        # - Specific objectives remain subtopic-specific below.
        # - Source curriculum fields are never modified here.
        # ============================================================

        if (
            True
            and row_dicts
            and (
                request.POST.get("generate_ai")
                or request.POST.get("generate_plan")
                or request.POST.get("save_plan")
            )
        ):
            try:
                # ----------------------------------------------------
                # 1. COLLECT THE COMPLETE ANNUAL CURRICULUM
                # ----------------------------------------------------
                curriculum_items = []
                seen_items = set()

                for r in row_dicts:
                    unit = str(r.get("unit", "") or "").strip()
                    main_topic = str(
                        r.get("main_topic", "")
                        or r.get("unit_content", "")
                        or r.get("content", "")
                        or ""
                    ).strip()
                    subtopic = str(r.get("subtopic", "") or "").strip()
                    page = str(
                        r.get("page_interval", "")
                        or r.get("page", "")
                        or ""
                    ).strip()

                    if not (unit or main_topic or subtopic):
                        continue

                    key = (
                        unit.lower(),
                        main_topic.lower(),
                        subtopic.lower(),
                    )

                    if key in seen_items:
                        continue

                    seen_items.add(key)

                    curriculum_items.append({
                        "unit": unit,
                        "main_topic": main_topic,
                        "subtopic": subtopic,
                        "page": page,
                    })

                # ----------------------------------------------------
                # 2. BUILD A CURRICULUM SUMMARY FOR AI
                # ----------------------------------------------------
                curriculum_text = []

                for item in curriculum_items:
                    parts = []

                    if item["unit"]:
                        parts.append("Unit: " + item["unit"])

                    if item["main_topic"]:
                        parts.append("Main Topic: " + item["main_topic"])

                    if item["subtopic"]:
                        parts.append("Subtopic: " + item["subtopic"])

                    if item["page"]:
                        parts.append("Page: " + item["page"])

                    if parts:
                        curriculum_text.append(" | ".join(parts))

                curriculum_summary = "\n".join(curriculum_text)

                # ----------------------------------------------------
                # 3. SUBJECT-INDEPENDENT LOCAL SCHOLAR FALLBACK
                #
                # Generate curriculum-style general objectives directly from
                # the imported curriculum. No subject-specific topic list is
                # hardcoded here.
                # ------------------------------------------------------------

                def _go_clean_unique(values):
                    result = []
                    seen = set()

                    for value in values:
                        value = re.sub(r"\\s+", " ", str(value or "").strip())
                        if not value:
                            continue

                        # Remove trailing punctuation only.
                        value = value.rstrip(" .;:")

                        key = value.casefold()
                        if key in seen:
                            continue

                        seen.add(key)
                        result.append(value)

                    return result


                def _go_sentence_case(text):
                    text = re.sub(r"\\s+", " ", str(text or "").strip())
                    if not text:
                        return ""

                    text = text.rstrip(" .;:")

                    # Keep original terminology; only normalize the first character.
                    return text[:1].lower() + text[1:]


                def _go_extract_concept(text):
                    """
                    Extract the actual curriculum concept instead of inventing
                    a subject-specific replacement.
                    """
                    text = re.sub(r"\\s+", " ", str(text or "").strip())
                    if not text:
                        return ""

                    # Remove common curriculum numbering.
                    text = re.sub(
                        r"^\\s*(?:unit\\s*)?[0-9]+(?:\\.[0-9]+)*[.)]?[\\s:-]*",
                        "",
                        text,
                        flags=re.I,
                    )

                    # Remove common section labels while preserving the concept.
                    text = re.sub(
                        r"^\\s*(?:topic|subtopic|main topic|content|"
                        r"learning outcome|competency)\\s*[:.-]?\\s*",
                        "",
                        text,
                        flags=re.I,
                    )

                    return text.strip(" .;:")


                def _go_objectives_from_concept(concept):
                    """
                    Create concise observable objectives from the wording of
                    one curriculum concept.

                    The function is deliberately subject-independent.
                    """
                    concept = _go_extract_concept(concept)
                    if not concept:
                        return []

                    low = concept.casefold()
                    x = _go_sentence_case(concept)

                    out = []

                    # If the curriculum itself already expresses an action, preserve
                    # that action instead of inventing another unrelated action.
                    action_patterns = [
                        (
                            r"^define\\b|^definition\\b",
                            "Define " + x
                        ),
                        (
                            r"^explain\\b|^explanation\\b|^describe\\b",
                            "Explain " + x
                        ),
                        (
                            r"^identify\\b",
                            "Identify " + x
                        ),
                        (
                            r"^classif\\w*\\b|^type\\b|\\btypes\\b",
                            "Classify and distinguish " + x
                        ),
                        (
                            r"^compare\\b|^contrast\\b",
                            "Compare and contrast " + x
                        ),
                        (
                            r"^calculate\\b|^compute\\b|^determine\\b",
                            "Calculate and determine " + x
                        ),
                        (
                            r"^solve\\b|\\bsolving\\b",
                            "Solve problems involving " + x
                        ),
                        (
                            r"^apply\\b|\\bapplication\\b",
                            "Apply knowledge of " + x
                        ),
                        (
                            r"^represent\\b|\\brepresentation\\b",
                            "Represent and interpret " + x
                        ),
                        (
                            r"^interpret\\b",
                            "Interpret " + x
                        ),
                        (
                            r"^analy[sz]e\\b|\\banaly[sz]is\\b",
                            "Analyze " + x
                        ),
                        (
                            r"^investigate\\b|\\binvestigation\\b",
                            "Investigate " + x
                        ),
                        (
                            r"^construct\\b|\\bconstruction\\b",
                            "Construct " + x
                        ),
                        (
                            r"^justify\\b|\\bjustification\\b|\\bproof\\b",
                            "Justify conclusions related to " + x
                        ),
                    ]

                    for pattern, objective in action_patterns:
                        if re.search(pattern, low):
                            out.append(objective)
                            return _go_clean_unique(out)

                    # Generic concept detection. These conditions are based only on
                    # wording found in the imported curriculum.
                    if re.search(
                        r"\\b(operation|operations|formula|formulas|equation|"
                        r"equations|calculation|procedure|procedures|method|methods)\\b",
                        low,
                    ):
                        out.append("Perform appropriate procedures involving " + x)

                    if re.search(
                        r"\\b(problem|problems|application|applications)\\b",
                        low,
                    ):
                        out.append("Apply knowledge of " + x + " to solve relevant problems")

                    if re.search(
                        r"\\b(graph|graphs|diagram|diagrams|chart|charts|"
                        r"table|tables|representation|representations)\\b",
                        low,
                    ):
                        out.append("Represent and interpret " + x)

                    if re.search(
                        r"\\b(data|statistics|probability|measurement|experiment|"
                        r"experiments|investigation|investigations)\\b",
                        low,
                    ):
                        out.append("Analyze and interpret information related to " + x)

                    if re.search(
                        r"\\b(proof|prove|justify|justification|reasoning|"
                        r"argument|arguments)\\b",
                        low,
                    ):
                        out.append("Justify conclusions related to " + x)

                    if re.search(
                        r"\\b(compare|contrast|similar|similarity|difference|"
                        r"distinguish|classification|types|kinds)\\b",
                        low,
                    ):
                        out.append("Compare, distinguish and classify " + x)

                    # Default: concept-level objective, grounded directly in the
                    # curriculum wording.
                    if not out:
                        out.append("Explain the key concepts and relationships of " + x)

                    return _go_clean_unique(out)


                units = _go_clean_unique(
                    [row.get("unit", "") for row in curriculum_items]
                )

                topics = _go_clean_unique(
                    [row.get("main_topic", "") for row in curriculum_items]
                )

                subtopics = _go_clean_unique(
                    [row.get("subtopic", "") for row in curriculum_items]
                )

                unit_text = "; ".join(units[:40])
                topic_text = "; ".join(topics[:80])
                subtopic_text = "; ".join(subtopics[:120])

                local_objectives = []

                # ------------------------------------------------------------
                # IMPORTANT:
                # Build objectives from the COMPLETE imported curriculum.
                # Do not use a Mathematics-only list.
                # ------------------------------------------------------------

                for row in curriculum_items:
                    subtopic = str(row.get("subtopic", "") or "").strip()
                    main_topic = str(row.get("main_topic", "") or "").strip()

                    # Remove source-document planning instructions.
                    forbidden = (
                        "list of each unit",
                        "list of of each unit",
                        "suggested teaching aids of each unit",
                        "expected students' competencies",
                        "expected students competencies",
                        "elaborated presentation of each main topic",
                        "focusing on the following",
                    )

                    def valid_curriculum_text(value):
                        value = " ".join(str(value or "").split())
                        if not value:
                            return ""
                        low = value.casefold()
                        if any(item in low for item in forbidden):
                            return ""
                        return value.strip()

                    main_topic = valid_curriculum_text(main_topic)
                    subtopic = valid_curriculum_text(subtopic)

                    # Use BOTH Unit Content/Main Topic and Subtopic.
                    if main_topic and subtopic:
                        concept = main_topic + ": " + subtopic
                    else:
                        concept = subtopic or main_topic

                    if not concept:
                        continue

                    local_objectives.extend(
                        _go_objectives_from_concept(concept)
                    )

                # If subtopics are missing, fall back to main topics.
                if not local_objectives:
                        for topic in topics:
                            local_objectives.extend(
                                _go_objectives_from_concept(topic)
                            )

                # If only units exist, use those actual units.
                if not local_objectives:
                        for unit in units:
                            concept = _go_extract_concept(unit)
                            if concept:
                                local_objectives.append(
                                    "Explain the key concepts and relationships of "
                                    + _go_sentence_case(concept)
                                )

                local_objectives = _go_clean_unique(local_objectives)

                # Keep the list concise but allow enough objectives to represent
                # genuinely different capabilities in a complete annual curriculum.
                local_objectives = local_objectives[:20]

# 4. AI: SYNTHESIZE OVERALL YEAR-END SUBJECT OUTCOMES
                # ----------------------------------------------------
                #
                # The AI must analyse the COMPLETE annual curriculum first.
                # General objectives describe what learners should know,
                # understand and be able to do AFTER COMPLETING THE WHOLE
                # SUBJECT FOR THE ACADEMIC YEAR.
                #
                # This is intentionally SUBJECT-INDEPENDENT.
                # No Mathematics/topic-specific objective map is used.
                # ----------------------------------------------------
                subject_name = str(
                    getattr(subject, "name", subject) or ""
                ).strip()

                general_prompt = f"""
You are an experienced secondary-school curriculum specialist,
teacher educator and academic curriculum expert.

Prepare the GENERAL OBJECTIVES for the COMPLETE ANNUAL LESSON PLAN.

SUBJECT: {subject_name}
GRADE/LEVEL: {grade}

The COMPLETE ANNUAL CURRICULUM supplied below is the authoritative
evidence base.

First analyse ALL supplied curriculum items together. Consider all
units, unit contents, subtopics, skills, procedures, applications
and their sequence before producing the final objectives.

The objectives must describe what students should know, understand
and be able to do after completing the whole subject for the academic
year.

IMPORTANT STYLE:

The result must resemble an official school curriculum-style list.

First return ONE separate heading:

"After Completing Grade {grade} {subject_name}, students will be able to:"

Then return concise learner capabilities.

Use direct observable verbs appropriate to the actual subject, such as:

Define
Explain
Describe
Identify
Classify
Compare
Distinguish
Represent
Perform
Calculate
Apply
Solve
Construct
Analyse
Interpret
Investigate
Demonstrate
Justify
Evaluate
Create

These verbs are examples only. Use only capabilities genuinely
supported by the supplied curriculum.

CONTENT REQUIREMENTS:

1. Analyse the COMPLETE annual curriculum before generating the list.

2. Cover important distinct knowledge, concepts, skills, procedures,
   applications and learner capabilities represented across the
   complete curriculum.

3. Important capabilities from different major units may appear as
   separate objectives when they are genuinely distinct.

4. Do NOT mechanically create one objective for every subtopic.

5. Do NOT simply copy Unit names, Unit Content names or Subtopic names.

6. SUBTOPICS ARE INPUT EVIDENCE ONLY.
   Subtopics may be analyzed internally to identify broader learning
   capabilities, but their names must NOT appear as a list in the final
   General Objectives.

7. NEVER WRITE GENERAL OBJECTIVES AS A SUBTOPIC LIST.
   Do not produce an objective such as "learners will understand A, B,
   C and D" when A, B, C and D are merely curriculum subtopic names.

8. ABSTRACT THE LEARNING CAPABILITY.
   Replace individual subtopic references with the broader capability
   learners develop from them. For example, describe reasoning,
   representation, problem solving, interpretation, application,
   communication, construction, analysis or evaluation when those
   capabilities are genuinely supported by the curriculum.

9. GENERAL OBJECTIVES MUST BE BROADER THAN LESSON OBJECTIVES.
   Do not describe a single lesson, single subtopic, single procedure,
   textbook page or individual classroom activity.

10. DO NOT MENTION THE CURRICULUM STRUCTURE.
    The final objectives must not say "through Unit 1", "through the
    following subtopics", "across Unit 1 to Unit 7", or similar wording.

11. DO NOT ENUMERATE CONTENT NAMES.
    Unit names, Unit Content names, Main Topic names and Subtopic names
    are source evidence only. They must not be enumerated in the final
    General Objectives.

12. EACH OBJECTIVE MUST EXPRESS A DISTINCT ANNUAL CAPABILITY.
    Combine closely related capabilities rather than repeating them with
    different content names.

13. KEEP THE OBJECTIVES CONCISE.
    Each objective should normally be one clear sentence expressing one
    broad annual learning outcome.

14. DO NOT ADD FILLER.
    Do not add generic statements merely to increase the number of
    objectives. Every objective must be supported by the supplied
    curriculum.

15. FINAL CHECK BEFORE OUTPUT:
    Confirm that the final objectives contain no copied list of
    subtopics, no Unit list, no Page references, no Period references,
    and no Month/Week/Date references.
   Convert curriculum content into meaningful learner capabilities.

6. Every objective must be supported by the supplied curriculum.

7. Do NOT invent topics, knowledge, skills or applications absent from
   the supplied curriculum.

8. Do NOT use a subject-specific hardcoded template.

9. The same logic must work for Mathematics, English, Biology,
   Chemistry, Physics, History, Geography, ICT, languages,
   social sciences, practical subjects and other subjects.

10. Do NOT use empty wording such as:
    "understand the subject"
    "know everything about the subject"
    "learn the topics"

11. Normally produce approximately 12 to 20 concise objectives when
    the curriculum contains enough distinct capabilities.

12. If the curriculum genuinely contains fewer distinct capabilities,
    do not invent additional objectives just to reach 12.

13. Do not repeat "By the end of the academic year" before every
    objective.

14. Keep objectives concise, professional and suitable for an official
    school annual lesson plan.

15. Do not mention AI, prompts, curriculum analysis or these
    instructions in the final objectives.

16. Do not change, rewrite or invent any curriculum source field.


17. GENERAL OBJECTIVES MUST NOT LIST SUBTOPICS.
    Do not write, enumerate, copy, or reproduce individual subtopic
    names from the annual curriculum inside the General Objectives.

18. GENERAL OBJECTIVES MUST NOT BE A CONTENT DISTRIBUTION.
    Do not list Unit 1, Unit 2, Unit 3, Unit Content, Main Topic,
    Subtopic, Page, Period, Month, Week, or Date as objectives.

19. DO NOT COPY CURRICULUM ROW TEXT.
    General Objectives must be synthesized from the capabilities,
    knowledge, skills, reasoning, application and mathematical practices
    represented across the complete annual curriculum. Do not copy
    individual curriculum-row wording.

20. DO NOT NAME INDIVIDUAL SUBTOPICS.
    Even when a subtopic is important, express the broader learner
    capability developed through that content rather than naming the
    subtopic itself.

21. DO NOT USE UNIT LISTS.
    Never produce wording such as "through Unit 1, Unit 2, Unit 3..."
    or any similar list of units/topics.

22. DO NOT USE PAGE OR PERIOD REFERENCES.
    General Objectives are annual learning outcomes, not scheduling
    information. Never mention textbook pages, periods, dates, weeks,
    months or semester allocation.

23. CONSOLIDATE RELATED CONTENT.
    If several subtopics develop the same learner capability, combine
    them into one stronger annual objective instead of creating one
    objective for each subtopic.

24. GENERAL OBJECTIVES MUST DESCRIBE LEARNER CAPABILITIES.
    Focus on what learners will be able to understand, reason about,
    apply, represent, solve, communicate, investigate, interpret,
    justify, model or evaluate after completing the annual programme.

25. DO NOT TURN SPECIFIC OBJECTIVES INTO GENERAL OBJECTIVES.
    General objectives must be broader than individual lesson objectives
    and must represent the annual programme as a whole.

26. DO NOT REPEAT THE SAME CAPABILITY.
    Do not create separate objectives that differ only because they use
    different subtopic names or slightly different wording.

27. DO NOT INVENT CONTENT.
    Use only capabilities supported by the complete supplied annual
    curriculum. Do not add mathematical topics or skills that are not
    represented by the curriculum.

28. DO NOT WRITE SUBTOPIC NAMES EVEN AS EXAMPLES.
    The final General Objectives must contain no copied list of
    curriculum subtopics.

29. OUTPUT ONLY SCHOLARLY ANNUAL OUTCOMES.
    The final objectives must read like official school annual learning
    outcomes, not like a syllabus, table of contents, lesson sequence,
    weekly plan, or content distribution.

30. One concise heading only. Do not repeat "By the end of the academic
    year" before individual objectives.

RETURN ONLY VALID JSON IN THIS EXACT STRUCTURE:

{{
  "heading": "After Completing Grade {grade} {subject_name}, students will be able to:",
  "objectives": [
    "Define ...",
    "Explain ...",
    "Apply ..."
  ]
}}

COMPLETE ANNUAL CURRICULUM:
{curriculum_summary}
"""

                ai_general = _ai_generate(general_prompt)

                # ----------------------------------------------------
                # 5. PARSE AI RESULT SAFELY
                # ----------------------------------------------------
                ai_objectives = []
                ai_heading = ""

                if ai_general:
                    raw = str(ai_general).strip()
                    parsed = None

                    try:
                        parsed = json.loads(raw)
                    except Exception:
                        cleaned = re.sub(
                            r"^```(?:json)?\s*",
                            "",
                            raw,
                            flags=re.I,
                        )
                        cleaned = re.sub(
                            r"\s*```$",
                            "",
                            cleaned,
                            flags=re.I,
                        )

                        try:
                            parsed = json.loads(cleaned)
                        except Exception:
                            parsed = None

                    if isinstance(parsed, dict):
                        ai_heading = re.sub(
                            r"\s+",
                            " ",
                            str(parsed.get("heading") or "").strip(),
                        )

                        candidate = parsed.get("objectives", [])

                        if isinstance(candidate, list):
                            for item in candidate:
                                value = re.sub(
                                    r"\s+",
                                    " ",
                                    str(item or "").strip(),
                                )

                                if not value:
                                    continue

                                # Do not allow the heading itself
                                # to become an objective.
                                if (
                                    ai_heading
                                    and value.casefold()
                                    == ai_heading.casefold()
                                ):
                                    continue

                                # Remove accidental numbering.
                                value = re.sub(
                                    r"^\s*\d+[.\)\-:]\s*",
                                    "",
                                    value,
                                ).strip()

                                if value:
                                    ai_objectives.append(value)

                # ----------------------------------------------------
                # 6. SELECT AI OUTPUT OR CURRICULUM-GROUNDED FALLBACK
                # ----------------------------------------------------
                final_objectives = []
                final_seen = set()

                source_objectives = (
                    ai_objectives
                    if ai_objectives
                    else local_objectives
                )

                for obj in source_objectives:
                    obj = re.sub(
                        r"\s+",
                        " ",
                        str(obj or "").strip(),
                    )

                    if not obj:
                        continue

                    if (
                        ai_heading
                        and obj.casefold()
                        == ai_heading.casefold()
                    ):
                        continue

                    key = obj.casefold()

                    if key in final_seen:
                        continue

                    final_seen.add(key)
                    final_objectives.append(obj)

                # ----------------------------------------------------
                # 6B. REMOVE SEMANTIC REDUNDANCY
                # ----------------------------------------------------
                # Exact duplicate removal alone is not enough.
                # Objectives with different wording but essentially the
                # same capability must not appear repeatedly.
                final_objectives = _annual_clean_general_objectives(
                    final_objectives,
                    max_items=15,
                )

                # Absolute fallback.
                if not final_objectives:
                    final_objectives = [
                        "Demonstrate the essential knowledge and skills represented in the complete annual curriculum.",
                        "Apply relevant knowledge and skills to appropriate subject-related tasks and problems.",
                        "Analyse relevant information and use appropriate reasoning to reach and justify conclusions.",
                        "Communicate subject knowledge and ideas accurately using appropriate terminology and representations.",
                    ]

                # Always use a clean dynamic heading based on the
                # actual Grade and Subject.
                expected_heading = (
                    f"After Completing Grade {grade} {subject_name}, "
                    "students will be able to:"
                )

                # The heading must always come from the actual selected
                # Grade and Subject. AI output must never override the
                # authoritative form/database grade.
                general_heading = expected_heading

                # Store heading + numbered curriculum-style objectives.
                general_objectives = (
                    general_heading
                    + "\\n"
                    + "\\n".join(
                        f"{i}. {obj}"
                        for i, obj in enumerate(
                            final_objectives,
                            1,
                        )
                    )
                )

                print(
                    "[ANNUAL SCHOLARLY GENERAL OBJECTIVES] "
                    f"{len(final_objectives)} objectives generated; "
                    f"{len(curriculum_items)} curriculum items analysed; "
                    f"source={'AI' if ai_objectives else 'curriculum fallback'}."
                )

                # ----------------------------------------------------
                # 7. STORE AS NUMBERED GENERAL OBJECTIVES
                # ----------------------------------------------------
                # Store the dynamic heading together with the numbered objectives.
                # Do NOT overwrite general_objectives with the list alone.
                general_objectives = (
                    general_heading
                    + "\n"
                    + "\n".join(
                        f"{i}. {obj}"
                        for i, obj in enumerate(
                            final_objectives,
                            1,
                        )
                    )
                )

                print(
                    "[ANNUAL SCHOLARLY GENERAL OBJECTIVES] "
                    f"{len(final_objectives)} objectives generated; "
                    f"{len(curriculum_items)} curriculum items analysed."
                )

            except Exception as e:
                print(
                    "[ANNUAL GENERAL OBJECTIVE ERROR]",
                    repr(e),
                )

                # Do not break Annual Lesson Plan creation because of
                # objective-generation failure.
                if not general_objectives:
                    general_objectives = (
                        "1. Demonstrate coherent understanding of the "
                        "knowledge and skills developed across the complete "
                        "annual curriculum.\n"
                        "2. Apply relevant knowledge and skills to "
                        "appropriate subject-related tasks and problems.\n"
                        "3. Analyse information and justify appropriate "
                        "conclusions using relevant reasoning.\n"
                        "4. Communicate knowledge and ideas accurately "
                        "using appropriate subject-specific language and "
                        "representations."
                    )

        # HARD SOURCE LOCK
        # =====================================================
        for row in row_dicts:

            # =================================================
            # ANNUAL UNIT — NORMALIZE BEFORE DATABASE SAVE
            # =================================================
            # This is fully dynamic.
            #
            # 1  -> Unit 1
            # 2  -> Unit 2
            # 3  -> Unit 3
            # 10 -> Unit 10
            #
            # Existing forms are also preserved:
            # Unit 1 / UNIT 1 / Unit-1 -> Unit 1
            # =================================================
            _raw_unit = str(
                row.get("unit")
                or row.get("units")
                or ""
            ).strip()

            if _raw_unit:
                _unit_match = re.fullmatch(
                    r"(?i)\s*unit\s*[- ]?\s*(\d+)\s*",
                    _raw_unit,
                )

                if _unit_match:
                    row["unit"] = (
                        f"Unit {_unit_match.group(1)}"
                    )

                elif re.fullmatch(
                    r"\s*\d+\s*",
                    _raw_unit,
                ):
                    row["unit"] = (
                        f"Unit {_raw_unit.strip()}"
                    )

                else:
                    row["unit"] = _raw_unit
            else:
                row["unit"] = ""

            print(
                "[ANNUAL UNIT BEFORE SAVE]",
                row["unit"],
            )

            # MAIN TOPIC:
            # AI may generate/refine the main topic from subject + unit
            # + subtopic. If AI does not return one, preserve the
            # teacher-supplied value.
            ai_main_topic = str(
                row.get("main_topic") or ""
            ).strip()

            if not ai_main_topic:
                ai_main_topic = str(
                    row.get("unit_content")
                    or ""
                ).strip()

            row["main_topic"] = ai_main_topic
            row["unit_content"] = ai_main_topic

            row["subtopic"] = str(
                row.get("subtopic") or ""
            ).strip()

            row["page_interval"] = str(
                row.get("page_interval")
                or row.get("page")
                or ""
            ).strip()

            row["page"] = row["page_interval"]

            row["period"] = str(
                row.get("period") or ""
            ).strip()

            for field in (
                "specific_objective",
                "teaching_method",
                "teaching_aid",
                "evaluation",
            ):
                row[field] = str(
                    row.get(field) or ""
                ).strip()

        # =====================================================
        # PLAN CONTEXT
        # =====================================================
        plan = {
            "teacher_name": (
                getattr(
                    user,
                    "get_full_name",
                    lambda: "",
                )()
                or getattr(
                    user,
                    "username",
                    "",
                )
                or ""
            ),
            "school_name": school_name,
            "academic_year": academic_year,
            "subject": subject.name,
            "subject_id": subject.id,
            "grade": grade,
            "classroom": getattr(
                classroom,
                "name",
                "",
            ),
            "classroom_id": (
                classroom.id
                if classroom
                else ""
            ),

            # Preserve teacher-entered semester boundaries when
            # Generate reloads the Annual Lesson Plan form.
            "semester1_start": (
                sem1_start.isoformat()
                if sem1_start
                else ""
            ),
            "semester1_end": (
                sem1_end.isoformat()
                if sem1_end
                else ""
            ),
            "semester2_start": (
                sem2_start.isoformat()
                if sem2_start
                else ""
            ),
            "semester2_end": (
                sem2_end.isoformat()
                if sem2_end
                else ""
            ),

            "topic": topic,
            "general_objectives": general_objectives,
            "units_topics": json.dumps(
                row_dicts,
                ensure_ascii=False,
            ) if row_dicts else "",
            "rows": row_dicts,
            "periods_year": periods_year,
            "periods_week": periods_week,
            "duration": duration,
            "methodology": methodology,
            "resources": resources,
            "evaluation": evaluation,
            "ai_used": bool(
                request.POST.get(
                    "generate_ai"
                )
            ),
        }

        # =====================================================
        # ANNUAL SAVE
        # =====================================================
        # Both buttons use the SAME Annual database-save path.
        #
        # Generate Annual Plan:
        #   Generate -> build rows -> AI -> SAVE -> PDF
        #
        # Save Plan:
        #   Save -> SAVE -> PDF
        #
        # This is deliberately placed inside the Annual view only.
        # Weekly/Daily lesson-plan save logic is untouched.
        # =====================================================
        if request.POST.get("save_plan"):
            try:

                annual = AnnualLessonPlan.objects.create(
                    teacher=user,
                    subject=subject,
                    classroom=classroom,
                    school_name=school_name,
                    academic_year=academic_year,
                    number_of_periods_year=int(
                        periods_year or 0
                    ),
                    number_of_periods_week=int(
                        periods_week or 0
                    ),
                    period_duration=int(
                        duration or 45
                    ),
                    general_objectives=general_objectives,
                    # ==================================================
                    # ANNUAL INPUT TABLE -> DATABASE
                    # ==================================================
                    # The exact rows generated from the Annual input table
                    # are saved here. Curriculum fields are NOT changed.
                    units_topics=json.dumps(
                        row_dicts,
                        ensure_ascii=False,
                    ),
                    methodology=methodology,
                    resources=resources,
                    evaluation=evaluation,

                    # Manual Annual source:
                    # do not save Textbook/Teacher Guide.
                    material_file=None,
                    material_text="",
                )

                messages.success(
                    request,
                    "Annual lesson plan saved successfully.",
                )

                return redirect(
                    "annual-lesson-plan-pdf",
                    annual.id,
                )

            except Exception as exc:

                print(
                    "[ANNUAL SAVE ERROR]",
                    repr(exc),
                )

                messages.error(
                    request,
                    f"Annual lesson plan save failed: {exc}",
                )

    # =========================================================
    # FINAL RENDER
    # =========================================================
    if plan is None:

        plan = {
            "teacher_name": (
                getattr(
                    user,
                    "get_full_name",
                    lambda: "",
                )()
                or getattr(
                    user,
                    "username",
                    "",
                )
                or ""
            ),
            "school_name": school_name,
            "academic_year": academic_year,
            "subject": (
                subject.name
                if subject
                else ""
            ),
            "subject_id": (
                subject.id
                if subject
                else ""
            ),
            "grade": grade,
            "classroom": getattr(
                classroom,
                "name",
                "",
            ),
            "classroom_id": (
                classroom.id
                if classroom
                else ""
            ),
            "topic": topic,
            "general_objectives": general_objectives,
            "units_topics": json.dumps(
                row_dicts,
                ensure_ascii=False,
            ) if row_dicts else "",
            "rows": row_dicts,
            "periods_year": periods_year,
            "periods_week": periods_week,
            "duration": duration,
            "methodology": methodology,
            "resources": resources,
            "evaluation": evaluation,
            "ai_used": False,
        }

    # ============================================================
    # ANNUAL SIGNATURE NAMES FROM DATABASE
    # ============================================================

    # H/Dep't Name:
    # Selected Subject -> Department -> head_name
    department_head_name = ""

    try:
        if subject is not None:
            selected_department = getattr(
                subject,
                "department",
                None,
            )

            if selected_department is not None:
                department_head_name = str(
                    getattr(
                        selected_department,
                        "head_name",
                        "",
                    )
                    or ""
                ).strip()
    except Exception as exc:
        print(
            "[ANNUAL DEPARTMENT HEAD ERROR]",
            repr(exc),
        )

    # V/Dir. Name:
    # SchoolSetting -> vda_name
    vda_name = ""

    try:
        school_setting = (
            SchoolSetting.objects
            .filter(school__isnull=False)
            .order_by("-updated_at")
            .first()
        )

        if school_setting is not None:
            vda_name = str(
                getattr(
                    school_setting,
                    "vda_name",
                    "",
                )
                or ""
            ).strip()
    except Exception as exc:
        print(
            "[ANNUAL VDA ERROR]",
            repr(exc),
        )

    return render(
        request,
        "professional/annual_lesson_plan.html",
        {
            "subjects": subjects,
            "classrooms": classrooms,
            "plan": plan,
                "department_head_name": department_head_name,
                "vda_name": vda_name,        },
    )



# RESTORED URL SYMBOL -- DO NOT REMOVE
# CPDReportView restored from views.py.BEFORE_MISSING_LESSON_PLAN_LIST_REPAIR_20260920_044234

class CPDView(APIView):
    permission_classes = [IsTeacher]
    def get(self, request):
        return Response(CPDSerializer(CPD.objects.filter(teacher=request.user), many=True).data)
    def post(self, request):
        serializer = CPDSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(CPDSerializer(serializer.save(teacher=request.user)).data, status=201)



# RESTORED URL SYMBOL -- DO NOT REMOVE
# annual_lesson_plan_pdf restored from views.py.BEFORE_MISSING_LESSON_PLAN_LIST_REPAIR_20260920_044234
def annual_lesson_plan_pdf(request, pk):
    plan = get_object_or_404(
        AnnualLessonPlan.objects.select_related(
            "subject",
            "classroom",
        ),
        id=pk,
        teacher=request.user,
    )

    pdf_bytes = build_annual(
        plan,
        request.user,
    )

    response = FileResponse(
        __import__("io").BytesIO(pdf_bytes),
        as_attachment=True,
        filename=f"Annual_Lesson_Plan_{pk}.pdf",
        content_type="application/pdf",
    )
    response["Content-Disposition"] = (
        f'attachment; filename="Annual_Lesson_Plan_{pk}.pdf"'
    )
    return response



# RESTORED URL SYMBOL -- DO NOT REMOVE
# cpd_list restored from views.py.BEFORE_MISSING_LESSON_PLAN_LIST_REPAIR_20260920_044234
@role_required("TEACHER", "ADMIN")
def cpd_list(request):
    """
    Teacher: CPD mataa isaa qofa.
    Admin: CPD hunda.
    CPD haaraa galmeessuun Teacher qofaaf.
    """
    is_admin = (
        request.user.is_superuser
        or getattr(request.user, "role", None) == "ADMIN"
    )

    if request.method == "POST":
        if is_admin:
            raise PermissionDenied(
                "Admin CPD haaraa maqaa isaatiin galmeessuu hin danda'u."
            )

        title = request.POST.get("title", "").strip()
        description = request.POST.get("description", "").strip()
        month = request.POST.get("month", "").strip()
        hours = request.POST.get("hours", "0").strip()
        status = request.POST.get("status", "Pending").strip()

        if not title:
            messages.error(request, "CPD title is required.")
            return redirect("cpd-list")

        if not description:
            messages.error(request, "CPD description is required.")
            return redirect("cpd-list")

        if not month:
            messages.error(request, "CPD month is required.")
            return redirect("cpd-list")

        try:
            hours = int(hours)
        except (TypeError, ValueError):
            hours = 0

        hours = max(0, hours)

        if status not in ["Pending", "Completed"]:
            status = "Pending"

        CPD.objects.create(
            teacher=request.user,
            title=title,
            description=description,
            month=month,
            hours=hours,
            status=status,
        )

        messages.success(request, "CPD activity saved successfully.")
        return redirect("cpd-list")

    if is_admin:
        cpds = CPD.objects.select_related("teacher").all().order_by(
            "-created_at"
        )
    else:
        cpds = CPD.objects.filter(
            teacher=request.user
        ).order_by("-created_at")

    return render(
        request,
        "professional/cpd.html",
        {"cpds": cpds},
    )





# RESTORED URL SYMBOL -- DO NOT REMOVE
# lesson_plan_generator restored from views.py.BEFORE_MISSING_LESSON_PLAN_LIST_REPAIR_20260920_044234
def extract_section(text, start_label, end_labels=None):
    """
    Extract one labelled section from AI-generated lesson-plan text.
    Safe when AI output is missing or labels are incomplete.
    """
    text = str(text or "")
    start_label = str(start_label or "").strip()
    end_labels = end_labels or []

    if not text or not start_label:
        return ""

    pattern = re.compile(
        rf"(?im)^\s*{re.escape(start_label)}\s*:?\s*"
    )

    match = pattern.search(text)
    if not match:
        return ""

    start_pos = match.end()

    end_pos = len(text)

    for label in end_labels:
        if not label:
            continue

        end_pattern = re.compile(
            rf"(?im)^\s*{re.escape(label)}\s*:?\s*"
        )

        end_match = end_pattern.search(text, start_pos)

        if end_match:
            end_pos = min(end_pos, end_match.start())

    return text[start_pos:end_pos].strip()

def _fallback_daily(
    topic,
    subject="",
    grade="",
    period_duration=45,
):
    """
    AI yoo hin jirre Daily Lesson Plan guutuuf fallback.

    IMPORTANT:
    This signature matches the current lesson_plan_generator call:
        _fallback_daily(
            subtopic or unit,
            subject.name,
            grade,
            period_duration,
        )
    """

    topic = str(topic or "").strip()
    subject = str(subject or "").strip()
    grade = str(grade or "").strip()

    try:
        period_duration = int(period_duration or 45)
    except (TypeError, ValueError):
        period_duration = 45

    period_duration = max(1, period_duration)

    lesson_topic = topic or "Lesson topic"

    intro = max(1, round(period_duration * 0.10))
    presentation = max(1, round(period_duration * 0.55))
    stabilization = max(1, round(period_duration * 0.20))
    evaluation = period_duration - intro - presentation - stabilization

    if evaluation < 1:
        evaluation = 1
        stabilization = max(1, period_duration - intro - presentation - evaluation)

    total = intro + presentation + stabilization + evaluation

    if total != period_duration:
        evaluation += period_duration - total

    objectives = (
        "At the end of the lesson, learners will be able to:\n"
        f"1. Define and explain {lesson_topic}.\n"
        f"2. Identify the main concepts related to {lesson_topic}.\n"
        f"3. Apply the concepts of {lesson_topic} in appropriate classroom exercises.\n"
        f"4. Demonstrate understanding of {lesson_topic} through relevant questions or tasks."
    )

    teacher_activity = (
        f"INTRODUCTION ({intro} minutes):\n"
        f"• Introduce {lesson_topic} and connect it with learners' prior knowledge.\n"
        "• Ask short introductory questions.\n\n"

        f"PRESENTATION ({presentation} minutes):\n"
        f"• Explain the key concepts of {lesson_topic}.\n"
        "• Give relevant examples and demonstrations.\n"
        "• Ask guiding questions and check understanding.\n\n"

        f"STABILIZATION ({stabilization} minutes):\n"
        f"• Provide guided exercises related to {lesson_topic}.\n"
        "• Monitor learners' work and correct misconceptions.\n"
        "• Give feedback and additional support where necessary.\n\n"

        f"EVALUATION ({evaluation} minutes):\n"
        f"• Ask questions and give short tasks on {lesson_topic}.\n"
        "• Check achievement of the objectives.\n"
        "• Correct errors and summarize the main points."
    )

    student_activity = (
        f"INTRODUCTION ({intro} minutes):\n"
        f"• Recall prior knowledge related to {lesson_topic}.\n"
        "• Respond to introductory questions.\n\n"

        f"PRESENTATION ({presentation} minutes):\n"
        f"• Listen to the explanation of {lesson_topic}.\n"
        "• Observe examples and ask or answer questions.\n"
        "• Participate in discussion and note important points.\n\n"

        f"STABILIZATION ({stabilization} minutes):\n"
        f"• Complete guided and individual exercises on {lesson_topic}.\n"
        "• Discuss answers with peers.\n"
        "• Correct mistakes using teacher feedback.\n\n"

        f"EVALUATION ({evaluation} minutes):\n"
        f"• Answer assessment questions on {lesson_topic}.\n"
        "• Demonstrate understanding through the assigned task.\n"
        "• Reflect on the learning."
    )

    teaching_aids = (
        f"• Textbook/material covering {lesson_topic}\n"
        "• Teacher's Guide\n"
        "• Blackboard/whiteboard and marker/chalk\n"
        f"• Relevant examples, diagrams or worksheets for {lesson_topic}"
    )

    assessment = (
        f"• Oral questions on {lesson_topic}.\n"
        f"• Short written/class exercise related to {lesson_topic}.\n"
        f"• Observation of learners while applying {lesson_topic}.\n"
        f"• Exit question checking understanding of {lesson_topic}."
    )

    homework = (
        f"Review {lesson_topic} and complete a short exercise "
        f"directly related to {lesson_topic}."
    )

    reflection = (
        "Remedial action: Support learners who did not achieve the objectives.\n"
        "Enrichment action: Give additional challenging tasks to learners "
        "who achieved the objectives.\n"
        "Teacher reflection: Review learner participation, understanding "
        "and the effectiveness of the lesson activities."
    )

    return {
        "date": "",
        "unit": topic,
        "subtopic": topic,
        "objectives": objectives,
        "specific_objective": objectives,
        "teaching_method": (
            "Explanation, questioning, discussion, demonstration, "
            "guided practice and individual practice."
        ),
        "teaching_aid": teaching_aids,
        "teaching_aids": teaching_aids,
        "evaluation": assessment,
        "assessment": assessment,
        "homework": homework,
        "reflection": reflection,
        "activity": teacher_activity,
        "teacher_activity": teacher_activity,
        "student_activity": student_activity,
        "phases": teacher_activity,
    }

def lesson_plan_generator(request):
    user = _teacher(request)

    subjects = Subject.objects.all().order_by("name")

    # DAILY ONLY:
    # Grade dropdown is populated directly from Grade model.
    grades = (
        Grade.objects
        .all()
        .order_by("name")
    )
    if request.method == "GET":
        subject = subjects.first()

    classrooms = (
        ClassRoom.objects
        .select_related("grade", "school", "homeroom_teacher")
        .all()
        .order_by("grade__name", "name")
    )

    # =========================================================
    # SCHOOL / SETTINGS
    # =========================================================
    school = (
        School.objects
        .order_by("-created_at")
        .first()
    )

    school_setting = (
        SchoolSetting.objects
        .select_related("school")
        .order_by("-updated_at")
        .first()
    )

    if school_setting and school_setting.school:
        school = school_setting.school

    school_name = (
        getattr(school, "school_name", "")
        or "AMBO IFA BORU SPECIAL BOARDING SECONDARY SCHOOL"
    )

    school_address = (
        getattr(school_setting, "address", "")
        or getattr(school, "address", "")
        or ""
    )

    school_phone = (
        getattr(school_setting, "phone", "")
        or getattr(school, "phone", "")
        or ""
    )

    school_email = (
        getattr(school_setting, "email", "")
        or getattr(school, "email", "")
        or ""
    )

    school_motto = getattr(school, "motto", "") or ""

    # =========================================================
    # V/D/A/A NAME
    # SOURCE: SchoolSetting.vda_name
    # =========================================================
    vda_name = (
        getattr(school_setting, "vda_name", "")
        if school_setting
        else ""
    ) or ""

    # =========================================================
    # ACTIVE ACADEMIC YEAR
    # =========================================================
    academic_year_obj = (
        AcademicYear.objects
        .filter(is_active=True)
        .order_by("-start_date")
        .first()
    )

    default_academic_year = (
        academic_year_obj.name
        if academic_year_obj
        else ""
    )

    # =========================================================
    # TEACHER DATA
    # =========================================================
    teacher_name = (
        getattr(user, "get_full_name", lambda: "")()
        or getattr(user, "username", "")
    )

    teacher_profile = (
        Teacher.objects
        .filter(user=user)
        .first()
    )

    if teacher_profile:
        profile_name = getattr(
            teacher_profile,
            "name",
            "",
        )

        if profile_name:
            teacher_name = profile_name

    # =========================================================
    # DEPARTMENT HEAD
    # SOURCE:
    # Selected Subject -> Department -> head_name
    # =========================================================
    department_head_name = ""

    subject_id = (request.POST.get("subject") or "").strip()

    if subject_id.isdigit():
        selected_subject = (
            Subject.objects
            .select_related("department")
            .filter(id=int(subject_id))
            .first()
        )

        if selected_subject and selected_subject.department:
            department_head_name = (
                getattr(
                    selected_subject.department,
                    "head_name",
                    "",
                )
                or ""
            ).strip()

    # =========================================================
    # DEFAULT VALUES
    # =========================================================
    lesson = None

    week_start = request.POST.get(
        "week_start",
        "",
    ).strip()

    week_end = request.POST.get(
        "week_end",
        "",
    ).strip()

    section = request.POST.get(
        "section",
        "",
    ).strip()

    # =========================================================
    # WEEK DATES
    # =========================================================
    # If Week Start is selected, automatically prepare
    # Monday-Friday dates for the lesson-plan form.
    if week_start:
        from datetime import timedelta

        try:
            week_start_date = parse_date(week_start)
        except Exception:
            week_start_date = None
    else:
        week_start_date = None

    academic_year = (
        request.POST.get(
            "academic_year",
            "",
        ).strip()
        or default_academic_year
    )

    page_number = (
        request.POST.get(
            "page_number",
            "1",
        ).strip()
        or "1"
    )

    total_pages = request.POST.get(
        "total_pages",
        "",
    ).strip()

    # =========================================================
    # DAYS
    # =========================================================
    days = [
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
    ]

    weekly_data = {}

    for day in days:
        weekly_data[day] = {
            "date": "",
            "unit": "",
            "subtopic": "",
            "objectives": "",
            "phases": "",
            "teacher_activity": "",
            "teacher_introduction": "",
            "teacher_presentation": "",
            "teacher_stabilization": "",
            "teacher_evaluation": "",

            "student_activity": "",
            "student_introduction": "",
            "student_presentation": "",
            "student_stabilization": "",
            "student_evaluation": "",
            "teaching_aids": "",
            "assessment": "",
            "homework": "",
            "reflection": "",
        }

    # Fill Monday-Friday dates from Week Start.
    if week_start_date:
        from datetime import timedelta

        monday_date = week_start_date - timedelta(
            days=week_start_date.weekday()
        )

        for index, day in enumerate(days):
            weekly_data[day]["date"] = (
                monday_date + timedelta(days=index)
            ).isoformat()

    # =========================================================
    # POST
    # =========================================================
    if request.method == "POST":

        print("DEBUG SECTION POST =", repr(request.POST.get("section")))
        print("DEBUG POST KEYS HAS SECTION =", "section" in request.POST)

        subject_id = request.POST.get(
            "subject",
            "",
        ).strip()

        classroom_id = request.POST.get(
            "classroom",
            "",
        ).strip()

        if not subject_id.isdigit():
            messages.error(
                request,
                "Please select a subject before generating the lesson plan.",
            )
            return redirect("lesson-plan-generator")

        subject = get_object_or_404(
            Subject,
            id=int(subject_id),
        )

        classroom = None

        if classroom_id and str(classroom_id).isdigit():

            classroom = get_object_or_404(

                ClassRoom.objects.select_related(

                    "grade",

                    "school",

                ),

                id=int(classroom_id),

            )

        else:

            classroom = classrooms.first()


        if classroom is None:

            messages.error(

                request,

                "Please select a classroom before generating the lesson plan.",

            )

            return redirect("lesson-plan-generator")


        grade_obj = getattr(
            classroom,
            "grade",
            None,
        )

        grade = (
            getattr(
                grade_obj,
                "name",
                "",
            )
            or str(grade_obj or "")
        )

        # =====================================================
        # LOAD EACH DAY FROM POST
        # =====================================================
        for day in days:
            unit = request.POST.get(
                f"{day}_unit",
                "",
            ).strip()

            subtopic = request.POST.get(
                f"{day}_subtopic",
                "",
            ).strip()

            objectives = request.POST.get(
                f"{day}_objectives",
                "",
            ).strip()

            # Specific objectives MUST depend on the sub-topic.
            # Never keep objectives when sub-topic is empty.
            if not subtopic:
                objectives = ""

            weekly_data[day]["unit"] = unit
            weekly_data[day]["subtopic"] = subtopic
            weekly_data[day]["objectives"] = objectives

            weekly_data[day]["date"] = (
                request.POST.get(f"{day}_date")
                or request.POST.get("date")
                or weekly_data[day].get("date")
                or ""
            ).strip()

            weekly_data[day]["teacher_activity"] = request.POST.get(
                f"{day}_teacher_activity",
                "",
            ).strip()

            weekly_data[day]["student_activity"] = request.POST.get(
                f"{day}_student_activity",
                "",
            ).strip()

            weekly_data[day]["teaching_aids"] = request.POST.get(
                f"{day}_teaching_aids",
                "",
            ).strip()

            weekly_data[day]["assessment"] = request.POST.get(
                f"{day}_assessment",
                "",
            ).strip()

            weekly_data[day]["homework"] = request.POST.get(
                f"{day}_homework",
                "",
            ).strip()

            weekly_data[day]["reflection"] = request.POST.get(
                f"{day}_reflection",
                "",
            ).strip()


        # =====================================================
        # HARD EMPTY-DAY GUARD
        # =====================================================
        # A Daily/Weekly Lesson Plan day without a sub-topic
        # must NEVER receive AI-generated lesson activity.
        # This especially prevents Friday from inheriting or
        # generating Introduction/Presentation/etc.
        # =====================================================
        for day in days:
            current = weekly_data[day]

            if not (current.get("subtopic") or "").strip():
                current["unit"] = ""
                current["subtopic"] = ""
                current["objectives"] = ""
                current["teacher_activity"] = ""
                current["student_activity"] = ""
                current["teaching_aids"] = ""
                current["assessment"] = ""
                current["homework"] = ""
                current["reflection"] = ""
                current["phases"] = ""

                current["teacher_introduction"] = ""
                current["teacher_presentation"] = ""
                current["teacher_stabilization"] = ""
                current["teacher_evaluation"] = ""

                current["student_introduction"] = ""
                current["student_presentation"] = ""
                current["student_stabilization"] = ""
                current["student_evaluation"] = ""
        # =====================================================
        # EXISTING DAILY LESSON PLANS
        # =====================================================
        # IMPORTANT:
        # DO NOT load old LessonPlan content into weekly_data.
        #
        # Each POST must use only the current Monday-Friday
        # values submitted by the teacher.
        #
        # This prevents an empty day's sub-topic from inheriting
        # an old sub-topic/topic from a previous lesson.
        # =====================================================

        # =====================================================
        # COMMON CONTENT
        # =====================================================
        common_teacher_activity = (
            "INTRODUCTION:\n"
            "• Greet learners and create a positive learning environment.\n"
            "• Check attendance and readiness for learning.\n"
            "• Review prior knowledge related to the lesson.\n"
            "• Introduce the topic and connect it with learners' experience.\n"
            "• State the lesson objectives clearly.\n\n"

            "PRESENTATION:\n"
            "• Present the new concept clearly and systematically.\n"
            "• Explain key ideas using examples and demonstrations.\n"
            "• Ask guiding and probing questions.\n"
            "• Check learners' understanding during presentation.\n"
            "• Use appropriate teaching materials and local examples.\n\n"

            "STABILIZATION:\n"
            "• Provide guided and independent practice.\n"
            "• Monitor individual and group activities.\n"
            "• Identify and correct misconceptions.\n"
            "• Provide constructive feedback and support.\n"
            "• Encourage participation from all learners.\n\n"

            "EVALUATION:\n"
            "• Ask oral or written assessment questions.\n"
            "• Check achievement of the stated objectives.\n"
            "• Give immediate feedback and correction.\n"
            "• Summarize the main points of the lesson.\n"
            "• Assign appropriate follow-up work where necessary."
        )

        common_student_activity = (
            "INTRODUCTION:\n"
            "• Respond to greetings and prepare for learning.\n"
            "• Recall and share previous knowledge.\n"
            "• Participate in introductory questions and discussion.\n"
            "• Listen to the lesson objectives.\n\n"

            "PRESENTATION:\n"
            "• Listen actively to the explanation.\n"
            "• Observe examples and demonstrations.\n"
            "• Take relevant notes.\n"
            "• Ask and answer questions.\n"
            "• Participate in discussion and learning activities.\n\n"

            "STABILIZATION:\n"
            "• Practice the new concept individually or in groups.\n"
            "• Complete assigned exercises.\n"
            "• Discuss answers with peers.\n"
            "• Ask questions when clarification is needed.\n"
            "• Use feedback to improve their work.\n\n"

            "EVALUATION:\n"
            "• Answer oral and written questions.\n"
            "• Demonstrate understanding of the lesson.\n"
            "• Complete the assessment activity.\n"
            "• Correct mistakes based on feedback.\n"
            "• Reflect on what they have learned."
        )

        common_teaching_aids = (
            "• Textbook\n"
            "• Teacher's Guide\n"
            "• Whiteboard / Blackboard\n"
            "• Marker / Chalk\n"
            "• Charts / Posters\n"
            "• Pictures / Diagrams\n"
            "• Worksheets / Handouts\n"
            "• Locally available materials\n"
            "• Projector / Digital resources, if available"
        )
        # =====================================================
        # DYNAMIC PHASE TIME DIVISION
        # =====================================================
        # Calculate lesson phase times BEFORE building the AI prompt.

        period_duration = int(
            request.POST.get("period_duration", 45) or 45
        )

        intro = max(1, round(period_duration * 0.10))

        presentation = max(
            1,
            round(period_duration * 0.55)
        )

        stabilization = max(
            1,
            round(period_duration * 0.20)
        )

        evaluation = max(
            1,
            period_duration
            - intro
            - presentation
            - stabilization
        )

        # Safety check: total must equal selected period duration
        total_phase_time = (
            intro
            + presentation
            + stabilization
            + evaluation
        )

        if total_phase_time != period_duration:
            evaluation += period_duration - total_phase_time

        # =====================================================
        # AI GENERATION
        # Generate complete, topic-specific weekly lesson-plan
        # content for every day.
        # =====================================================
        period_duration = int(
            request.POST.get("period_duration", 45) or 45
        )

        if request.POST.get("generate_ai"):
            for day in days:
                current = weekly_data[day]

                # IMPORTANT:
                # The exact daily SUB-TOPIC is the primary source of generated content.
                # Never let the Unit/Main Topic replace the day's sub-topic.
                unit = (current.get("unit") or "").strip()
                subtopic = (current.get("subtopic") or "").strip()

                if not subtopic:
                    continue

                topic = subtopic
                print(f"[AI DEBUG] day={day} unit={unit!r} subtopic={subtopic!r}")

                if not topic:
                    continue

                prompt = f"""
Create a complete, practical and classroom-ready daily lesson
plan for an Ethiopian secondary school.

Subject: {subject.name}
Grade: {grade}
Unit / Main Topic: {unit}
EXACT DAILY SUB-TOPIC: {subtopic}
Specific Objectives: {current["objectives"]}

IMPORTANT:
This is ONE specific day of a Monday-Friday weekly lesson plan.
Generate content ONLY for the EXACT DAILY SUB-TOPIC above.
Do not generate content for the Unit/Main Topic generally.
Do not reuse objectives, activities, examples, assessment, homework,
or teaching aids from another day.
The exact daily sub-topic must appear naturally in the objectives,
teacher activity, student activity, assessment and homework.

IMPORTANT OBJECTIVE RULES:
- The Sub-topic is the primary source for the specific objectives.
- Every specific objective MUST directly match the exact Sub-topic.
- Do NOT create generic objectives.
- Do NOT use objectives from another day.
- Do NOT use objectives from the Unit/Main Topic when they do not match the Sub-topic.
- If the Sub-topic is empty, return an empty SPECIFIC_OBJECTIVES section.
- Write 3-5 measurable learner outcomes only when a Sub-topic is provided.
Period Duration: {period_duration} minutes

The lesson MUST fit exactly within {period_duration} minutes.
Use this approximate time distribution:
- Introduction: approximately {intro} minutes
- Presentation: approximately {presentation} minutes
- Stabilization: approximately {stabilization} minutes
- Evaluation: approximately {evaluation} minutes
- The four phases together MUST equal exactly {period_duration} minutes

Do not use a fixed 45-minute assumption.
Do not generate fixed "5, 30, 5, 5" timing.
All activities must be realistic for the selected period duration.


Return ONLY the following sections:

SPECIFIC_OBJECTIVES:
Generate the complete specific-objectives section dynamically from the EXACT DAILY SUB-TOPIC below.

Unit/Main Topic: {unit}
EXACT DAILY SUB-TOPIC: {subtopic}

Requirements:
- The exact daily sub-topic is the PRIMARY source for every objective.
- Generate 3-5 measurable, learner-centred and professionally written objectives.
- Begin with exactly:
  At the end of the lesson, learners will be able to:
- After that sentence, provide 3-5 numbered, complete objectives.
- Every objective MUST be a complete grammatical sentence.
- Every objective MUST be directly derived from the exact daily sub-topic.
- Every objective MUST explicitly name the actual daily sub-topic or use a precise
  subject-specific term that clearly refers to it.
- Use measurable action verbs appropriate to the subject and sub-topic.
- Objectives must be specific enough to be assessed.
- Do NOT generate generic objectives.
- Do NOT use "the topic", "this topic", "the lesson", or vague wording when
  the actual sub-topic can be named.
- Do NOT use objectives from the Unit/Main Topic unless they directly match
  the exact daily sub-topic.
- Do NOT copy objectives from another day.
- Do NOT invent a different topic.
- Do NOT return only the introductory sentence.
- The introductory sentence MUST be followed by 3-5 complete objectives.
- Objectives must reflect the actual content of the exact daily sub-topic,
  not a generic hard-coded template.
- For Mathematics, use calculation, comparison, worked examples, problem
  solving or verification when appropriate to the actual sub-topic.
- For Languages, use appropriate reading, vocabulary, grammar, speaking,
  listening, writing or comprehension outcomes when appropriate.
- For Science, use appropriate observation, experiment, evidence,
  classification, diagram or explanation outcomes when appropriate.
- For Social Studies, Geography, History or Civics, use appropriate
  interpretation, comparison, source, map, timeline, case-study or
  discussion outcomes when appropriate.

Required output structure:
At the end of the lesson, learners will be able to:
1. [complete objective derived directly from the exact daily sub-topic]
2. [complete objective derived directly from the exact daily sub-topic]
3. [complete objective derived directly from the exact daily sub-topic]
4. [complete objective derived directly from the exact daily sub-topic]
5. [optional fifth objective when pedagogically appropriate]

IMPORTANT:
Never output the bracketed placeholder text above. Replace it with real
objectives generated dynamically from {subtopic}.

TEACHER_ACTIVITY:
- Introduction
- Presentation
- Stabilization
- Evaluation

STUDENT_ACTIVITY:
- Introduction
- Presentation
- Stabilization
- Evaluation

TEACHING_AIDS:
- List ONLY teaching materials and aids genuinely useful for this exact sub-topic.
- Remove generic materials that do not support the lesson.
- Add subject-specific materials, specimens, models, apparatus, maps, charts, examples, manipulatives, digital resources or other aids when they are genuinely needed.

ASSESSMENT:
- Give practical, topic-specific assessment methods/questions directly linked to the objectives.

HOMEWORK:
- Give concise homework directly related to the exact sub-topic and lesson objectives.

REFLECTION:
- Remedial action
- Enrichment action
- Teacher reflection

CRITICAL CONTENT RULES:
1. The exact sub-topic is the PRIMARY source for all generated content.
2. Do NOT copy generic activities from another subject, topic or sub-topic.
3. Teacher activities must describe what the teacher actually does for THIS sub-topic.
4. Student activities must describe what students actually do for THIS sub-topic.
5. Teacher activity and student activity must NOT simply repeat each other.
6. Remove any activity that does not directly support the sub-topic or objectives.
7. Add an activity when it is pedagogically necessary for teaching the sub-topic.
8. Teaching aids must be selected specifically for the sub-topic; do not automatically include textbook, whiteboard, chart, projector, etc. unless they are useful.
9. For practical subjects, include appropriate practical work, demonstrations, calculations, experiments, observations, classification, drawing, problem solving or other relevant tasks when needed.
10. For language subjects, use appropriate reading, vocabulary, grammar, speaking, listening, writing or comprehension activities according to the sub-topic.
11. For mathematics, include relevant worked examples, guided practice, problem solving and verification when appropriate.
12. For science, include relevant observation, experiment, apparatus, specimen, diagram or evidence-based reasoning when appropriate.
13. For social studies/geography/history/civics, use relevant maps, sources, timelines, case studies, discussion, interpretation or comparison when appropriate.
14. Use realistic Ethiopian secondary-school classroom practice.
15. Use clear, professional English.
16. Keep all activities concise enough to fit a printed weekly lesson-plan table.
17. Do not use Markdown tables.
18. Do not include explanations outside the requested sections.
19. Never invent unrelated activities merely to fill space.
20. The lesson MUST fit exactly within {period_duration} minutes.
21. Use this approximate time distribution:
   - Introduction: approximately {intro} minutes
   - Presentation: approximately {presentation} minutes
   - Stabilization: approximately {stabilization} minutes
   - Evaluation: approximately {evaluation} minutes
22. The four phases together MUST equal exactly {period_duration} minutes.
23. Do not use a fixed 45-minute assumption.
24. Do not generate fixed "5, 30, 5, 5" timing.
25. All activities must be realistic for the selected period duration.

Use exactly these labels:
SPECIFIC_OBJECTIVES:
TEACHER_ACTIVITY:
STUDENT_ACTIVITY:
TEACHING_AIDS:
ASSESSMENT:
HOMEWORK:
REFLECTION:
"""

                ai_text = _ai_generate(prompt)

                if not ai_text:
                    fallback = _fallback_daily(
                        subtopic or unit,
                        subject.name,
                        grade,
                        period_duration,
                    )

                    current["objectives"] = fallback.get("objectives", "")
                    current["teacher_activity"] = fallback.get("teacher_activity", "")
                    current["student_activity"] = fallback.get("student_activity", "")
                    current["teaching_aids"] = fallback.get("teaching_aids", "")
                    current["assessment"] = fallback.get("assessment", "")
                    current["homework"] = fallback.get("homework", "")
                    current["reflection"] = fallback.get("reflection", "")
                    current["phases"] = fallback.get("phases", "")

                    teacher_text = current["teacher_activity"] or ""
                    student_text = current["student_activity"] or ""

                    current["teacher_introduction"] = extract_section(
                        teacher_text,
                        "INTRODUCTION",
                        ["PRESENTATION", "STABILIZATION", "EVALUATION"],
                    )
                    current["teacher_presentation"] = extract_section(
                        teacher_text,
                        "PRESENTATION",
                        ["STABILIZATION", "EVALUATION"],
                    )
                    current["teacher_stabilization"] = extract_section(
                        teacher_text,
                        "STABILIZATION",
                        ["EVALUATION"],
                    )
                    current["teacher_evaluation"] = extract_section(
                        teacher_text,
                        "EVALUATION",
                        [],
                    )

                    current["student_introduction"] = extract_section(
                        student_text,
                        "INTRODUCTION",
                        ["PRESENTATION", "STABILIZATION", "EVALUATION"],
                    )
                    current["student_presentation"] = extract_section(
                        student_text,
                        "PRESENTATION",
                        ["STABILIZATION", "EVALUATION"],
                    )
                    current["student_stabilization"] = extract_section(
                        student_text,
                        "STABILIZATION",
                        ["EVALUATION"],
                    )
                    current["student_evaluation"] = extract_section(
                        student_text,
                        "EVALUATION",
                        [],
                    )

                    continue

                # ---------------------------------------------
                # Parse AI sections robustly
                # ---------------------------------------------
                labels = [
                    "SPECIFIC_OBJECTIVES",
                    "TEACHER_ACTIVITY",
                    "STUDENT_ACTIVITY",
                    "TEACHING_AIDS",
                    "ASSESSMENT",
                    "HOMEWORK",
                    "REFLECTION",
                ]

                current["objectives"] = extract_section(
                    ai_text,
                    "SPECIFIC_OBJECTIVES",
                    labels[1:],
                )

                # Keep a clear objective heading while keeping objectives
                # fully AI-generated and specific to the selected sub-topic.
                if current["objectives"].strip():
                    current["objectives"] = (
                        "At the end of the lesson, learners will be able to:\n"
                        + current["objectives"].strip()
                    )
                # =====================================================
                current["teacher_activity"] = extract_section(
                    ai_text,
                    "TEACHER_ACTIVITY",
                    labels[2:],
                )
                # ---------------------------------------------
                # Split TEACHER_ACTIVITY into four phases
                # ---------------------------------------------
                teacher_text = current.get("teacher_activity", "") or ""

                current["teacher_introduction"] = extract_section(
                    teacher_text,
                    "Introduction",
                    ["Presentation", "Stabilization", "Evaluation"],
                )

                current["teacher_presentation"] = extract_section(
                    teacher_text,
                    "Presentation",
                    ["Stabilization", "Evaluation"],
                )

                current["teacher_stabilization"] = extract_section(
                    teacher_text,
                    "Stabilization",
                    ["Evaluation"],
                )

                current["teacher_evaluation"] = extract_section(
                    teacher_text,
                    "Evaluation",
                    [],
                )

                current["student_activity"] = extract_section(
                    ai_text,
                    "STUDENT_ACTIVITY",
                    labels[3:],
                )
                # ---------------------------------------------
                # Split STUDENT_ACTIVITY into four phases
                # ---------------------------------------------
                student_text = current.get("student_activity", "") or ""

                current["student_introduction"] = extract_section(
                    student_text,
                    "Introduction",
                    ["Presentation", "Stabilization", "Evaluation"],
                )

                current["student_presentation"] = extract_section(
                    student_text,
                    "Presentation",
                    ["Stabilization", "Evaluation"],
                )

                current["student_stabilization"] = extract_section(
                    student_text,
                    "Stabilization",
                    ["Evaluation"],
                )

                current["student_evaluation"] = extract_section(
                    student_text,
                    "Evaluation",
                    [],
                )

                current["teaching_aids"] = extract_section(
                    ai_text,
                    "TEACHING_AIDS",
                    labels[4:],
                )

                current["assessment"] = extract_section(
                    ai_text,
                    "ASSESSMENT",
                    labels[5:],
                )

                current["homework"] = extract_section(
                    ai_text,
                    "HOMEWORK",
                    labels[6:],
            )
            
            current["reflection"] = extract_section(
            ai_text,
            "REFLECTION",
            [],
            )
            
                                    # Keep AI-generated objectives specific to this sub-topic.
        # Never replace valid generated objectives with generic text.

        # Keep AI-generated objectives specific to this sub-topic.
        # Fallback content is generated safely for each day.

        for day in days:
            current = weekly_data[day]
            subtopic = (current.get("subtopic") or "").strip()

        if subtopic:
            if not current.get("teacher_introduction"):
                current["teacher_introduction"] = (
                    f"Teacher reviews prior knowledge related to {subtopic}, "
                    f"introduces the lesson and states the objectives."
            )

            if not current.get("teacher_presentation"):
                current["teacher_presentation"] = (
                    f"Teacher explains {subtopic} using clear explanations "
                    f"and relevant examples."
            )

            if not current.get("teacher_stabilization"):
                current["teacher_stabilization"] = (
                    f"Teacher guides students to practise {subtopic} "
                    f"and gives feedback."
            )

            if not current.get("teacher_evaluation"):
                current["teacher_evaluation"] = (
                    f"Teacher evaluates understanding of {subtopic} "
                    f"using questions and a short task."
            )

            if not current.get("student_introduction"):
                current["student_introduction"] = (
                    f"Students recall prior knowledge about {subtopic} "
                    f"and respond to introductory questions."
            )

            if not current.get("student_presentation"):
                current["student_presentation"] = (
                    f"Students listen to the explanation of {subtopic}, "
                    f"observe examples and participate in discussion."
            )

            if not current.get("student_stabilization"):
                current["student_stabilization"] = (
                    f"Students practise {subtopic} through assigned "
                    f"individual or group activities."
            )

            if not current.get("student_evaluation"):
                current["student_evaluation"] = (
                    f"Students answer questions and complete a short "
                    f"task demonstrating understanding of {subtopic}."
            )
        for day in days:
            current = weekly_data[day]
            subtopic = (current.get("subtopic") or "").strip()

            # -------------------------------------------------
            # EMPTY DAY: no sub-topic => keep the whole day blank
            # -------------------------------------------------
            if not subtopic:
                current["unit"] = ""
                current["subtopic"] = ""
                current["objectives"] = ""
                current["teacher_activity"] = ""
                current["student_activity"] = ""
                current["teaching_aids"] = ""
                current["assessment"] = ""
                current["homework"] = ""
                current["reflection"] = ""
                current["phases"] = ""

                current["teacher_introduction"] = ""
                current["teacher_presentation"] = ""
                current["teacher_stabilization"] = ""
                current["teacher_evaluation"] = ""

                current["student_introduction"] = ""
                current["student_presentation"] = ""
                current["student_stabilization"] = ""
                current["student_evaluation"] = ""

                continue

               # -------------------------------------------------
               # Only days with a sub-topic continue to AI/fallback
               # -------------------------------------------------

            # ============================================================
            # ============================================================
            # SPECIFIC OBJECTIVES
            # Must come from the selected SUB-TOPIC.
            # ============================================================
            subtopic = (current.get("subtopic") or "").strip()
            objectives = (current.get("objectives") or "").strip()

            # ============================================================
            # VALIDATE SPECIFIC OBJECTIVES
            # Objectives MUST be directly tied to the selected sub-topic.
            # ============================================================

            # Validate AI objectives without inventing generic objectives.
            generic_markers = (
                "[actual sub-topic]",
                "[sub-topic]",
                "the topic",
                "this topic",
                "the lesson",
                "this lesson",
                "related to the topic",
                "related to this topic",
            )

            objective_lines = []
            for line in objectives.splitlines():
                line = line.strip()
                if not line:
                    continue

                if "at the end of the lesson" in line.lower():
                    continue

                for number in range(1, 11):
                    for prefix in (f"{number}.", f"{number})"):
                        if line.startswith(prefix):
                            line = line[len(prefix):].strip()
                            break
                    else:
                        continue
                    break

                for prefix in ("-", "*", "•"):
                    if line.startswith(prefix):
                        line = line[len(prefix):].strip()
                        break

                if len(line.split()) < 5:
                    continue

                if any(marker in line.lower() for marker in generic_markers):
                    continue

                objective_lines.append(line)

            if not subtopic:
                current["objectives"] = ""
            elif objective_lines:
                current["objectives"] = (
                    "At the end of the lesson, learners will be able to:\n"
                    + "\n".join(
                        f"{i}. {line}"
                        for i, line in enumerate(objective_lines[:5], start=1)
                    )
                )
            else:
                # Do not fabricate objectives when AI output is unusable.
                current["objectives"] = ""

            if not current.get("teaching_aids"):
                current["teaching_aids"] = (
                    f"Examples and worked problems related to {subtopic}, "
                    f"appropriate textbook section, and board/marker."
                )

            if not current.get("assessment"):
                current["assessment"] = (
                    f"Oral questioning and short written tasks on {subtopic}; "
                    f"students explain key ideas and complete relevant examples."
                )

            if not current.get("homework"):
                current["homework"] = (
                    f"Complete a short set of exercises on {subtopic}, "
                    f"including examples that apply the lesson concept."
                )

            if not current.get("reflection"):
                current["reflection"] = (
                    f"Remedial action: Re-teach difficult parts of {subtopic} "
                    f"using simpler examples and guided practice.\n"
                    f"Enrichment action: Give additional application problems "
                    f"related to {subtopic}.\n"
                    f"Teacher reflection: Review student responses and identify "
                    f"which aspects of {subtopic} need further reinforcement."
                )

        # ============================================================
        # EMPTY DAYS MUST NEVER REACH AI/FALLBACK GENERATION
        # ============================================================
        for day in days:
            current = weekly_data[day]
            subtopic = (current.get("subtopic") or "").strip()

            if not subtopic:
                current["unit"] = ""
                current["subtopic"] = ""
                current["objectives"] = ""
                current["teacher_activity"] = ""
                current["student_activity"] = ""
                current["teaching_aids"] = ""
                current["assessment"] = ""
                current["homework"] = ""
                current["reflection"] = ""
                current["phases"] = ""

                current["teacher_introduction"] = ""
                current["teacher_presentation"] = ""
                current["teacher_stabilization"] = ""
                current["teacher_evaluation"] = ""

                current["student_introduction"] = ""
                current["student_presentation"] = ""
                current["student_stabilization"] = ""
                current["student_evaluation"] = ""

                continue

        # ============================================================
        # SUB-TOPIC-SPECIFIC ACTIVITY FALLBACKS

        # ============================================================
        # AI activity must never be empty for a valid sub-topic.
        # If the AI parser did not find the expected section headers,
        # generate classroom-ready activities tied directly to the
        # selected sub-topic.
        if not (current.get("teacher_activity") or "").strip():
            current["teacher_activity"] = (
                f"Introduction: Introduce {subtopic} using a clear "
                f"question and a simple classroom example. "
                f"Presentation: Explain the main ideas of {subtopic} "
                f"step by step and demonstrate relevant examples. "
                f"Stabilization: Guide students through practice "
                f"activities on {subtopic} and correct misconceptions. "
                f"Evaluation: Ask students questions and give a short "
                f"task to demonstrate their understanding of {subtopic}."
            )

        if not (current.get("student_activity") or "").strip():
            current["student_activity"] = (
                f"Introduction: Students listen, respond to questions, "
                f"and share prior knowledge related to {subtopic}. "
                f"Presentation: Students observe examples, participate "
                f"in discussion, and take notes about {subtopic}. "
                f"Stabilization: Students practise {subtopic} "
                f"individually or in groups and solve assigned examples. "
                f"Evaluation: Students answer questions and complete "
                f"a short task demonstrating understanding of {subtopic}."
            )

        # Rebuild phase-specific activity fields after the fallback.
        teacher_text = current["teacher_activity"]
        student_text = current["student_activity"]

        current["teacher_introduction"] = extract_section(
            teacher_text,
            "Introduction",
            ["Presentation", "Stabilization", "Evaluation"],
        )
        current["teacher_presentation"] = extract_section(
            teacher_text,
            "Presentation",
            ["Stabilization", "Evaluation"],
        )
        current["teacher_stabilization"] = extract_section(
            teacher_text,
            "Stabilization",
            ["Evaluation"],
        )
        current["teacher_evaluation"] = extract_section(
            teacher_text,
            "Evaluation",
            [],
        )

        current["student_introduction"] = extract_section(
            student_text,
            "Introduction",
            ["Presentation", "Stabilization", "Evaluation"],
        )
        current["student_presentation"] = extract_section(
            student_text,
            "Presentation",
            ["Stabilization", "Evaluation"],
        )
        current["student_stabilization"] = extract_section(
            student_text,
            "Stabilization",
            ["Evaluation"],
        )
        current["student_evaluation"] = extract_section(
            student_text,
            "Evaluation",
            [],
        )

        # ============================================================
        # END ACTIVITY FALLBACKS
        # ============================================================

        # ============================================================
        # FINAL EMPTY-DAY GUARD BEFORE SAVE
        # ============================================================
        # A day without a sub-topic must remain completely blank.
        # Do this immediately before saving so common/fallback/AI
        # activity can never leak into an empty day such as Friday.
        # ============================================================
        for day in days:
            current = weekly_data[day]
            if not (current.get("subtopic") or "").strip():
                current["unit"] = ""
                current["subtopic"] = ""
                current["objectives"] = ""
                current["teacher_activity"] = ""
                current["student_activity"] = ""
                current["teaching_aids"] = ""
                current["assessment"] = ""
                current["homework"] = ""
                current["reflection"] = ""
                current["phases"] = ""

                current["teacher_introduction"] = ""
                current["teacher_presentation"] = ""
                current["teacher_stabilization"] = ""
                current["teacher_evaluation"] = ""

                current["student_introduction"] = ""
                current["student_presentation"] = ""
                current["student_stabilization"] = ""
                current["student_evaluation"] = ""

        # =====================================================
        # SAVE FIVE DAILY LESSON PLANS
        # =====================================================
        if request.POST.get("save_plan"):

            for day in days:
                current = weekly_data[day]

                # NEVER save a lesson/activity for a day
                # that has no sub-topic.
                if not (current.get("subtopic") or "").strip():
                    continue

                # Do not save a day unless it has a real sub-topic.
                # A unit/main topic alone is not enough to create a lesson.
                if not (current.get("subtopic") or "").strip():
                    continue

                if not current["unit"]:
                    continue

                date_value = (
                    (current.get("date") or "").strip()
                    or (request.POST.get(f"{day}_date") or "").strip()
                    or (request.POST.get("date") or "").strip()
                )

                # Keep the weekly date valid even when the individual
                # day field was left empty.
                if not date_value:
                    date_value = weekly_data.get(day, {}).get("date", "") or ""

                lesson_date = parse_date(date_value) if date_value else None
                objective = (current.get("objectives") or "").strip()
                if not current.get("subtopic"):
                    objective = ""
                # Use the selected period duration for the phase division.
                period_duration = int(
                    request.POST.get("period_duration", 45) or 45
                )

                intro = max(1, round(period_duration * 0.10))
                presentation = max(1, round(period_duration * 0.55))
                stabilization = max(1, round(period_duration * 0.20))
                evaluation = max(
                    1,
                    period_duration
                    - intro
                    - presentation
                    - stabilization,
                )

                phases = current.get("phases") or (
                    "Introduction: {} minutes\n"
                    "Presentation: {} minutes\n"
                    "Stabilization: {} minutes\n"
                    "Evaluation: {} minutes"
                ).format(
                    intro,
                    presentation,
                    stabilization,
                    evaluation,
                )
                
                # =====================================================
                # BUILD PHASE-SPECIFIC ACTIVITIES BEFORE SAVE
                # =====================================================
                # IMPORTANT:
                # Every valid sub-topic MUST have teacher/student activity.
                # If AI did not return the activity sections, rebuild them
                # directly from the selected daily sub-topic.
                # Empty days are still skipped below.
                # =====================================================

                if not (current.get("subtopic") or "").strip():
                    continue

                subtopic = current["subtopic"].strip()

                teacher_text = (
                    current.get("teacher_activity") or ""
                ).strip()

                student_text = (
                    current.get("student_activity") or ""
                ).strip()

                # -----------------------------------------------------
                # ACTIVITY FALLBACK
                # -----------------------------------------------------
                # AI activity may be empty even though the sub-topic
                # and phases exist. Never save an empty activity for a
                # valid lesson.
                # -----------------------------------------------------

                if not teacher_text:
                    teacher_text = (
                        f"Introduction: Introduce {subtopic} using a clear "
                        f"question and a simple classroom example. "
                        f"Presentation: Explain the main ideas of {subtopic} "
                        f"step by step and demonstrate relevant examples. "
                        f"Stabilization: Guide students through practice "
                        f"activities on {subtopic} and correct misconceptions. "
                        f"Evaluation: Ask students questions and give a short "
                        f"task to demonstrate their understanding of {subtopic}."
                    )

                if not student_text:
                    student_text = (
                        f"Introduction: Students listen, respond to questions, "
                        f"and share prior knowledge related to {subtopic}. "
                        f"Presentation: Students observe examples, participate "
                        f"in discussion, and take notes about {subtopic}. "
                        f"Stabilization: Students practise {subtopic} "
                        f"individually or in groups and solve assigned examples. "
                        f"Evaluation: Students answer questions and complete "
                        f"a short task demonstrating understanding of {subtopic}."
                    )

                # Keep the generated/fallback activity in current so the
                # phase-specific fields and database values stay consistent.
                current["teacher_activity"] = teacher_text
                current["student_activity"] = student_text

                # -----------------------------------------------------
                # ROBUST PHASE SPLITTER
                # -----------------------------------------------------
                # Handles both:
                #   Introduction: ...
                #   Presentation: ...
                #
                # and:
                #   Introduction: ... Presentation: ...
                # -----------------------------------------------------

                def split_phase_activity(text):
                    phase_names = [
                        "Introduction",
                        "Presentation",
                        "Stabilization",
                        "Evaluation",
                    ]

                    result = {
                        phase: ""
                        for phase in phase_names
                    }

                    text = str(text or "").replace("\\r", " ").strip()

                    if not text:
                        return result

                    phase_re = re.compile(
                        r"(?i)(?<![A-Za-z])"
                        r"(Introduction|Presentation|Stabilization|Evaluation)"
                        r"\\s*:"
                    )

                    matches = list(
                        phase_re.finditer(text)
                    )

                    if not matches:
                        result["Introduction"] = text
                        return result

                    for i, match in enumerate(matches):
                        label = match.group(1).strip().lower()

                        phase = next(
                            (
                                p
                                for p in phase_names
                                if p.lower() == label
                            ),
                            None,
                        )

                        if not phase:
                            continue

                        begin = match.end()

                        if i + 1 < len(matches):
                            finish = matches[i + 1].start()
                        else:
                            finish = len(text)

                        value = text[begin:finish].strip()

                        value = re.sub(
                            r"^\\s*[-–—•]+\\s*",
                            "",
                            value,
                        )

                        value = re.sub(
                            r"\s+",
                            " ",
                            value,
                        ).strip()

                        if value:
                            result[phase] = value

                    return result

                teacher_parts = split_phase_activity(
                    teacher_text
                )

                student_parts = split_phase_activity(
                    student_text
                )

                # -----------------------------------------------------
                # STORE PHASE-SPECIFIC VALUES IN current
                # -----------------------------------------------------

                current["teacher_introduction"] = (
                    teacher_parts["Introduction"]
                )

                current["teacher_presentation"] = (
                    teacher_parts["Presentation"]
                )

                current["teacher_stabilization"] = (
                    teacher_parts["Stabilization"]
                )

                current["teacher_evaluation"] = (
                    teacher_parts["Evaluation"]
                )

                current["student_introduction"] = (
                    student_parts["Introduction"]
                )

                current["student_presentation"] = (
                    student_parts["Presentation"]
                )

                current["student_stabilization"] = (
                    student_parts["Stabilization"]
                )

                current["student_evaluation"] = (
                    student_parts["Evaluation"]
                )

                # -----------------------------------------------------
                # SAVE PHASE-LABELLED ACTIVITIES
                # -----------------------------------------------------

                teacher_activity_to_save = "\\n".join(
                    f"{phase}: {teacher_parts[phase]}"
                    for phase in (
                        "Introduction",
                        "Presentation",
                        "Stabilization",
                        "Evaluation",
                    )
                    if teacher_parts[phase].strip()
                ).strip()

                student_activity_to_save = "\\n".join(
                    f"{phase}: {student_parts[phase]}"
                    for phase in (
                        "Introduction",
                        "Presentation",
                        "Stabilization",
                        "Evaluation",
                    )
                    if student_parts[phase].strip()
                ).strip()

                # Final protection: a valid sub-topic must never be saved
                # with empty teacher/student activity.
                if not teacher_activity_to_save:
                    teacher_activity_to_save = teacher_text

                if not student_activity_to_save:
                    student_activity_to_save = student_text

                LessonPlan.objects.create(
                    teacher=user,
                    subject=subject,
                    classroom=classroom,
                    section=request.POST.get("section", "").strip(),
                    topic=current["unit"],
                    objective=current.get("objectives", "").strip(),
                    teaching_method=(
                        "Explanation, discussion, demonstration, "
                        "guided practice, group work and assessment."
                    ),
                    learning_activity=student_activity_to_save,
                    assessment=(
                        current.get("assessment")
                        or (
                            "Oral questions, observation, classwork "
                            "and short written assessment."
                        )
                    ),
                    date=lesson_date,
                    plan_type="DAILY",
                    academic_year=academic_year,
                    period_duration=period_duration,
                    sub_topic=current["subtopic"],
                    phases=phases,
                    teacher_activity=teacher_activity_to_save,
                    student_activity=student_activity_to_save,
                    teaching_aids=current["teaching_aids"],
                    prior_knowledge=request.POST.get(
                        "prior_knowledge",
                        "",
                    ).strip(),
                    homework=(
                        current.get("homework")
                        or request.POST.get(
                            "weekly_homework",
                            "",
                        ).strip()
                    ),
                    reflection=(
                        current.get("reflection")
                        or request.POST.get(
                            "weekly_reflection",
                            "",
                        ).strip()
                    ),
                    competency=request.POST.get(
                        "competency",
                        "",
                    ).strip(),

                # Approval / signature footer
                teacher_date=request.POST.get("teacher_date") or None,
                teacher_signature=request.POST.get("teacher_signature", "").strip(),
                dept_head_date=request.POST.get("dept_head_date") or None,
                dept_head_signature=request.POST.get("dept_head_signature", "").strip(),
                vda_date=request.POST.get("vda_date") or None,
                vda_signature=request.POST.get("vda_signature", "").strip(),
                )

            messages.success(
                request,
                "Weekly lesson plan successfully saved.",
            )
            return redirect("lesson-plan-list")

        # =====================================================
        # LESSON OBJECT FOR TEMPLATE
        # =====================================================
        lesson = {
            "subject": subject.name if subject else "",
            "subject_id": getattr(subject, "id", None) if subject else None,
            "classroom_id": classroom.id,
            "classroom": str(classroom),
            "grade": grade,
            "section": section,
            "topic": (
                weekly_data["monday"]["unit"]
                or weekly_data["monday"]["subtopic"]
            ),
            "academic_year": academic_year,
            "week_start": week_start,
            "week_end": week_end,
            "page_number": page_number,
            "total_pages": total_pages,
            "period_duration": request.POST.get(
            "period_duration",
            "45",
            ).strip() or "45",
            "intro_minutes": intro,
            "presentation_minutes": presentation,
            "stabilization_minutes": stabilization,
            "evaluation_minutes": evaluation,
            "teacher_name": teacher_name,
            "department_head_name": department_head_name,
            "school_name": school_name,
            "school_motto": school_motto,
            "school_address": school_address,
            "school_phone": school_phone,
            "school_email": school_email,
            "weekly_data": weekly_data,
        }

    # =========================================================
    # CONTEXT
    # =========================================================
    # Always provide a dictionary to the template context.
    # On the initial GET request, lesson may be None.
    lesson = lesson or {}

    # =========================================================
    # DAILY GRADE / SECTION SELECTION
    # =========================================================
    selected_classroom_id = (
        lesson.get("classroom_id")
        if lesson
        else None
    )

    selected_grade_id = None

    if selected_classroom_id:
        try:
            selected_classroom_obj = (
                ClassRoom.objects
                .select_related("grade")
                .filter(id=selected_classroom_id)
                .first()
            )

            if selected_classroom_obj is not None:
                selected_grade_id = getattr(
                    selected_classroom_obj,
                    "grade_id",
                    None,
                )
        except Exception:
            selected_grade_id = None

    context = {
        "subjects": subjects,
        "grades": grades,
        "classrooms": classrooms,
        "selected_grade_id": selected_grade_id,
        "selected_classroom_id": selected_classroom_id,
        "lesson": lesson,
        "section": lesson.get("section", ""),
        "period_duration": lesson.get("period_duration", "45"),
        "intro_minutes": lesson.get("intro_minutes", 5),
        "presentation_minutes": lesson.get("presentation_minutes", 30),
        "stabilization_minutes": lesson.get("stabilization_minutes", 5),
        "evaluation_minutes": lesson.get("evaluation_minutes", 5),
        "school_name": school_name,
        "school_motto": school_motto,
        "school_address": school_address,
        "school_phone": school_phone,
        "school_email": school_email,
        "teacher_name": teacher_name,
        "dept_head_name": department_head_name,
        "vda_name": vda_name,
        "academic_year": (
            lesson.get(
                "academic_year",
                default_academic_year,
            )
            if lesson
            else default_academic_year
        ),
        "week_start": (
            lesson.get(
                "week_start",
                "",
            )
            if lesson
            else ""
        ),
        "week_end": (
            lesson.get(
                "week_end",
                "",
            )
            if lesson
            else ""
        ),
        "page_number": (
            lesson.get(
                "page_number",
                "1",
            )
            if lesson
            else "1"
        ),
        "total_pages": (
            lesson.get(
                "total_pages",
                "",
            )
            if lesson
            else ""
        ),
        "period_duration": (
            lesson.get("period_duration", "45")
            if lesson
            else "45"
        ),
        "current_date": request.POST.get(
            "current_date",
            "",
        ).strip(),
        "system_name": (
            "Oro-Smart Teacher Professional System"
        ),
    }

    # =========================================================
    # MONDAY - FRIDAY VARIABLES
    # =========================================================
    weekly_homework_parts = []
    weekly_reflection_parts = []

    for day in days:

        current = weekly_data[day]

        context[f"{day}_date"] = current["date"]

        # Explicit date aliases used by the weekly date inputs.
        if day == "monday":
            context["monday_date"] = current["date"]
        elif day == "tuesday":
            context["tuesday_date"] = current["date"]
        elif day == "wednesday":
            context["wednesday_date"] = current["date"]
        elif day == "thursday":
            context["thursday_date"] = current["date"]
        elif day == "friday":
            context["friday_date"] = current["date"]

        context[f"{day}_unit"] = current["unit"]
        context[f"{day}_subtopic"] = current["subtopic"]
        context[f"{day}_objectives"] = (
            current.get("objectives") or ""
        ).strip()

        if not current.get("subtopic"):
            context[f"{day}_objectives"] = ""
        context[f"{day}_phases"] = current["phases"]
        # Phase-specific activities
        # The AI returns the four phases in one activity field.
        # Split them here so each template row receives only its own phase.
        def phase_activity(text, phase):
            text = (text or "").strip()
            if not text:
                return ""

            phases = [
                "Introduction",
                "Presentation",
                "Stabilization",
                "Evaluation",
            ]

            import re

            pattern = (
                r"(?is)"
                r"(?:^|\n)\s*"
                r"(?:[-*•]+\s*)?"
                r"\**"
                + re.escape(phase)
                + r"\**\s*:?\s*"
                r"(.*?)"
                r"(?=\n\s*(?:[-*•]+\s*)?"
                r"(?:"
                + "|".join(re.escape(x) for x in phases if x != phase)
                + r")\s*:?\s*|$)"
            )

            match = re.search(pattern, text)
            return match.group(1).strip(" -:\\n") if match else ""

        context[f"{day}_teacher_introduction"] = phase_activity(
            current["teacher_activity"], "Introduction"
        )
        context[f"{day}_teacher_presentation"] = phase_activity(
            current["teacher_activity"], "Presentation"
        )
        context[f"{day}_teacher_stabilization"] = phase_activity(
            current["teacher_activity"], "Stabilization"
        )
        context[f"{day}_teacher_evaluation"] = phase_activity(
            current["teacher_activity"], "Evaluation"
        )

        context[f"{day}_student_introduction"] = phase_activity(
            current["student_activity"], "Introduction"
        )
        context[f"{day}_student_presentation"] = phase_activity(
            current["student_activity"], "Presentation"
        )
        context[f"{day}_student_stabilization"] = phase_activity(
            current["student_activity"], "Stabilization"
        )
        context[f"{day}_student_evaluation"] = phase_activity(
            current["student_activity"], "Evaluation"
        )

        context[f"{day}_teacher_activity"] = current["teacher_activity"]
        context[f"{day}_student_activity"] = current["student_activity"]
        context[f"{day}_teaching_aids"] = current["teaching_aids"]
        context[f"{day}_homework"] = current["homework"]
        context[f"{day}_reflection"] = current["reflection"]

        if current.get("homework"):
            weekly_homework_parts.append(
                f"{day.capitalize()}: {current['homework']}"
            )

        if current.get("reflection"):
            weekly_reflection_parts.append(
                f"{day.capitalize()}: {current['reflection']}"
            )

    context["weekly_homework"] = "\n".join(weekly_homework_parts)
    context["weekly_reflection"] = "\n".join(weekly_reflection_parts)

    # ============================================================
    # WEEKLY PHASE DATA FOR TEMPLATE
    # Each day has exactly four phases:
    # Introduction, Presentation, Stabilization, Evaluation
    # ============================================================

    # ============================================================
    # WEEKLY DATES - keep the exact Monday-Friday dates for PDF
    # ============================================================
    context["weekly_dates"] = {
        day: (weekly_data.get(day, {}).get("date") or "").strip()
        for day in days
    }

    context["weekly_phase_days"] = []

    for day in days:
        current = weekly_data[day]

        context["weekly_phase_days"].append({
            "name": day.capitalize(),
            "date": (current.get("date") or "").strip(),
            "unit": current.get("unit", ""),
            "subtopic": current.get("subtopic", ""),
            "objectives": current.get("objectives", ""),

            "teacher_introduction": current.get(
                "teacher_introduction", ""
            ),
            "student_introduction": current.get(
                "student_introduction", ""
            ),

            "teacher_presentation": current.get(
                "teacher_presentation", ""
            ),
            "student_presentation": current.get(
                "student_presentation", ""
            ),

            "teacher_stabilization": current.get(
                "teacher_stabilization", ""
            ),
            "student_stabilization": current.get(
                "student_stabilization", ""
            ),

            "teacher_evaluation": current.get(
                "teacher_evaluation", ""
            ),
            "student_evaluation": current.get(
                "student_evaluation", ""
            ),
        })
    # Approval / signature footer values
    context["teacher_date"] = request.POST.get("teacher_date", "").strip()
    context["teacher_signature"] = request.POST.get("teacher_signature", "").strip()
    context["dept_head_date"] = request.POST.get("dept_head_date", "").strip()
    context["dept_head_signature"] = request.POST.get("dept_head_signature", "").strip()
    context["vda_date"] = request.POST.get("vda_date", "").strip()
    context["vda_signature"] = request.POST.get("vda_signature", "").strip()
    context["teacher_name"] = (
        teacher_name
        or request.POST.get("teacher_name", "").strip()
    )

    context["dept_head_name"] = (
        department_head_name
        or request.POST.get("dept_head_name", "").strip()
    )

    context["vda_name"] = (
        vda_name
        or request.POST.get("vda_name", "").strip()
    )
    # =========================================================
    # FINAL TEMPLATE
    # =========================================================
    return render(
        request,
        "professional/lesson_plan.html",
        context,
    )



# RESTORED URL SYMBOL -- DO NOT REMOVE
# monthly_work restored from views.py.BEFORE_MISSING_LESSON_PLAN_LIST_REPAIR_20260920_044234
def monthly_work(request):
    user = _teacher(request)
    if request.method == "POST":
        TeacherMonthlyWork.objects.create(
            teacher=user, month=request.POST.get("month", ""), teaching_periods=int(request.POST.get("teaching_periods") or 0),
            lesson_plans_completed=int(request.POST.get("lesson_plans_completed") or 0), exams_prepared=int(request.POST.get("exams_prepared") or 0),
            assessments_marked=int(request.POST.get("assessments_marked") or 0), student_support_sessions=int(request.POST.get("student_support_sessions") or 0),
            parent_contacts=int(request.POST.get("parent_contacts") or 0), attendance_followups=int(request.POST.get("attendance_followups") or 0),
            cpd_hours=request.POST.get("cpd_hours") or 0, dow_activities_completed=int(request.POST.get("dow_activities_completed") or 0),
            achievements=request.POST.get("achievements", ""), challenges=request.POST.get("challenges", ""),
            next_month_plan=request.POST.get("next_month_plan", ""), evidence=request.POST.get("evidence", ""),
        )
        messages.success(request, "Monthly teacher work report saved.")
    reports = TeacherMonthlyWork.objects.filter(teacher=user).order_by("-created_at")
    return render(request, "professional/monthly_work.html", {"reports": reports})

# RESTORED: lesson_plan_list from BEFORE_DOW_LANGUAGE
def lesson_plan_list(request):
    lessons = LessonPlan.objects.filter(teacher=request.user).select_related("subject", "classroom").order_by("-created_at")
    annual = AnnualLessonPlan.objects.filter(teacher=request.user).select_related("subject", "classroom").order_by("-created_at")
    return render(request, "professional/lesson_list.html", {"lessons": lessons, "annual_plans": annual})



# ============================================================
# FINAL MONTHLY WORK PERMISSIONS
# TEACHER: own reports, create and delete
# SCHOOL_ADMIN: read-only reports from own approved school
# ADMIN: read-only reports across all schools
# SUPERADMIN: no access
# ============================================================

@login_required
def monthly_work(request):
    user = request.user
    role = getattr(user, "role", "")

    if not user.is_active:
        raise PermissionDenied

    if role == "TEACHER":
        if request.method == "POST":
            TeacherMonthlyWork.objects.create(
                teacher=user,
                month=request.POST.get("month", "").strip(),
                teaching_periods=int(request.POST.get("teaching_periods") or 0),
                lesson_plans_completed=int(request.POST.get("lesson_plans_completed") or 0),
                exams_prepared=int(request.POST.get("exams_prepared") or 0),
                assessments_marked=int(request.POST.get("assessments_marked") or 0),
                student_support_sessions=int(request.POST.get("student_support_sessions") or 0),
                parent_contacts=int(request.POST.get("parent_contacts") or 0),
                attendance_followups=int(request.POST.get("attendance_followups") or 0),
                cpd_hours=request.POST.get("cpd_hours") or 0,
                dow_activities_completed=int(request.POST.get("dow_activities_completed") or 0),
                achievements=request.POST.get("achievements", ""),
                challenges=request.POST.get("challenges", ""),
                next_month_plan=request.POST.get("next_month_plan", ""),
                evidence=request.POST.get("evidence", ""),
            )
            messages.success(request, "Monthly teacher work report saved.")
            return redirect("monthly-work")

        reports = TeacherMonthlyWork.objects.filter(
            teacher=user
        ).select_related("teacher").order_by("-created_at")

    elif role == "SCHOOL_ADMIN":
        if request.method != "GET":
            raise PermissionDenied

        school = get_object_or_404(
            School,
            pk=user.school_id,
            approval_status="APPROVED",
        )

        reports = TeacherMonthlyWork.objects.filter(
            teacher__school_id=school.pk,
            teacher__role="TEACHER",
        ).select_related("teacher").order_by("-created_at")

    elif role == "ADMIN":
        if request.method != "GET":
            raise PermissionDenied

        reports = TeacherMonthlyWork.objects.filter(
            teacher__role="TEACHER"
        ).select_related("teacher", "teacher__school").order_by(
            "teacher__school__school_name", "-created_at"
        )

    else:
        raise PermissionDenied

    return render(
        request,
        "professional/monthly_work.html",
        {
            "reports": reports,
            "can_submit": role == "TEACHER",
            "show_teacher_name": role in ("SCHOOL_ADMIN", "ADMIN"),
            "user_role": role,
        },
    )


@login_required
def monthly_work_pdf(request, pk):
    user = request.user
    role = getattr(user, "role", "")

    if not user.is_active:
        raise PermissionDenied

    if role == "TEACHER":
        report = get_object_or_404(
            TeacherMonthlyWork,
            pk=pk,
            teacher=user,
        )

    elif role == "SCHOOL_ADMIN":
        school = get_object_or_404(
            School,
            pk=user.school_id,
            approval_status="APPROVED",
        )
        report = get_object_or_404(
            TeacherMonthlyWork,
            pk=pk,
            teacher__school_id=school.pk,
            teacher__role="TEACHER",
        )

    elif role == "ADMIN":
        report = get_object_or_404(
            TeacherMonthlyWork,
            pk=pk,
            teacher__role="TEACHER",
        )

    else:
        raise PermissionDenied

    teacher_user = report.teacher

    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="Small",
            parent=styles["BodyText"],
            fontSize=7.2,
            leading=9,
        )
    )

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=28,
        leftMargin=28,
        topMargin=64,
        bottomMargin=35,
        title=f"Monthly Teacher Work Report {pk}",
    )

    story = [
        Paragraph("GABAASA RAAWWII HOJII KAN JI'AA", styles["Title"]),
        Spacer(1, 5),
    ]

    rows = [
        ["Guyyaa", str(report.created_at.date())],
        [
            "Maqaa Barsiisaa",
            teacher_user.get_full_name() or teacher_user.username,
        ],
        ["Mana Barumsaa", teacher_user.school.school_name if teacher_user.school_id else "-"],
        ["Ji'a", report.month],
    ]

    counts = [
        ["Gosa hojii hojjetame", "Safartuu", "Raawwii"],
        ["Teaching Periods", "Periods", str(report.teaching_periods)],
        ["Karoora barnootaa", "Lak.", str(report.lesson_plans_completed)],
        ["Qormaata qophaa'e", "Lak.", str(report.exams_prepared)],
        ["Madaallii sirreeffame", "Lak.", str(report.assessments_marked)],
        ["Deeggarsa barattootaa", "Marsaa", str(report.student_support_sessions)],
        ["Parent Contacts", "Lak.", str(report.parent_contacts)],
        ["Hordoffii attendance", "Yeroo", str(report.attendance_followups)],
        ["CPD Hours", "Sa'aatii", str(report.cpd_hours)],
        ["Raawwii DOW", "Lak.", str(report.dow_activities_completed)],
    ]

    info_table = Table(
        [[_pdf_paragraph(x, styles["BodyText"]) for x in row] for row in rows],
        colWidths=[155, 355],
    )
    info_table.setStyle(
        TableStyle([
            ("GRID", (0, 0), (-1, -1), .45, colors.grey),
            ("BACKGROUND", (0, 0), (0, -1), colors.lightgrey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ])
    )

    counts_table = Table(
        [[_pdf_paragraph(x, styles["BodyText"]) for x in row] for row in counts],
        colWidths=[260, 100, 150],
        repeatRows=1,
    )
    counts_table.setStyle(
        TableStyle([
            ("GRID", (0, 0), (-1, -1), .4, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ])
    )

    detail = [
        ["Milestone / Achievement", report.achievements or "-"],
        ["Rakkoo", report.challenges or "-"],
        ["Karoora Ji'a Itti Aanu", report.next_month_plan or "-"],
        ["Ragaa / Evidence", report.evidence or "-"],
    ]

    detail_table = Table(
        [[_pdf_paragraph(x, styles["BodyText"]) for x in row] for row in detail],
        colWidths=[155, 355],
    )
    detail_table.setStyle(
        TableStyle([
            ("GRID", (0, 0), (-1, -1), .45, colors.grey),
            ("BACKGROUND", (0, 0), (0, -1), colors.lightgrey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ])
    )

    story += [
        info_table,
        Spacer(1, 6),
        counts_table,
        Spacer(1, 6),
        detail_table,
        Spacer(1, 8),
        _signature_table(styles, ["Maqaa Barsiisaa", "Maqaa H/Muummee"]),
    ]

    doc.build(
        story,
        onFirstPage=_pdf_page_decorator,
        onLaterPages=_pdf_page_decorator,
    )
    buffer.seek(0)

    return HttpResponse(
        buffer.getvalue(),
        content_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="Monthly_Work_{pk}.pdf"'
        },
    )


@login_required
def monthly_work_delete(request, pk):
    user = request.user

    if not user.is_active or getattr(user, "role", "") != "TEACHER":
        raise PermissionDenied

    if request.method != "POST":
        raise PermissionDenied

    report = get_object_or_404(
        TeacherMonthlyWork,
        pk=pk,
        teacher=user,
    )

    report.delete()
    messages.success(request, "Monthly work report deleted.")
    return redirect("monthly-work")


def _signature_table(styles, labels):
    cells=[]
    for label in labels:
        cells.append(Paragraph(f"<b>{label}</b><br/><br/><br/>Signature: __________________<br/>Date: __________________", styles["Small"]))
    t=Table([cells], colWidths=[178]*len(cells))
    t.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.5,colors.grey),("VALIGN",(0,0),(-1,-1),"BOTTOM"),("TOPPADDING",(0,0),(-1,-1),8),("BOTTOMPADDING",(0,0),(-1,-1),8)]))
    return t


def _pdf_page_decorator(canvas, doc):
    """Apply database-driven school header/footer to every planning PDF page."""
    setting = _document_school_setting()
    canvas.saveState()
    width, height = doc.pagesize
    left = getattr(doc, "leftMargin", 30)
    right = width - getattr(doc, "rightMargin", 30)
    header = (getattr(setting, "document_header", "") if setting else "") or ""
    subheader = (getattr(setting, "document_subheader", "") if setting else "") or ""
    footer = (getattr(setting, "document_footer", "") if setting else "") or ""
    school = getattr(setting, "school", None) if setting else None
    school_name = getattr(school, "school_name", "") if school else ""
    address = getattr(setting, "address", "") if setting else ""
    phone = getattr(setting, "phone", "") if setting else ""
    email = getattr(setting, "email", "") if setting else ""
    logo_path = None
    try:
        if setting and setting.logo:
            logo_path = setting.logo.path
    except Exception:
        logo_path = None

    y = height - 22
    if logo_path:
        try:
            canvas.drawImage(ImageReader(logo_path), left, height - 48, width=34, height=34, preserveAspectRatio=True, mask="auto")
            text_left = left + 42
        except Exception:
            text_left = left
    else:
        text_left = left

    canvas.setFont("Helvetica-Bold", 9)
    if header:
        canvas.drawString(text_left, y, header[:130])
        y -= 11
    elif school_name:
        canvas.drawString(text_left, y, school_name[:130])
        y -= 11
    canvas.setFont("Helvetica", 7)
    contact = " | ".join([x for x in (subheader, address, phone, email) if x])
    if contact:
        canvas.drawString(text_left, y, contact[:170])

    canvas.setStrokeColor(colors.grey)
    canvas.line(left, height - 55, right, height - 55)
    footer_y = 18
    canvas.line(left, footer_y + 8, right, footer_y + 8)
    canvas.setFont("Helvetica", 7)
    footer_text = footer or "Oro-Smart Teacher Professional Planning System"
    canvas.drawString(left, footer_y, footer_text[:150])
    canvas.drawRightString(right, footer_y, f"Page {canvas.getPageNumber()}")
    canvas.restoreState()

from datetime import date
from io import BytesIO

from django.shortcuts import (
    render,
    redirect,
    get_object_or_404,
)

from django.http import HttpResponse
from django.core.exceptions import PermissionDenied

from django.contrib.auth.decorators import (
    login_required,
    user_passes_test,
)

from django.template.loader import (
    get_template,
    render_to_string,
)


# FORMS
from .forms import SelectionForm


# MODELS - RESULTS
from .models import (
    StudentResult,
    MarkList,
    Roster,
    ReportCard,
    ResultFormula,
)


# STUDENTS
from students.models import StudentProfile


# SCHOOL
from school.models import (
    ClassRoom,
    Subject,
    School,
    AcademicYear,
    Semester,
    Department,
    Grade,
)


# SETTINGS
from settings_app.models import (
    AcademicSetting,
)


# TEACHERS
from teachers.models import (
    TeacherAssignment,
)


# ACCOUNTS
from accounts.models import User


# REPORTS
from reports.models import SchoolProfile


# PDF
from reportlab.lib.pagesizes import (
    A4,
    landscape,
)

from reportlab.platypus import (
    SimpleDocTemplate,
    Table,
    TableStyle,
    Paragraph,
    Spacer,
)

from reportlab.lib import colors

from reportlab.lib.styles import (
    getSampleStyleSheet,
)


# PDF/HTML
from weasyprint import HTML


# UTILS
from .utils import (
    get_promotion_text,
    get_recommendation,
    get_student_annual_report,
)

@login_required
def results_home(request):
    return redirect("result_selection")

def get_remark(mark):

    if mark >= 90:
        return "Baay'ee olaanaadha. Excellent"

    elif mark >= 80:
        return "Baay'ee gaariidha. Very Good"

    elif mark >= 70:
        return "Gaariidha. Satisfactory"

    elif mark >= 60:
        return "Gahaadha. Fair"

    elif mark >= 50:
        return "Xiqqoodha. Poor"

    else:
        return "Fooyya'iinsa barbaada."

# ==========================
# PERMISSION CHECK
# ==========================

def is_teacher_or_admin(user):
    if not user or not user.is_authenticated or not user.is_active:
        return False

    role = getattr(user, "role", None)

    if role == "ADMIN":
        return bool(user.is_superuser)

    if role == "SCHOOL_ADMIN":
        school_id = getattr(user, "school_id", None)
        return bool(
            not user.is_superuser
            and school_id
            and School.objects.filter(
                pk=school_id,
                approval_status="APPROVED",
            ).exists()
        )

    if role == "TEACHER":
        teacher = getattr(user, "teacher_profile", None)
        return bool(
            not user.is_superuser
            and teacher
            and teacher.is_active
            and teacher.school_id
            and School.objects.filter(
                pk=teacher.school_id,
                approval_status="APPROVED",
            ).exists()
        )

    return False
def is_student(user):
    return hasattr(user, "student_profile")

@login_required
def my_result(request):

    student = request.user.student_profile

    report = ReportCard.objects.filter(
        student=request.user
    ).first()

    if report and not report.approved:

        return render(
            request,
            "students/result_locked.html",
            {
                "message": "Result keessan amma hin banamne. Barsiisaan/Admin yeroo eeyyamu ni banama."
            },
        )

    results = StudentResult.objects.filter(
        student=student
    ).select_related(
        "subject"
    )

    return render(
        request,
        "students/my_result.html",
        {
            "results": results,
            "report": report,
        },
    )

# ==========================
# RESULT SELECTION
# ==========================

@login_required
def result_selection(request):
    user = request.user
    role = getattr(user, "role", None)

    if not user.is_active:
        raise PermissionDenied

    if role == "ADMIN":
        if not user.is_superuser:
            raise PermissionDenied

    elif role == "SCHOOL_ADMIN":
        if (
            user.is_superuser
            or not user.school_id
            or not School.objects.filter(
                pk=user.school_id,
                approval_status="APPROVED"
            ).exists()
        ):
            raise PermissionDenied

    elif role == "TEACHER":
        teacher = getattr(user, "teacher_profile", None)

        if (
            user.is_superuser
            or teacher is None
            or not teacher.is_active
            or not teacher.school_id
            or not School.objects.filter(
                pk=teacher.school_id,
                approval_status="APPROVED"
            ).exists()
        ):
            raise PermissionDenied

    else:
        raise PermissionDenied

    form = SelectionForm(
        request.POST or None,
        user=user,
    )

    if request.method == "POST" and form.is_valid():
        academic_year = form.cleaned_data["academic_year"]
        grade = form.cleaned_data["grade"]
        classroom = form.cleaned_data["classroom"]
        subject = form.cleaned_data["subject"]
        semester = form.cleaned_data["semester"]
        action = form.cleaned_data["action"]

        request.session["academic_year"] = academic_year.id
        request.session["grade"] = grade.id
        request.session["classroom"] = classroom.id
        request.session["subject"] = subject.id
        request.session["semester"] = semester
        request.session["school"] = classroom.school_id

        request.session.pop("assignment", None)
        request.session.pop("assignment_id", None)

        if role == "TEACHER":
            assignment = TeacherAssignment.objects.filter(
                teacher=user.teacher_profile,
                classroom=classroom,
                subject=subject,
                is_active=True,
            ).first()

            if assignment is None:
                raise PermissionDenied

            request.session["assignment"] = assignment.id
            request.session["assignment_id"] = assignment.id

        request.session.save()

        if action == "marklist":
            return redirect("marklist")

        if action == "roster":
            return redirect("roster")

        if action == "reportcard":
            students = StudentProfile.objects.filter(
                classroom=classroom,
                classroom__school__approval_status="APPROVED",
                school=classroom.school,
                is_active=True,
            ).select_related(
                "user", "classroom"
            ).order_by(
                "user__first_name",
                "user__last_name",
            )

            return render(
                request,
                "results/reportcard_selection.html",
                {"students": students}
            )

    return render(
        request,
        "results/selection.html",
        {"form": form}
    )

def calculate_age(birth_date):

    if not birth_date:
        return None

    today = date.today()

    age = today.year - birth_date.year

    if (today.month, today.day) < (
        birth_date.month,
        birth_date.day
    ):
        age -= 1

    return age

def safe_float(value, default=0.0):
    try:
        return float(value) if value not in ("", None) else default
    except (ValueError, TypeError):
        return default





def can_manage_marklist(user):
    if not user or not user.is_authenticated or not user.is_active:
        return False

    role = getattr(user, "role", None)

    if role == "ADMIN":
        return bool(user.is_superuser)

    if role == "SCHOOL_ADMIN":
        school_id = getattr(user, "school_id", None)
        return bool(
            not user.is_superuser
            and school_id
            and School.objects.filter(
                pk=school_id,
                approval_status="APPROVED",
            ).exists()
        )

    if role == "TEACHER":
        teacher = getattr(user, "teacher_profile", None)
        return bool(
            not user.is_superuser
            and teacher
            and teacher.is_active
            and teacher.school_id
            and School.objects.filter(
                pk=teacher.school_id,
                approval_status="APPROVED",
            ).exists()
        )

    return False
@login_required
@user_passes_test(can_manage_marklist)
def marklist(request):
    user = request.user
    role = getattr(user, "role", None)
    teacher = None

    if role == "TEACHER":
        teacher = getattr(user, "teacher_profile", None)
        if not teacher or not teacher.is_active or not teacher.school_id:
            raise PermissionDenied
        school_id = teacher.school_id

    elif role == "SCHOOL_ADMIN":
        school_id = user.school_id

    elif role == "ADMIN" and user.is_superuser:
        school_id = request.session.get("school")

    else:
        raise PermissionDenied

    if not school_id:
        return redirect("marklist_selection")

    school = get_object_or_404(
        School.objects.filter(approval_status="APPROVED"),
        pk=school_id,
    )

    academic_year_id = request.session.get("academic_year")
    classroom_id = request.session.get("classroom")
    subject_id = request.session.get("subject")
    grade_id = request.session.get("grade")
    semester = request.session.get("semester")
    assignment_id = request.session.get("assignment")

    if not all((
        academic_year_id,
        classroom_id,
        subject_id,
        grade_id,
        semester,
        assignment_id,
    )):
        return redirect("marklist_selection")

    if semester not in ("I", "II"):
        raise PermissionDenied

    academic_year = get_object_or_404(
        AcademicYear.objects.filter(school=school),
        pk=academic_year_id,
    )

    classroom = get_object_or_404(
        ClassRoom.objects.filter(
            school=school,
            grade_id=grade_id,
            grade__school=school,
        ).select_related(
            "school", "grade", "homeroom_teacher"
        ),
        pk=classroom_id,
    )

    subject = get_object_or_404(
        Subject.objects.filter(school=school),
        pk=subject_id,
    )

    valid_assignments = TeacherAssignment.objects.filter(
        classroom=classroom,
        subject=subject,
        teacher__school=school,
        is_active=True,
    ).select_related("teacher__user")

    if teacher:
        valid_assignments = valid_assignments.filter(teacher=teacher)

    assignment = get_object_or_404(
        valid_assignments,
        pk=assignment_id,
    )

    school_name = school.school_name
    principal_name = school.principal or "N/A"

    assigned_user = assignment.teacher.user
    teacher_name = (
        f"{assigned_user.first_name} {assigned_user.last_name}"
    ).strip() or assigned_user.username

    homeroom_teacher_name = "N/A"
    if classroom.homeroom_teacher:
        home_user = classroom.homeroom_teacher
        homeroom_teacher_name = (
            f"{home_user.first_name} {home_user.last_name}"
        ).strip() or home_user.username

    department_head = "N/A"
    if subject.department:
        department_head = (
            getattr(subject.department, "head_name", None) or "N/A"
        )

    record_office_name = "N/A"

    students = StudentProfile.objects.filter(
        classroom=classroom,
        school_id=school.pk,
        is_active=True,
    ).order_by("student_id")

    if request.method == "POST":
        if role == "ADMIN":
            raise PermissionDenied

        action = request.POST.get("action")

        if action == "delete":
            MarkList.objects.filter(
                classroom=classroom,
                subject=subject,
                academic_year=academic_year,
                semester=semester,
            ).delete()

            StudentResult.objects.filter(
                student__classroom=classroom,
                student__school_id=school.pk,
                subject=subject,
                academic_year=academic_year,
                semester=semester,
            ).delete()

            return redirect("marklist")

        if action in ("save", "submit"):
            saved_count = 0

            for student in students:
                test1 = safe_float(request.POST.get(f"test1_{student.id}"))
                test2 = safe_float(request.POST.get(f"test2_{student.id}"))
                quiz = safe_float(request.POST.get(f"quiz_{student.id}"))
                assignment1 = safe_float(
                    request.POST.get(f"assignment1_{student.id}")
                )
                assignment2 = safe_float(
                    request.POST.get(f"assignment2_{student.id}")
                )
                mid = safe_float(request.POST.get(f"mid_{student.id}"))
                final = safe_float(request.POST.get(f"final_{student.id}"))

                total = (
                    test1 + test2 + quiz
                    + assignment1 + assignment2 + mid + final
                )

                MarkList.objects.update_or_create(
                    student=student,
                    classroom=classroom,
                    subject=subject,
                    academic_year=academic_year,
                    semester=semester,
                    defaults={
                        "student_name": student.full_name,
                        "sex": student.gender,
                        "age": calculate_age(student.date_of_birth),
                        "test1": test1,
                        "test2": test2,
                        "quiz": quiz,
                        "assignment1": assignment1,
                        "assignment2": assignment2,
                        "mid": mid,
                        "final": final,
                        "total": total,
                        "submitted": action == "submit",
                    },
                )

                StudentResult.objects.update_or_create(
                    student=student,
                    subject=subject,
                    academic_year=academic_year,
                    semester=semester,
                    defaults={
                        "test1": test1,
                        "test2": test2,
                        "quiz": quiz,
                        "assignment1": assignment1,
                        "assignment2": assignment2,
                        "mid1": mid,
                        "mid2": 0,
                        "final": final,
                    },
                )

                saved_count += 1

            print("MARKLIST SAVED:", saved_count)
            return redirect("marklist")

    marks = MarkList.objects.filter(
        classroom=classroom,
        subject=subject,
        academic_year=academic_year,
        semester=semester,
    )

    mark_dict = {
        mark.student_id: mark
        for mark in marks
    }

    for student in students:
        mark = mark_dict.get(student.id)

        student.mark_test1 = mark.test1 if mark else 0
        student.mark_test2 = mark.test2 if mark else 0
        student.mark_quiz = mark.quiz if mark else 0
        student.mark_assignment1 = mark.assignment1 if mark else 0
        student.mark_assignment2 = mark.assignment2 if mark else 0
        student.mark_mid = mark.mid if mark else 0
        student.mark_final = mark.final if mark else 0

        student.ca_total = (
            student.mark_test1
            + student.mark_test2
            + student.mark_quiz
            + student.mark_assignment1
            + student.mark_assignment2
            + student.mark_mid
        )

        student.mark_total = mark.total if mark else 0

    context = {
        "students": students,
        "mark_dict": mark_dict,
        "school_name": school_name,
        "teacher_name": teacher_name,
        "homeroom_teacher_name": homeroom_teacher_name,
        "department_head": department_head,
        "principal_name": principal_name,
        "semester": semester,
        "subject": subject,
        "classroom": classroom,
        "school": school,
        "academic_year": academic_year,
        "record_office_name": record_office_name,
    }

    return render(
        request,
        "results/marklist.html",
        context,
    )


@login_required
@user_passes_test(is_teacher_or_admin)
def roster(request):
    """
    Semester Roster

    Roster tokko yeroo hunda:
    - School
    - Grade
    - Classroom
    - Academic Year
    - Semester

    irratti hundaa'a.

    MarkList irraa subject fi mark fudhata.
    Semester I fi II walitti hin makamu.
    """

    # ==========================================================
    user = request.user
    role = getattr(user, "role", None)

    if not user.is_active:
        raise PermissionDenied

    if role == "ADMIN":
        if not user.is_superuser:
            raise PermissionDenied
    elif role == "SCHOOL_ADMIN":
        if user.is_superuser or not user.school_id:
            raise PermissionDenied
    elif role == "TEACHER":
        if user.is_superuser:
            raise PermissionDenied
        teacher = getattr(user, "teacher_profile", None)
        if not teacher or not teacher.is_active or not teacher.school_id:
            raise PermissionDenied
    else:
        raise PermissionDenied
    if role == "ADMIN" and request.method not in ("GET", "HEAD", "OPTIONS"):
        raise PermissionDenied


    # 1. GET SELECTION
    # ==========================================================

    school_id = (
        request.GET.get("school")
        or request.session.get("school")
    )

    grade_id = (
        request.GET.get("grade")
        or request.session.get("grade")
    )

    classroom_id = (
        request.GET.get("classroom")
        or request.session.get("classroom")
    )

    academic_year_id = (
        request.GET.get("academic_year")
        or request.session.get("academic_year")
    )

    semester = (
        request.GET.get("semester")
        or request.session.get("semester")
        or "I"
    )

    # ==========================================================
    # 2. VALIDATE SELECTION
    # ==========================================================

    if not academic_year_id:
        return redirect("result_selection")

    if not classroom_id:
        return redirect("roster_selection")

    if semester not in ["I", "II"]:
        semester = "I"

    # ==========================================================
    # 3. ACADEMIC YEAR
    # ==========================================================

    academic_year = get_object_or_404(
        AcademicYear,
        id=academic_year_id
    )

    # ==========================================================
    # 4. CLASSROOM QUERYSET
    # ==========================================================

    classroom_qs = (
        ClassRoom.objects
        .select_related(
            "school",
            "grade",
            "homeroom_teacher"
        )
        .filter(school__approval_status="APPROVED")
        .order_by("name")
    )

    if role == "SCHOOL_ADMIN":
        if school_id and str(school_id) != str(user.school_id):
            raise PermissionDenied
        school_id = user.school_id

    elif role == "TEACHER":
        if school_id and str(school_id) != str(teacher.school_id):
            raise PermissionDenied
        school_id = teacher.school_id

    if school_id:
        classroom_qs = classroom_qs.filter(
            school_id=school_id
        )

    if grade_id:
        classroom_qs = classroom_qs.filter(
            grade_id=grade_id
        )

    # ==========================================================
    # 5. SELECTED CLASSROOM
    # ==========================================================

    classroom = get_object_or_404(
        classroom_qs,
        id=classroom_id
    )

    # ==========================================================
    # 6. SCHOOL
    # ==========================================================

    school = classroom.school if classroom else None

    # ==========================================================
    if not school or school.approval_status != "APPROVED":
        raise PermissionDenied

    if academic_year.school_id != school.pk:
        raise PermissionDenied

    if role == "SCHOOL_ADMIN" and school.pk != user.school_id:
        raise PermissionDenied

    if role == "TEACHER":
        if school.pk != teacher.school_id:
            raise PermissionDenied
        if not TeacherAssignment.objects.filter(
            teacher=teacher,
            classroom=classroom,
            is_active=True,
        ).exists():
            raise PermissionDenied

    # 7. STUDENTS
    # ==========================================================

    students = (
        StudentProfile.objects
        .filter(
            classroom=classroom,
            school_id=school.pk,
            is_active=True
        )
        .order_by("student_id")
    )

    # ==========================================================
    # 8. SUBJECTS
    #
    # IMPORTANT:
    # Subject kan MarkList keessatti semester kana,
    # academic year kana fi classroom kana keessatti
    # qabame qofa fudhanna.
    # ==========================================================

    subject_ids = (
        MarkList.objects
        .filter(
            classroom=classroom,
            academic_year=academic_year,
            semester=semester
        )
        .values_list(
            "subject_id",
            flat=True
        )
        .distinct()
    )

    subjects = (
        Subject.objects
        .filter(id__in=subject_ids, school=school)
        .order_by("name")
    )

    # ==========================================================
    # 9. LOAD ALL MARKS AT ONCE
    #
    # Student tokkoon tokkoon subject irratti database
    # irra deddeebi'anii hin gaafannu.
    # ==========================================================

    marks = (
        MarkList.objects
        .filter(
            classroom=classroom,
            academic_year=academic_year,
            semester=semester
        )
        .select_related(
            "student",
            "subject"
        )
    )

    # ==========================================================
    # 10. MARK DICTIONARY
    #
    # (student_id, subject_id) -> MarkList
    # ==========================================================

    mark_dict = {
        (mark.student_id, mark.subject_id): mark
        for mark in marks
    }

    # ==========================================================
    # 11. BUILD ROSTER
    # ==========================================================

    roster_data = []

    for student in students:

        subject_marks = {}

        total = 0.0
        subject_count = 0
        missing_subject = 0

        # ------------------------------------------------------
        # SUBJECT BY SUBJECT
        # ------------------------------------------------------

        for subject in subjects:

            mark_obj = mark_dict.get(
                (student.id, subject.id)
            )

            if mark_obj is not None:

                mark = safe_float(
                    mark_obj.total
                )

                subject_marks[subject.name] = mark

                total += mark

            else:

                # Mark hin jirre
                subject_marks[subject.name] = 0

                missing_subject += 1

            subject_count += 1

        # ======================================================
        # 12. AVERAGE
        # ======================================================

        if subject_count > 0:
            average = round(
                total / subject_count,
                2
            )
        else:
            average = 0

        # ======================================================
        # 13. STATUS
        # ======================================================

        status = calculate_roster_status(average, missing_subject, classroom.school_id)

        # ======================================================
        # 14. ADD STUDENT
        # ======================================================

        roster_data.append(
            {
                "student": student,

                "age": calculate_age(
                    student.date_of_birth
                ),

                "subjects": subject_marks,

                "total": round(
                    total,
                    2
                ),

                "average": average,

                "rank": 0,

                "status": status,
            }
        )

    # ==========================================================
    # 15. RANKING
    # ==========================================================

    ranking = sorted(
        roster_data,
        key=lambda row: row["average"],
        reverse=True
    )

    # ==========================================================
    # 16. COMPETITION RANK
    #
    # Fakkeenya:
    # 95 -> 1
    # 95 -> 1
    # 90 -> 3
    # ==========================================================

    previous_average = None
    current_rank = 0

    for index, row in enumerate(
        ranking,
        start=1
    ):

        if (
            previous_average is None
            or row["average"] != previous_average
        ):
            current_rank = index

        row["rank"] = current_rank

        previous_average = row["average"]

# ==========================================================
        # SAVE SEMESTER ROSTER
        # ==========================================================
        #
        # Roster tokko:
        # School
        # Grade
        # Classroom
        # Academic Year
        # Semester
        # Student
        # Subject
        #
        # irratti adda baafama.
        #
        # MarkList irraa subject-level data gara Roster tti kuufama.
        # ==========================================================

        if role not in ("ADMIN", "SUPERADMIN"):
            for row in ranking:

                student = row["student"]

                for subject in subjects:

                    subject_mark = row["subjects"].get(
                        subject.name,
                        0
                    )

                    Roster.objects.update_or_create(
                        student=student,
                        classroom=classroom,
                        academic_year=academic_year,
                        semester=semester,
                        subject=subject,
                        defaults={
                            "total": subject_mark,

                            "average": subject_mark,

                            "rank_sem1": (
                                row["rank"]
                                if semester == "I"
                                else 0
                            ),

                            "rank_sem2": (
                                row["rank"]
                                if semester == "II"
                                else 0
                            ),

                            "rank_annual": 0,

                            "status": row["status"],
                        },
                    )
     # ==========================================================
    # 17. FOOTER INFORMATION
    # ==========================================================

    homeroom_teacher_name = "N/A"
    department_head = "N/A"
    principal_name = "N/A"

    # ----------------------------------------------------------
    # HOMEROOM TEACHER
    # ----------------------------------------------------------

    if classroom.homeroom_teacher:

        user = classroom.homeroom_teacher

        homeroom_teacher_name = (
            f"{user.first_name} {user.last_name}"
        ).strip()

        if not homeroom_teacher_name:
            homeroom_teacher_name = user.username

    # ----------------------------------------------------------
    # PRINCIPAL
    # ----------------------------------------------------------

    if school and school.principal:

        principal_name = school.principal

    # ----------------------------------------------------------
    # DEPARTMENT HEAD
    # ----------------------------------------------------------

    first_subject = subjects.first()

    if first_subject and first_subject.department:

        department_head = (
            first_subject.department.head_name
            or "N/A"
        )

    # ==========================================================
    # 18. RENDER
    # ==========================================================

    return render(
        request,
        "results/roster.html",
        {
            "classrooms": classroom_qs,

            "school": school,

            "classroom": classroom,

            "academic_year": academic_year,

            "semester": semester,

            "subjects": subjects,

            "roster": ranking,

            "homeroom_teacher_name": (
                homeroom_teacher_name
            ),

            "department_head": (
                department_head
            ),

            "principal_name": (
                principal_name
            ),
        }
    )


# ==========================
# AGE CALCULATION
# ==========================

def calculate_age(birth_date):

    if not birth_date:
        return None

    today = date.today()

    age = today.year - birth_date.year


    if (
        today.month,
        today.day
    ) < (
        birth_date.month,
        birth_date.day
    ):

        age -= 1


    return age



# ==========================
# STATUS FROM RESULT FORMULA
# ==========================

def calculate_roster_status(
    average,
    missing_subject,
    school_id
):
    """
    Determine annual roster status using the active
    ResultFormula.status_formula rules.
    """

    formula = ResultFormula.objects.filter(
        school_id=school_id,
        name="roster_annual",
        is_active=True
    ).first()

    if formula is None:
        return "N/A"

    import ast
    import operator

    values = {
        "average": float(average),
        "missing_subject": int(missing_subject),
        "pass_mark": float(formula.pass_mark),
    }

    comparisons = {
        ast.Gt: operator.gt,
        ast.GtE: operator.ge,
        ast.Lt: operator.lt,
        ast.LtE: operator.le,
        ast.Eq: operator.eq,
        ast.NotEq: operator.ne,
    }

    def check_condition(condition):
        node = ast.parse(condition, mode="eval").body

        if not isinstance(node, ast.Compare):
            raise ValueError("Unsupported condition")

        if len(node.ops) != 1 or len(node.comparators) != 1:
            raise ValueError("Unsupported comparison")

        left = node.left
        right = node.comparators[0]
        operation = comparisons.get(type(node.ops[0]))

        if operation is None:
            raise ValueError("Unsupported operator")

        if isinstance(left, ast.Name):
            left_value = values[left.id]
        elif isinstance(left, ast.Constant) and isinstance(left.value, (int, float)):
            left_value = left.value
        else:
            raise ValueError("Unsupported left value")

        if isinstance(right, ast.Name):
            right_value = values[right.id]
        elif isinstance(right, ast.Constant) and isinstance(right.value, (int, float)):
            right_value = right.value
        else:
            raise ValueError("Unsupported right value")

        return operation(left_value, right_value)

    for line in formula.status_formula.splitlines():
        line = line.strip()

        if not line or " if " not in line:
            continue

        status, condition = line.split(" if ", 1)

        try:
            if check_condition(condition.strip()):
                return status.strip().upper()
        except (ValueError, SyntaxError, KeyError, TypeError):
            continue

    return "N/A"


def get_roster_status(student, year=None):
    """
    Get student roster status safely
    """

    # Yoo student hin jirre
    if not student:
        return "N/A"

    # Yoo status field qabaate
    if hasattr(student, "status") and student.status:
        return student.status

    # Default
    return "Active"

@login_required
@user_passes_test(is_teacher_or_admin)
def roster_annual(request):
    user = request.user
    role = getattr(user, "role", None)

    if not user.is_active:
        raise PermissionDenied

    if role == "ADMIN":
        if not user.is_superuser:
            raise PermissionDenied
    elif role == "SCHOOL_ADMIN":
        if user.is_superuser or not user.school_id:
            raise PermissionDenied
    elif role == "TEACHER":
        if user.is_superuser:
            raise PermissionDenied
        teacher = getattr(user, "teacher_profile", None)
        if not teacher or not teacher.is_active or not teacher.school_id:
            raise PermissionDenied
    else:
        raise PermissionDenied
    if role == "ADMIN" and request.method not in ("GET", "HEAD", "OPTIONS"):
        raise PermissionDenied


    # ==========================================================
    # ANNUAL ROSTER FILTER VALUES
    # ==========================================================

    school_id = request.GET.get("school")

    grade_id = request.GET.get("grade")

    classroom_id = request.GET.get("classroom")

    academic_year_id = request.GET.get("academic_year")

    # ----------------------------------------------------------
    # If GET values are missing, use ANNUAL session values
    # ----------------------------------------------------------

    if not school_id:
        school_id = request.session.get("annual_school")

    if not grade_id:
        grade_id = request.session.get("annual_grade")

    if not classroom_id:
        classroom_id = request.session.get("annual_classroom")

    if not academic_year_id:
        academic_year_id = request.session.get(
            "annual_academic_year"
        )

    print("==========================================")
    print("ANNUAL ROSTER")
    print("school_id       =", school_id)
    print("grade_id        =", grade_id)
    print("classroom_id    =", classroom_id)
    print("academic_year_id=", academic_year_id)
    print("==========================================")


    # ==========================================================
    # 2. CLASSROOMS
    if role == "SCHOOL_ADMIN":
        if school_id and str(school_id) != str(user.school_id):
            raise PermissionDenied
        school_id = user.school_id

    elif role == "TEACHER":
        if school_id and str(school_id) != str(teacher.school_id):
            raise PermissionDenied
        school_id = teacher.school_id

    classrooms = ClassRoom.objects.filter(
        school__approval_status="APPROVED"
    ).order_by("name")

    if school_id:
        classrooms = classrooms.filter(school_id=school_id)

    if grade_id:
        classrooms = classrooms.filter(grade_id=grade_id)

    if role == "TEACHER":
        assigned_classroom_ids = TeacherAssignment.objects.filter(
            teacher=teacher,
            is_active=True,
        ).values_list("classroom_id", flat=True)
        classrooms = classrooms.filter(id__in=assigned_classroom_ids)

    # 3. SELECT CLASSROOM
    if classroom_id:
        classroom = get_object_or_404(classrooms, id=classroom_id)
    else:
        classroom = classrooms.first()

    if not classroom:
        return render(
            request,
            "results/roster_annual.html",
            {
                "classrooms": classrooms,
                "roster": [],
                "subjects": [],
                "academic_year": None,
            }
        )

    school = classroom.school
    if not school or school.approval_status != "APPROVED":
        raise PermissionDenied

    if role == "SCHOOL_ADMIN" and school.pk != user.school_id:
        raise PermissionDenied

    if role == "TEACHER":
        if school.pk != teacher.school_id:
            raise PermissionDenied
        if not TeacherAssignment.objects.filter(
            teacher=teacher,
            classroom=classroom,
            is_active=True,
        ).exists():
            raise PermissionDenied

    # 4. SELECT ACADEMIC YEAR
    if academic_year_id:
        academic_year = get_object_or_404(
            AcademicYear,
            id=academic_year_id,
            school=school,
        )
    else:
        academic_year = AcademicYear.objects.filter(
            school=school,
            is_active=True,
        ).first()

    if not academic_year:
        return render(
            request,
            "results/roster_annual.html",
            {
                "classrooms": classrooms,
                "roster": [],
                "subjects": [],
                "academic_year": None,
            }
        )

    # 6. STUDENTS
    # ==========================================================
    students = StudentProfile.objects.filter(
        classroom=classroom,
        school_id=school.pk,
        is_active=True
    ).order_by("student_id")

    # ==========================================================
    # 7. SUBJECTS
    # ==========================================================
    subjects = Subject.objects.filter(school=school).order_by("name")

# ==========================================================
    # 8. ANNUAL ROSTER DATA
    # ==========================================================
    #
    # IMPORTANT:
    #
    # Annual Roster KALLATTII MarkList irraa hin dubbisu.
    #
    # Inni:
    #
    #       Semester I Roster
    #              +
    #       Semester II Roster
    #
    # irraa data fudhata.
    #
    # Roster amma:
    #
    # School
    # Grade
    # Classroom
    # Academic Year
    # Semester
    # Student
    # Subject
    #
    # irratti hundaa'a.
    #
    # Kanaaf student tokkoof subject hunda walitti qabna.
    # ==========================================================

    roster = []

    # ----------------------------------------------------------
    # LOAD ALL SEMESTER ROSTER DATA AT ONCE
    # ----------------------------------------------------------

    semester1_rows = (
        Roster.objects
        .filter(
            classroom=classroom,
            academic_year=academic_year,
            semester="I",
            student__in=students,
        )
        .select_related(
            "student",
            "subject",
        )
    )

    semester2_rows = (
        Roster.objects
        .filter(
            classroom=classroom,
            academic_year=academic_year,
            semester="II",
            student__in=students,
        )
        .select_related(
            "student",
            "subject",
        )
    )

    # ----------------------------------------------------------
    # CREATE DICTIONARIES
    #
    # (student_id, subject_id) -> Roster
    # ----------------------------------------------------------

    semester1_dict = {
        (
            row.student_id,
            row.subject_id,
        ): row
        for row in semester1_rows
    }

    semester2_dict = {
        (
            row.student_id,
            row.subject_id,
        ): row
        for row in semester2_rows
    }

    # ==========================================================
    # BUILD ANNUAL ROSTER
    # ==========================================================

    for student in students:

        subject_data = {}

        total_sem1 = 0.0
        total_sem2 = 0.0
        total_annual = 0.0

        subject_count = 0
        missing_subject = 0

        # ------------------------------------------------------
        # SUBJECT BY SUBJECT
        # ------------------------------------------------------

        for subject in subjects:

            semester1_roster = semester1_dict.get(
                (
                    student.id,
                    subject.id,
                )
            )

            semester2_roster = semester2_dict.get(
                (
                    student.id,
                    subject.id,
                )
            )

            # --------------------------------------------------
            # SEMESTER I SUBJECT TOTAL
            # --------------------------------------------------

            sem1 = (
                float(semester1_roster.total)
                if semester1_roster
                else 0.0
            )

            # --------------------------------------------------
            # SEMESTER II SUBJECT TOTAL
            # --------------------------------------------------

            sem2 = (
                float(semester2_roster.total)
                if semester2_roster
                else 0.0
            )

            # --------------------------------------------------
            # ANNUAL SUBJECT VALUE
            #
            # Semester I + Semester II / 2
            # --------------------------------------------------

            annual = round(
                (sem1 + sem2) / 2,
                2
            )

            # --------------------------------------------------
            # SUBJECT DATA
            # --------------------------------------------------

            subject_data[subject.name] = {
                "sem1": sem1,
                "sem2": sem2,
                "annual": annual,
            }

            # --------------------------------------------------
            # STUDENT TOTALS
            # --------------------------------------------------

            total_sem1 += sem1
            total_sem2 += sem2
            total_annual += annual

            subject_count += 1

            # --------------------------------------------------
            # MISSING SUBJECT
            #
            # Student subject tokko semester lamaanuu qabaachuu
            # qaba.
            # --------------------------------------------------

            if (
                semester1_roster is None
                or semester2_roster is None
            ):
                missing_subject += 1

        # ======================================================
        # AVERAGES
        # ======================================================

        if subject_count > 0:

            avg_sem1 = round(
                total_sem1 / subject_count,
                2
            )

            avg_sem2 = round(
                total_sem2 / subject_count,
                2
            )

            avg_annual = round(
                total_annual / subject_count,
                2
            )

        else:

            avg_sem1 = 0
            avg_sem2 = 0
            avg_annual = 0

        # ======================================================
        # SEMESTER RANK
        #
        # Rank Semester Roster keessatti duraan kuufame irraa
        # fudhatama.
        #
        # Subject tokko tokko keessatti rank wal fakkaata,
        # kanaaf subject tokko irraa qofa dubbifna.
        # ======================================================

        semester1_rank = 0
        semester2_rank = 0

        first_sem1 = None
        first_sem2 = None

        for subject in subjects:

            if first_sem1 is None:

                first_sem1 = semester1_dict.get(
                    (
                        student.id,
                        subject.id,
                    )
                )

            if first_sem2 is None:

                first_sem2 = semester2_dict.get(
                    (
                        student.id,
                        subject.id,
                    )
                )

            if first_sem1 and first_sem1.rank_sem1:
                semester1_rank = first_sem1.rank_sem1

            if first_sem2 and first_sem2.rank_sem2:
                semester2_rank = first_sem2.rank_sem2

            if semester1_rank and semester2_rank:
                break

        # ======================================================
        # STATUS
        # ======================================================

        if missing_subject > 0:

            status = "INCOMPLETE"

        else:

            status = calculate_roster_status(avg_annual, 0, classroom.school_id)

        # ======================================================
        # ADD STUDENT
        # ======================================================

        roster.append(
            {
                "student": student,

                "age": calculate_age(
                    student.date_of_birth
                ),

                "subjects": subject_data,

                "total_sem1": round(
                    total_sem1,
                    2
                ),

                "total_sem2": round(
                    total_sem2,
                    2
                ),

                "total_av": round(
                    total_annual,
                    2
                ),

                "avg_sem1": round(
                    avg_sem1,
                    2
                ),

                "avg_sem2": round(
                    avg_sem2,
                    2
                ),

                "avg_av": round(
                    avg_annual,
                    2
                ),

                "rank_sem1": semester1_rank,

                "rank_sem2": semester2_rank,

                "rank_av": 0,

                "status": status,
            }
        )


# ==========================================================
    # 9. RANKING
    # ==========================================================
    #
    # Semester I fi Semester II rank:
    # Semester Roster irraa fudhatama.
    #
    # Annual rank qofa asitti shallagama.
    #
    # Competition ranking:
    # 95 -> 1
    # 95 -> 1
    # 90 -> 3
    # ==========================================================

    ranking_annual = sorted(
        roster,
        key=lambda row: row["avg_av"],
        reverse=True
    )

    previous_average = None
    current_rank = 0

    for index, row in enumerate(
        ranking_annual,
        start=1
    ):

        current_average = row["avg_av"]

        if (
            previous_average is None
            or current_average != previous_average
        ):
            current_rank = index

        row["rank_av"] = current_rank

        previous_average = current_average
# ==========================================================
    # 12. SAVE ANNUAL ROSTER
    # ==========================================================
    #
    # Annual Roster:
    # Semester I Roster fi Semester II Roster irraa
    # total, average fi rank walitti qaba.
    #
    # Semester Roster hin haqamu, hin overwrite ta'u.
    # ==========================================================

    if role not in ("ADMIN", "SUPERADMIN"):
        for row in roster:

            Roster.objects.update_or_create(
                student=row["student"],
                classroom=classroom,
                academic_year=academic_year,
                semester="I",
                subject=None,
                defaults={
                    "total": row["total_av"],
                    "average": row["avg_av"],
                    "rank_sem1": row["rank_sem1"],
                    "rank_sem2": row["rank_sem2"],
                    "rank_annual": row["rank_av"],
                    "status": row["status"],
                },
            )

    # ==========================================================
    # 13. FOOTER INFORMATION
    # ==========================================================
    homeroom_teacher_name = "N/A"
    department_head = "N/A"
    principal_name = "N/A"

    # ----------------------------------------------------------
    # HOME ROOM TEACHER
    # ----------------------------------------------------------
    if classroom.homeroom_teacher:

        user = classroom.homeroom_teacher

        homeroom_teacher_name = (
            f"{user.first_name} "
            f"{user.last_name}"
        ).strip()

        if not homeroom_teacher_name:
            homeroom_teacher_name = user.username

    # ----------------------------------------------------------
    # PRINCIPAL
    # ----------------------------------------------------------
    if classroom.school:

        principal_name = (
            classroom.school.principal
            if classroom.school.principal
            else "N/A"
        )

    # ----------------------------------------------------------
    # DEPARTMENT HEAD
    # ----------------------------------------------------------
    department = (
        subjects.first().department
        if subjects.exists()
        else None
    )

    if department:
        department_head = (
            department.head_name
            or "N/A"
        )

    # ==========================================================
    # 14. RENDER
    # ==========================================================
    return render(
        request,
        "results/roster_annual.html",
        {
            "classrooms": classrooms,

            "classroom": classroom,

            "academic_year": academic_year,

            "subjects": subjects,

            "roster": roster,

            "homeroom_teacher_name":
                homeroom_teacher_name,

            "department_head":
                department_head,

            "principal_name":
                principal_name,
        }
    )








# ==========================
# TRANSFER MARKLIST TO ROSTER
# ==========================

@login_required
@user_passes_test(is_teacher_or_admin)
def transfer_marklist_to_roster(request):
    from django.db import transaction
    from django.contrib import messages

    user = request.user
    role = getattr(user, "role", None)

    if not user.is_authenticated or not user.is_active:
        return redirect("web-login")

    # Global roles must be exact, active superuser accounts.
    if role == "ADMIN":
        if not user.is_superuser:
            messages.error(request, "Invalid global administrator permissions.")
            return redirect("roster")

        # ADMIN fi SUPERADMIN: view-only; transfer gochuu hin danda'an.
        if request.method == "POST":
            messages.error(
                request,
                "You have read-only access. Marklist transfer is not allowed."
            )
            return redirect("roster")
    elif role not in ("SCHOOL_ADMIN", "TEACHER"):
        messages.error(request, "You are not allowed to transfer marks.")
        return redirect("roster")

    year_id = request.session.get("academic_year")
    classroom_id = request.session.get("classroom")
    subject_id = request.session.get("subject")

    if not all([year_id, classroom_id, subject_id]):
        messages.error(
            request,
            "Please select the academic year, classroom and subject first."
        )
        return redirect("marklist_selection")

    # Filannoo sadan mana barumsaa tokko irraa ta'uu mirkaneessi.
    classroom = get_object_or_404(
        ClassRoom.objects.select_related("school"),
        pk=classroom_id,
        school__approval_status="APPROVED",
    )
    school = classroom.school

    academic_year = get_object_or_404(
        AcademicYear,
        pk=year_id,
        school=school,
    )
    subject = get_object_or_404(
        Subject,
        pk=subject_id,
        school=school,
    )

    teacher_profile = None

    if role == "SCHOOL_ADMIN":
        if user.is_superuser or user.school_id != school.pk:
            messages.error(
                request,
                "You can only transfer marks for your own school."
            )
            return redirect("roster")

    elif role == "TEACHER":
        if user.is_superuser:
            messages.error(request, "Invalid teacher account permissions.")
            return redirect("roster")

        teacher_profile = getattr(user, "teacher_profile", None)

        if (
            not teacher_profile
            or not teacher_profile.is_active
            or teacher_profile.school_id != school.pk
        ):
            messages.error(request, "Your teacher profile is not valid for this school.")
            return redirect("roster")

        assigned = TeacherAssignment.objects.filter(
            teacher=teacher_profile,
            classroom=classroom,
            subject=subject,
            is_active=True,
        ).exists()

        if not assigned:
            messages.error(
                request,
                "You are not assigned to this classroom and subject."
            )
            return redirect("roster")

    if request.method == "POST":
        semester = request.POST.get("semester")

        if semester not in ("I", "II"):
            messages.error(request, "Invalid semester selection.")
            return redirect("transfer_marklist_to_roster")

        if semester != request.session.get("semester"):
            messages.error(
                request,
                "The selected semester does not match the marklist selection."
            )
            return redirect("transfer_marklist_to_roster")

        filters = {
            "academic_year": academic_year,
            "classroom": classroom,
            "subject": subject,
            "semester": semester,
            "student__isnull": False,
            "student__school": school,
        }

        marks = MarkList.objects.filter(**filters)

        if not marks.exists():
            messages.warning(request, "No marks found for this selection.")
            return redirect("roster")

        with transaction.atomic():
            for mark in marks:
                StudentResult.objects.update_or_create(
                    student=mark.student,
                    subject=mark.subject,
                    academic_year=mark.academic_year,
                    semester=mark.semester,
                    defaults={
                        "test1": mark.test1,
                        "test2": mark.test2,
                        "quiz": mark.quiz,
                        "assignment1": mark.assignment1,
                        "assignment2": mark.assignment2,
                        "mid1": mark.mid,
                        "final": mark.final,
                    },
                )

                mark.transferred = True
                mark.save(update_fields=["transferred"])

        messages.success(
            request,
            "Selected marklist was transferred successfully."
        )
        return redirect("roster")

    return render(
        request,
        "results/transfer.html",
        {
            "academic_year_id": year_id,
            "classroom_id": classroom_id,
            "subject_id": subject_id,
            "semester": request.session.get("semester"),
        },
    )



# DOWNLOAD MARKLIST PDF
# ==========================

@login_required
@user_passes_test(is_teacher_or_admin)
def download_marklist(request):
    if request.method != "GET":
        raise PermissionDenied

    user = request.user
    role = getattr(user, "role", None)

    if not user.is_authenticated or not user.is_active:
        return redirect("web-login")

    if role not in ("ADMIN", "SCHOOL_ADMIN", "TEACHER"):
        return redirect("result_selection")

    academic_year_id = request.session.get("academic_year")
    semester = request.session.get("semester")
    classroom_id = request.session.get("classroom")
    subject_id = request.session.get("subject")

    if not academic_year_id or not semester:
        return redirect("result_selection")

    if not classroom_id or not subject_id:
        return redirect("result_selection")

    classroom = get_object_or_404(
        ClassRoom.objects.select_related("school"),
        pk=classroom_id,
        school__approval_status="APPROVED",
    )
    school = classroom.school

    if role == "ADMIN":
        if not user.is_superuser:
            return redirect("result_selection")

    elif role == "SCHOOL_ADMIN":
        if user.is_superuser or user.school_id != school.pk:
            return redirect("result_selection")

    elif role == "TEACHER":
        if user.is_superuser:
            return redirect("result_selection")

        teacher = getattr(user, "teacher_profile", None)
        if (
            not teacher
            or not teacher.is_active
            or teacher.school_id != school.pk
        ):
            return redirect("result_selection")

        assigned = TeacherAssignment.objects.filter(
            teacher=teacher,
            classroom=classroom,
            subject_id=subject_id,
            is_active=True,
        ).exists()

        if not assigned:
            return redirect("result_selection")

    subject = get_object_or_404(
        Subject,
        pk=subject_id,
        school=school,
    )

    academic_year = get_object_or_404(
        AcademicYear,
        pk=academic_year_id,
        school=school,
    )

    marks = (
        MarkList.objects
        .filter(
            classroom=classroom,
            subject=subject,
            academic_year=academic_year,
            semester=semester,
            student__isnull=False,
            student__school=school,
        )
        .select_related("student", "student__user")
        .order_by("student_id", "-updated_at", "-id")
    )

    unique_marks = []
    seen_students = set()

    for mark in marks:
        if not mark.student_id:
            continue

        if mark.student_id in seen_students:
            continue

        seen_students.add(mark.student_id)
        unique_marks.append(mark)
    # ---------------------------------
    # PDF RESPONSE
    # ---------------------------------
    response = HttpResponse(
        content_type="application/pdf"
    )

    response["Content-Disposition"] = (
        'attachment; filename="marklist.pdf"'
    )

    doc = SimpleDocTemplate(
        response,
        pagesize=A4,
        rightMargin=20,
        leftMargin=20,
        topMargin=25,
        bottomMargin=25,
    )

    elements = []

    styles = getSampleStyleSheet()

    # ---------------------------------
    # TITLE
    # ---------------------------------
    elements.append(
        Paragraph(
            "OFFICIAL STUDENT MARK LIST",
            styles["Title"]
        )
    )

    elements.append(
        Spacer(1, 10)
    )

    # ---------------------------------
    # SCHOOL INFORMATION
    # ---------------------------------
    school = getattr(
        classroom,
        "school",
        None
    )

    academic_year = getattr(
        classroom,
        "academic_year",
        None
    )

    school_name = (
        school.school_name
        if school
        else ""
    )

    academic_year_name = (
        academic_year.name
        if academic_year
        else ""
    )

    teacher_name = ""

    if hasattr(request.user, "teacher_profile"):

        teacher = request.user.teacher_profile

        if teacher.user:
            teacher_name = (
                teacher.user.get_full_name()
                or teacher.user.username
            )

    # ---------------------------------
    # INFORMATION TABLE
    # ---------------------------------
    info_data = [
        [
            "School:",
            school_name,
            "Academic Year:",
            academic_year_name,
        ],
        [
            "Grade:",
            str(
                getattr(
                    classroom,
                    "grade",
                    ""
                )
            ),
            "Section:",
            str(classroom),
        ],
        [
            "Subject:",
            subject.name,
            "Semester:",
            semester,
        ],
        [
            "Subject Teacher:",
            teacher_name,
            "",
            "",
        ],
    ]

    info_table = Table(
        info_data,
        colWidths=[
            75,
            190,
            90,
            130,
        ]
    )

    info_table.setStyle(
        TableStyle([
            (
                "GRID",
                (0, 0),
                (-1, -1),
                0.5,
                colors.black
            ),
            (
                "FONTNAME",
                (0, 0),
                (-1, -1),
                "Helvetica"
            ),
            (
                "ALIGN",
                (0, 0),
                (-1, -1),
                "LEFT"
            ),
            (
                "VALIGN",
                (0, 0),
                (-1, -1),
                "MIDDLE"
            ),
        ])
    )

    elements.append(info_table)

    elements.append(
        Spacer(1, 10)
    )

    # ---------------------------------
    # MARK TABLE
    # ---------------------------------
    data = [
        [
            "No",
            "Student Name",
            "Sex",
            "Age",
            "Test1",
            "Test2",
            "Quiz",
            "Ass1",
            "Ass2",
            "Mid",
            "CA",
            "Final",
            "Total",
        ]
    ]

    for number, mark in enumerate(
        unique_marks,
        start=1
    ):

        student_name = (
            mark.student_name
            or (
                mark.student.user.get_full_name()
                if mark.student and mark.student.user
                else ""
            )
        )

        ca_total = (
            float(mark.test1 or 0)
            + float(mark.test2 or 0)
            + float(mark.quiz or 0)
            + float(mark.assignment1 or 0)
            + float(mark.assignment2 or 0)
            + float(mark.mid or 0)
        )

        total = (
            ca_total
            + float(mark.final or 0)
        )

        data.append([
            number,
            student_name,
            mark.sex or "",
            mark.age or "",
            f"{float(mark.test1 or 0):.1f}",
            f"{float(mark.test2 or 0):.1f}",
            f"{float(mark.quiz or 0):.1f}",
            f"{float(mark.assignment1 or 0):.1f}",
            f"{float(mark.assignment2 or 0):.1f}",
            f"{float(mark.mid or 0):.1f}",
            f"{ca_total:.1f}",
            f"{float(mark.final or 0):.1f}",
            f"{total:.1f}",
        ])

    # ---------------------------------
    # TABLE
    # ---------------------------------
    table = Table(
        data,
        repeatRows=1,
        colWidths=[
            25,
            115,
            30,
            30,
            38,
            38,
            38,
            38,
            38,
            38,
            40,
            40,
            45,
        ],
    )

    table.setStyle(
        TableStyle([
            (
                "GRID",
                (0, 0),
                (-1, -1),
                0.5,
                colors.black
            ),

            (
                "BACKGROUND",
                (0, 0),
                (-1, 0),
                colors.lightgrey
            ),

            (
                "FONTNAME",
                (0, 0),
                (-1, 0),
                "Helvetica-Bold"
            ),

            (
                "ALIGN",
                (0, 0),
                (-1, -1),
                "CENTER"
            ),

            (
                "VALIGN",
                (0, 0),
                (-1, -1),
                "MIDDLE"
            ),

            (
                "FONTSIZE",
                (0, 0),
                (-1, -1),
                7
            ),

            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, 0),
                6
            ),

            (
                "TOPPADDING",
                (0, 0),
                (-1, 0),
                6
            ),
        ])
    )

    elements.append(table)

    elements.append(
        Spacer(1, 25)
    )

    # ---------------------------------
    # SIGNATURES
    # ---------------------------------
    signature_data = [
        [
            "Subject Teacher",
            "Department Head",
            "Principal",
        ],
        [
            teacher_name,
            "",
            "",
        ],
        [
            "Signature __________",
            "Signature __________",
            "Signature __________",
        ],
    ]

    signature_table = Table(
        signature_data,
        colWidths=[
            170,
            170,
            170,
        ],
    )

    signature_table.setStyle(
        TableStyle([
            (
                "ALIGN",
                (0, 0),
                (-1, -1),
                "CENTER"
            ),
            (
                "FONTNAME",
                (0, 0),
                (-1, 0),
                "Helvetica-Bold"
            ),
            (
                "FONTSIZE",
                (0, 0),
                (-1, -1),
                8
            ),
        ])
    )

    elements.append(
        signature_table
    )

    # ---------------------------------
    # BUILD PDF
    # ---------------------------------
    doc.build(elements)

    return response
 
# ==========================


# ==========================================
# REPORT CARD ACCESS CONTROL
# ==========================================

def _reportcard_students_for_user(request):
    user = request.user

    if (
        not user
        or not user.is_authenticated
        or not user.is_active
    ):
        raise PermissionDenied

    role = getattr(user, "role", None)

    students = StudentProfile.objects.filter(
        classroom__isnull=False,
        classroom__school__approval_status="APPROVED",
    ).select_related(
        "user",
        "school",
        "classroom__school",
        "classroom__grade",
    )

    # ADMIN and SUPERADMIN: global read-only access.
    if role == "ADMIN":
        if not user.is_superuser:
            raise PermissionDenied
        return students

    # SCHOOL_ADMIN: own approved school only.
    if role == "SCHOOL_ADMIN":
        school_id = getattr(user, "school_id", None)

        if user.is_superuser or not school_id:
            raise PermissionDenied

        if not School.objects.filter(
            pk=school_id,
            approval_status="APPROVED",
        ).exists():
            raise PermissionDenied

        return students.filter(classroom__school_id=school_id)

    # TEACHER: assigned classrooms in own approved school only.
    if role == "TEACHER":
        if user.is_superuser:
            raise PermissionDenied

        teacher = getattr(user, "teacher_profile", None)

        if (
            teacher is None
            or not teacher.is_active
            or not teacher.school_id
        ):
            raise PermissionDenied

        if not School.objects.filter(
            pk=teacher.school_id,
            approval_status="APPROVED",
        ).exists():
            raise PermissionDenied

        assignments = TeacherAssignment.objects.filter(
            teacher=teacher,
            is_active=True,
            classroom__school_id=teacher.school_id,
            subject__school_id=teacher.school_id,
        )

        return students.filter(
            classroom_id__in=assignments.values_list(
                "classroom_id",
                flat=True,
            )
        ).distinct()

    # STUDENT: own report only.
    if role == "STUDENT":
        if user.is_superuser:
            raise PermissionDenied

        profile = getattr(user, "student_profile", None)

        if profile is None or profile.classroom_id is None:
            raise PermissionDenied

        return students.filter(pk=profile.pk)

    raise PermissionDenied


def _reportcard_academic_context(student):
    classroom = student.classroom

    if classroom is None or classroom.school_id is None:
        raise PermissionDenied(
            "Student classroom or school is not configured."
        )

    school = classroom.school

    setting = AcademicSetting.objects.filter(
        is_current=True,
        academic_year__school_id=school.id,
    ).select_related(
        "academic_year"
    ).order_by("-id").first()

    academic_year = setting.academic_year if setting else None

    return school, setting, academic_year


# REPORT CARD VIEW
# ==========================
@login_required
def reportcard_view(request, student_id):

    student = get_object_or_404(
        _reportcard_students_for_user(request),
        id=student_id,
    )

    school, setting, academic_year = _reportcard_academic_context(student)
    classroom = student.classroom

    if academic_year:
        results = StudentResult.objects.filter(
            student=student,
            academic_year=academic_year,
            subject__school_id=school.id,
        ).select_related(
            "subject",
            "academic_year",
        ).order_by("subject__name", "semester")
    else:
        results = StudentResult.objects.none()

    data = get_student_annual_report(student, academic_year)

    annual_roster = None
    if academic_year:
        annual_roster = Roster.objects.filter(
            student=student,
            classroom=classroom,
            academic_year=academic_year,
            semester="I",
            subject__isnull=True,
        ).select_related(
            "classroom__grade",
            "classroom__homeroom_teacher",
            "academic_year",
        ).first()

    status = annual_roster.status if annual_roster else "Incomplete"

    context = {
        "student": student,
        "school": school,
        "results": results,
        "data": data,
        "classroom": classroom,
        "academic_year": academic_year,
        "setting": setting,
        "age": calculate_age(student.date_of_birth),
        "recommendation_sem1": get_recommendation(data["sem1_average"]),
        "recommendation_sem2": get_recommendation(data["sem2_average"]),
        "promotion_text": get_promotion_text(student, status),
        "annual_roster": annual_roster,
        "rank_sem1": annual_roster.rank_sem1 if annual_roster else 0,
        "rank_sem2": annual_roster.rank_sem2 if annual_roster else 0,
        "rank_annual": annual_roster.rank_annual if annual_roster else 0,
        "status": status,
        "homeroom_teacher": (
            classroom.homeroom_teacher
            if classroom and classroom.homeroom_teacher_id
            else None
        ),
    }

    return render(request, "results/reportcard.html", context)


@login_required
def reportcard_pdf(request, student_id):

    student = get_object_or_404(
        _reportcard_students_for_user(request),
        id=student_id,
    )

    school, setting, academic_year = _reportcard_academic_context(student)
    classroom = student.classroom

    data = get_student_annual_report(student, academic_year)

    annual_roster = None
    if academic_year:
        annual_roster = Roster.objects.filter(
            student=student,
            classroom=classroom,
            academic_year=academic_year,
            semester="I",
            subject__isnull=True,
        ).select_related(
            "classroom__grade",
            "classroom__homeroom_teacher",
            "academic_year",
        ).first()

    status = annual_roster.status if annual_roster else "Incomplete"

    context = {
        "student": student,
        "school": school,
        "director_name": school.principal or "",
        "age": calculate_age(student.date_of_birth),
        "data": data,
        "results": data["results"],
        "sem1_total": data["sem1_total"],
        "sem2_total": data["sem2_total"],
        "sem1_average": data["sem1_average"],
        "sem2_average": data["sem2_average"],
        "average": data["average"],
        "status": status,
        "promotion_text": get_promotion_text(student, status),
        "annual_roster": annual_roster,
        "rank_sem1": annual_roster.rank_sem1 if annual_roster else 0,
        "rank_sem2": annual_roster.rank_sem2 if annual_roster else 0,
        "rank_annual": annual_roster.rank_annual if annual_roster else 0,
        "classroom": classroom,
        "academic_year": academic_year,
        "homeroom_teacher": (
            classroom.homeroom_teacher
            if classroom and classroom.homeroom_teacher_id
            else None
        ),
        "recommendation_sem1": get_recommendation(data["sem1_average"]),
        "recommendation_sem2": get_recommendation(data["sem2_average"]),
    }

    html_string = render_to_string(
        "results/reportcard.html",
        context,
        request=request,
    )

    pdf = HTML(
        string=html_string,
        base_url=request.build_absolute_uri("/"),
    ).write_pdf()

    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = (
        f'attachment; filename="{student.student_id}_reportcard.pdf"'
    )
    return response


# STUDENT OWN RESULT
# ==========================

@login_required
@user_passes_test(is_student)
def my_result(request):

    student = request.user.student_profile


    results = StudentResult.objects.filter(
        student=student
    ).select_related(
        "subject"
    )


    return render(
        request,
        "results/my_result.html",
        {
            "student": student,
            "results": results,
        }
    )
@login_required
@user_passes_test(is_student)
def my_report(request):

    student = request.user.student_profile

    return redirect(
        "reportcard",
        student_id=student.id
    )

# ==========================
# STUDENT DASHBOARD
# ==========================

@login_required
@user_passes_test(is_student)
def student_dashboard(request):

    student = request.user.student_profile

    return render(
        request,
        "results/student_dashboard.html",
        {
            "student": student
        }
    )


# ==========================
# TEACHER DASHBOARD
# ==========================

@login_required
@user_passes_test(is_teacher_or_admin)
def teacher_dashboard(request):
    return render(
        request,
        "dashboard/teacher_dashboard.html"
    )
@login_required
def open_reportcard(request):

    if request.method == "POST":
        student_id = request.POST.get("student_id")

        student = get_object_or_404(
            _reportcard_students_for_user(request),
            id=student_id,
        )

        return redirect("reportcard", student_id=student.id)

    return redirect("result_selection")


@login_required
def reportcard_list(request):

    students = _reportcard_students_for_user(request).order_by(
        "classroom__name",
        "user__first_name",
        "user__last_name",
    )

    return render(
        request,
        "results/reportcard_list.html",
        {"students": students},
    )


def get_roster_status(avg_av, missing_subject):

    formula = ResultFormula.objects.filter(
        is_active=True
    ).first()

    if formula is None:
        return "N/A"

    if missing_subject > 0:
        return "Incomplete"

    if avg_av >= formula.pass_mark:
        return "Promoted"

    return "Detained"

@login_required
@user_passes_test(can_manage_marklist)
def marklist_selection(request):
    user = request.user
    role = getattr(user, "role", None)
    teacher = None

    if role == "ADMIN" and user.is_superuser:
        schools = School.objects.filter(
            approval_status="APPROVED"
        ).order_by("school_name")

    elif role == "SCHOOL_ADMIN":
        schools = School.objects.filter(
            pk=user.school_id,
            approval_status="APPROVED",
        )

    elif role == "TEACHER":
        teacher = getattr(user, "teacher_profile", None)
        if not teacher or not teacher.is_active or not teacher.school_id:
            raise PermissionDenied

        schools = School.objects.filter(
            pk=teacher.school_id,
            approval_status="APPROVED",
        )

    else:
        raise PermissionDenied

    if not schools.exists():
        raise PermissionDenied

    if role == "TEACHER":
        school_ids = [teacher.school_id]
    elif role == "SCHOOL_ADMIN":
        school_ids = [user.school_id]
    else:
        school_ids = list(schools.values_list("id", flat=True))

    if request.method == "POST":
        school_id = request.POST.get("school")

        if role == "SCHOOL_ADMIN":
            school_id = user.school_id
        elif role == "TEACHER":
            school_id = teacher.school_id

        school = get_object_or_404(schools, pk=school_id)

        grade = get_object_or_404(
            Grade.objects.filter(school=school),
            pk=request.POST.get("grade"),
        )

        classroom = get_object_or_404(
            ClassRoom.objects.filter(
                school=school,
                grade=grade,
            ),
            pk=request.POST.get("classroom"),
        )

        academic_year = get_object_or_404(
            AcademicYear.objects.filter(school=school),
            pk=request.POST.get("academic_year"),
        )

        subject = get_object_or_404(
            Subject.objects.filter(school=school),
            pk=request.POST.get("subject"),
        )

        semester = request.POST.get("semester")
        if semester not in ("I", "II"):
            raise PermissionDenied

        valid_assignments = TeacherAssignment.objects.filter(
            classroom=classroom,
            subject=subject,
            teacher__school=school,
            is_active=True,
        )

        if teacher:
            valid_assignments = valid_assignments.filter(teacher=teacher)

        assignment = get_object_or_404(
            valid_assignments,
            pk=request.POST.get("assignment"),
        )

        request.session["school"] = school.pk
        request.session["grade"] = grade.pk
        request.session["academic_year"] = academic_year.pk
        request.session["semester"] = semester
        request.session["classroom"] = classroom.pk
        request.session["subject"] = subject.pk
        request.session["assignment"] = assignment.pk
        request.session.modified = True

        return redirect("marklist")

    academic_years = AcademicYear.objects.filter(
        school_id__in=school_ids
    ).order_by("-id")

    grades = Grade.objects.filter(
        school_id__in=school_ids
    ).order_by("name")

    classrooms = ClassRoom.objects.filter(
        school_id__in=school_ids,
        grade__school_id__in=school_ids,
    ).select_related(
        "grade", "school"
    ).order_by("grade", "name")

    subjects = Subject.objects.filter(
        school_id__in=school_ids
    ).order_by("name")

    assignments = TeacherAssignment.objects.filter(
        is_active=True,
        classroom__school_id__in=school_ids,
        subject__school_id__in=school_ids,
        teacher__school_id__in=school_ids,
    ).select_related(
        "teacher__user",
        "classroom__grade",
        "classroom",
        "subject",
    )

    if teacher:
        assignments = assignments.filter(teacher=teacher)
        classrooms = classrooms.filter(
            id__in=assignments.values_list("classroom_id", flat=True)
        )
        subjects = subjects.filter(
            id__in=assignments.values_list("subject_id", flat=True)
        )
        grades = grades.filter(
            id__in=classrooms.values_list("grade_id", flat=True)
        )

    context = {
        "academic_years": academic_years,
        "semesters": [{"name": "I"}, {"name": "II"}],
        "grades": grades.distinct(),
        "classrooms": classrooms.distinct(),
        "subjects": subjects.distinct(),
        "assignments": assignments,
        "departments": Department.objects.filter(
            school_id__in=school_ids
        ),
        "schools": schools,
    }

    return render(
        request,
        "results/marklist_selection.html",
        context,
    )




def _roster_selection_scope(user):
    """Limit roster selection to the user's authorized school."""

    if not user.is_active:
        raise PermissionDenied

    role = getattr(user, "role", None)
    teacher = None

    if role == "ADMIN" and user.is_superuser:
        schools = School.objects.filter(
            approval_status="APPROVED"
        )

    elif role == "SCHOOL_ADMIN" and not user.is_superuser:
        schools = School.objects.filter(
            pk=user.school_id,
            approval_status="APPROVED",
        )

    elif role == "TEACHER" and not user.is_superuser:
        teacher = getattr(user, "teacher_profile", None)

        if not teacher or not teacher.is_active or not teacher.school_id:
            raise PermissionDenied

        schools = School.objects.filter(
            pk=teacher.school_id,
            approval_status="APPROVED",
        )

    else:
        raise PermissionDenied

    if not schools.exists():
        raise PermissionDenied

    school_ids = list(
        schools.values_list("id", flat=True)
    )

    grades = Grade.objects.filter(
        school_id__in=school_ids
    )

    sections = ClassRoom.objects.filter(
        school_id__in=school_ids,
        grade__school_id__in=school_ids,
    ).select_related(
        "school", "grade"
    )

    academic_years = AcademicYear.objects.filter(
        school_id__in=school_ids
    )

    if teacher is not None:
        assignments = TeacherAssignment.objects.filter(
            teacher=teacher,
            is_active=True,
            classroom__school_id__in=school_ids,
            subject__school_id__in=school_ids,
        )

        classroom_ids = assignments.values_list(
            "classroom_id", flat=True
        )

        sections = sections.filter(
            id__in=classroom_ids
        )

        grades = grades.filter(
            id__in=sections.values_list("grade_id", flat=True)
        )

    return schools, grades, sections, academic_years, teacher


# =========================================================
# 10. SEMESTER ROSTER SELECTION
# =========================================================

@login_required
@user_passes_test(is_teacher_or_admin)
def roster_selection(request):

    schools, grades, sections, academic_years, teacher = (
        _roster_selection_scope(request.user)
    )

    semesters = [
        ("I", "Semester I"),
        ("II", "Semester II"),
    ]

    if request.method == "POST":

        school = get_object_or_404(
            schools,
            pk=request.POST.get("school"),
        )

        grade = get_object_or_404(
            grades.filter(school=school),
            pk=request.POST.get("grade"),
        )

        classroom = get_object_or_404(
            sections.filter(
                school=school,
                grade=grade,
            ),
            pk=request.POST.get("classroom"),
        )

        academic_year = get_object_or_404(
            academic_years.filter(school=school),
            pk=request.POST.get("academic_year"),
        )

        semester = request.POST.get("semester")

        if semester not in ("I", "II"):
            raise PermissionDenied

        if teacher is not None:

            allowed = TeacherAssignment.objects.filter(
                teacher=teacher,
                classroom=classroom,
                is_active=True,
                classroom__school=school,
            ).exists()

            if not allowed:
                raise PermissionDenied

        request.session["school"] = school.pk
        request.session["grade"] = grade.pk
        request.session["classroom"] = classroom.pk
        request.session["academic_year"] = academic_year.pk
        request.session["semester"] = semester

        request.session.modified = True

        return redirect("roster")

    return render(
        request,
        "results/roster_selection.html",
        {
            "schools": schools,
            "grades": grades,
            "sections": sections,
            "academic_years": academic_years,
            "semesters": semesters,
        },
    )


# =========================================================
# 11. ANNUAL ROSTER SELECTION
# =========================================================

@login_required
@user_passes_test(is_teacher_or_admin)
def roster_annual_selection(request):

    schools, grades, sections, academic_years, teacher = (
        _roster_selection_scope(request.user)
    )

    school_id = request.GET.get("school")
    grade_id = request.GET.get("grade")
    classroom_id = request.GET.get("classroom")
    academic_year_id = request.GET.get("academic_year")

    if all((
        school_id,
        grade_id,
        classroom_id,
        academic_year_id,
    )):

        school = get_object_or_404(
            schools,
            pk=school_id,
        )

        grade = get_object_or_404(
            grades.filter(school=school),
            pk=grade_id,
        )

        classroom = get_object_or_404(
            sections.filter(
                school=school,
                grade=grade,
            ),
            pk=classroom_id,
        )

        academic_year = get_object_or_404(
            academic_years.filter(school=school),
            pk=academic_year_id,
        )

        if teacher is not None:

            allowed = TeacherAssignment.objects.filter(
                teacher=teacher,
                classroom=classroom,
                is_active=True,
                classroom__school=school,
            ).exists()

            if not allowed:
                raise PermissionDenied

        request.session["annual_school"] = school.pk
        request.session["annual_grade"] = grade.pk
        request.session["annual_classroom"] = classroom.pk
        request.session["annual_academic_year"] = academic_year.pk

        request.session.modified = True

        return redirect(
            f"/official-marklist/roster_annual/"
            f"?school={school.pk}"
            f"&grade={grade.pk}"
            f"&classroom={classroom.pk}"
            f"&academic_year={academic_year.pk}"
        )

    return render(
        request,
        "results/roster_annual_selection.html",
        {
            "schools": schools,
            "grades": grades,
            "sections": sections,
            "academic_years": academic_years,
        },
    )

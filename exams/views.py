import os
from django.core.exceptions import PermissionDenied
from django.shortcuts import (
    render,
    get_object_or_404,
    redirect,
)

from django.utils import timezone

from django.http import JsonResponse

from rest_framework import status

from rest_framework.permissions import IsAuthenticated
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.authentication import JWTAuthentication

from rest_framework.response import Response

from rest_framework.views import APIView

from django.contrib.auth.decorators import login_required


from accounts.permissions import (
    IsStudent,
    IsTeacher
)


from students.models import StudentProfile
from teachers.models import TeacherAssignment
from .models import AssessmentType
from school.models import AcademicYear
from results.models import (
    StudentResult,
    MarkList
)


from .models import (
    Exam,
    Question,
    ExamAttempt,
    StudentAnswer,
    ExamResult
)


from .serializers import (
    ExamSerializer,
    ExamAttemptSerializer,
    ExamResultSerializer
)

from django.http import HttpResponse
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from docx import Document
from django.contrib import messages

# =========================
# TEACHER EXAM VIEW
# =========================

class TeacherExamView(APIView):

    permission_classes = [
        IsTeacher
    ]

    def get(self, request):

        teacher = request.user.teacher_profile

        exams = Exam.objects.filter(
            assignment__teacher=teacher
        ).select_related(
            "assignment__teacher__user",
            "assignment__subject",
            "assignment__classroom__grade",
            "assignment__classroom__school",
            "subject",
            "classroom__grade",
            "academic_year",
        ).prefetch_related(
            "questions"
        ).order_by(
            "-created_at"
        )

        serializer = ExamSerializer(
            exams,
            many=True,
            context={
                "request": request
            }
        )

        return Response(
            serializer.data
        )

    def post(self, request):

        teacher = request.user.teacher_profile

        assignment_id = request.data.get(
            "assignment"
        )

        if not assignment_id:
            return Response(
                {
                    "assignment": (
                        "Teacher assignment is required."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ---------------------------------
        # TEACHER'S ACTIVE ASSIGNMENT ONLY
        # ---------------------------------

        assignment = get_object_or_404(
            TeacherAssignment,
            id=assignment_id,
            teacher=teacher,
            is_active=True
        )

        serializer = ExamSerializer(
            data=request.data,
            context={
                "request": request
            }
        )

        if serializer.is_valid():

            exam = serializer.save(
                assignment=assignment,
                teacher=teacher.user,
                subject=assignment.subject,
                classroom=assignment.classroom,
            )

            return Response(
                ExamSerializer(
                    exam,
                    context={
                        "request": request
                    }
                ).data,
                status=status.HTTP_201_CREATED
            )

        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST
        )



# =========================
# STUDENT AVAILABLE EXAM
# =========================

class StudentExamView(APIView):

    permission_classes = [
        IsStudent
    ]


    def get(self, request):

        try:
            student = StudentProfile.objects.get(user=request.user)
        except StudentProfile.DoesNotExist:
            return Response({"detail": "Student profile not found."}, status=status.HTTP_403_FORBIDDEN)

        exams = Exam.objects.filter(
            is_published=True,
            classroom_id=student.classroom_id,
        ).select_related("subject", "classroom")


        serializer = ExamSerializer(
            exams,
            many=True
        )


        return Response(
            serializer.data
        )




# ==========================================================
# START EXAM API
# ==========================================================

class StartExamView(APIView):
    authentication_classes = [SessionAuthentication, JWTAuthentication]
    permission_classes = [IsStudent]

    def post(self, request):
        exam_id = request.data.get("exam_id")
        if not exam_id:
            return Response({"error": "exam_id hin ergamne."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            student = StudentProfile.objects.get(user=request.user)
        except StudentProfile.DoesNotExist:
            return Response({"error": "Student Profile hin argamne."}, status=status.HTTP_403_FORBIDDEN)
        exam = get_object_or_404(Exam, id=exam_id, is_published=True)
        if exam.classroom_id != student.classroom_id:
            return Response({"error": "Qormaanni kun classroom keessaniif hin qophoofne."}, status=status.HTTP_403_FORBIDDEN)
        attempt, created = ExamAttempt.objects.get_or_create(
            student=request.user, exam=exam, defaults={"submitted": False}
        )
        if attempt.submitted:
            return Response({"error": "Qormaanni kun duraan submit godhameera.", "attempt_id": attempt.id}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"success": True, "exam_id": exam.id, "attempt_id": attempt.id, "created": created})


# ==========================================================
# SAVE ANSWER API
# ==========================================================

class SaveAnswerView(APIView):
    authentication_classes = [SessionAuthentication, JWTAuthentication]
    permission_classes = [IsStudent]

    def post(self, request):
        exam_id = request.data.get("exam_id")
        attempt_id = request.data.get("attempt_id")
        question_id = request.data.get("question_id")
        answer = str(request.data.get("answer") or "").strip()
        if not exam_id or not question_id:
            return Response({"error": "exam_id fi question_id dirqama."}, status=status.HTTP_400_BAD_REQUEST)
        exam = get_object_or_404(Exam, id=exam_id)
        attempt_filters = {"student": request.user, "exam": exam, "submitted": False}
        if attempt_id:
            attempt_filters["id"] = attempt_id
        attempt = get_object_or_404(ExamAttempt, **attempt_filters)
        question = get_object_or_404(Question, id=question_id, exam=exam)
        answer_obj, _ = StudentAnswer.objects.update_or_create(
            attempt=attempt, question=question, defaults={"answer": answer}
        )
        return Response({"success": True, "answer_id": answer_obj.id, "message": "Answer saved."})


# ==========================================================
# SUBMIT EXAM + AUTO MARK
# ==========================================================

class SubmitExamView(APIView):
    authentication_classes = [SessionAuthentication, JWTAuthentication]
    permission_classes = [IsStudent]

    def post(self, request):
        exam_id = request.data.get("exam_id")
        attempt_id = request.data.get("attempt_id")
        if not exam_id:
            return Response({"success": False, "error": "exam_id hin ergamne."}, status=status.HTTP_400_BAD_REQUEST)

        exam = get_object_or_404(Exam, id=exam_id)
        if attempt_id:
            attempt = get_object_or_404(ExamAttempt, id=attempt_id, exam=exam, student=request.user)
        else:
            attempt = (ExamAttempt.objects.filter(student=request.user, exam=exam).order_by("-id").first())
            if attempt is None:
                return Response({"success": False, "error": "ExamAttempt hin argamne."}, status=status.HTTP_404_NOT_FOUND)

        if attempt.submitted:
            return Response({
                "success": False,
                "error": "Qormaanni kun duraan submit godhameera.",
                "exam_id": exam.id,
                "attempt_id": attempt.id,
            }, status=status.HTTP_400_BAD_REQUEST)

        # Correct answer only receives the question mark. Wrong/blank = 0.
        total = 0
        questions = exam.questions.all().order_by("order", "id")
        for question in questions:
            answer = str(request.data.get(f"question_{question.id}") or "").strip()
            correct_answer = str(question.correct_answer or "").strip()
            answer_obj, _ = StudentAnswer.objects.update_or_create(
                attempt=attempt, question=question, defaults={"answer": answer}
            )
            is_correct = bool(answer and correct_answer and answer.casefold() == correct_answer.casefold())
            answer_obj.is_correct = is_correct
            answer_obj.mark_obtained = question.mark if is_correct else 0
            answer_obj.save(update_fields=["answer", "is_correct", "mark_obtained"])
            if is_correct:
                total += question.mark or 0

        question_total = sum((q.mark or 0) for q in questions)
        denominator = question_total or exam.total_mark or 0
        percentage = round((total / denominator) * 100, 2) if denominator else 0

        # Submit creates a PENDING result only. It does NOT write StudentResult or MarkList.
        result, _ = ExamResult.objects.update_or_create(
            student=request.user, exam=exam,
            defaults={
                "total_mark": total,
                "percentage": percentage,
                "result_status": "PENDING",
                "add_to_marklist": False,
            },
        )
        attempt.submitted = True
        attempt.submitted_at = timezone.now()
        attempt.save(update_fields=["submitted", "submitted_at"])

        if request.accepted_renderer and request.accepted_renderer.format == "html":
            return render(request, "exams/submission_success.html", {"exam": exam, "attempt": attempt})
        return Response({
            "success": True,
            "message": "Exam submitted successfully. Result will be available after teacher approval.",
            "exam_id": exam.id, "attempt_id": attempt.id, "result_id": result.id, "status": "PENDING",
        }, status=status.HTTP_200_OK)


# =========================
# STUDENT EXAM PAGE
# =========================

from django.shortcuts import render

@login_required
def available_exams(request):
    user = request.user

    if (
        not user.is_active
        or user.is_superuser
        or getattr(user, "role", None) != "STUDENT"
    ):
        raise PermissionDenied("Student qofaaf hayyamame.")

    try:
        student = StudentProfile.objects.select_related(
            "user", "classroom"
        ).get(user=user)
    except StudentProfile.DoesNotExist:
        return render(
            request,
            "exams/no_student_profile.html",
            {"message": "Student Profile not found."},
            status=403,
        )

    if (
        not user.school_id
        or not student.classroom_id
        or student.classroom.school_id != user.school_id
    ):
        raise PermissionDenied("School assignment sirrii miti.")

    exams = Exam.objects.filter(
        classroom=student.classroom,
        is_published=True,
        assignment__is_active=True,
        assignment__classroom__school_id=user.school_id,
        assignment__subject__school_id=user.school_id,
        assignment__teacher__school_id=user.school_id,
        assignment__teacher__user__school_id=user.school_id,
    ).select_related("subject", "classroom").order_by("-created_at")

    return render(
        request,
        "exams/student_exams.html",
        {"exams": exams, "student": student},
    )



@login_required
def exam_home(request):
    user = request.user
    role = getattr(user, "role", None)

    if not user.is_active or role == "SUPERADMIN":
        raise PermissionDenied("Exam page kanaaf hayyama hin qabdu.")

    if role == "STUDENT":
        return redirect("student-exams")

    base = Exam.objects.select_related(
        "subject", "classroom", "assignment",
        "assignment__teacher", "assignment__teacher__user",
        "assignment__subject", "assignment__classroom",
        "academic_year",
    ).prefetch_related("questions").order_by("-created_at")

    if role == "ADMIN":
        exams = base

    elif role == "SCHOOL_ADMIN":
        if not user.school_id:
            raise PermissionDenied("School hin ramadamne.")
        exams = base.filter(
            assignment__is_active=True,
            assignment__classroom__school_id=user.school_id,
            assignment__subject__school_id=user.school_id,
            assignment__teacher__school_id=user.school_id,
            assignment__teacher__user__school_id=user.school_id,
        )

    elif role == "TEACHER":
        teacher = getattr(user, "teacher_profile", None)
        if not teacher or not teacher.is_active:
            raise PermissionDenied("Teacher profile hin jiru.")
        exams = base.filter(
            assignment__teacher=teacher,
            assignment__is_active=True,
        )

    else:
        raise PermissionDenied("Role kanaaf hayyama hin qabdu.")

    return render(request, "exams/exam_home.html", {"exams": exams})


# =========================
# RESULT PERMISSIONS
# =========================

def _can_view_result(request, result):
    user = request.user
    role = getattr(user, "role", None)

    if not user.is_authenticated or not user.is_active:
        return False

    if role == "ADMIN" and not user.is_superuser:
        return True

    if role == "STUDENT" and not user.is_superuser:
        return (
            result.student_id == user.id
            and result.result_status == "APPROVED"
        )

    if role == "SCHOOL_ADMIN" and not user.is_superuser:
        assignment = result.exam.assignment
        return bool(
            user.school_id
            and assignment
            and assignment.classroom.school_id == user.school_id
            and assignment.subject.school_id == user.school_id
            and assignment.teacher.school_id == user.school_id
            and assignment.teacher.user.school_id == user.school_id
        )

    if role == "TEACHER" and not user.is_superuser:
        teacher = getattr(user, "teacher_profile", None)
        return bool(
            teacher
            and result.exam.assignment_id
            and result.exam.assignment.teacher_id == teacher.id
        )

    return False



def _can_manage_result(request, result):
    user = request.user

    # School Exam results are managed only by the relevant SCHOOL_ADMIN.
    if (
        not user.is_authenticated
        or not user.is_active
        or user.is_superuser
        or getattr(user, "role", None) != "SCHOOL_ADMIN"
        or not user.school_id
    ):
        return False

    assignment = result.exam.assignment
    if not assignment:
        return False

    return bool(
        assignment.is_active
        and assignment.classroom.school_id == user.school_id
        and assignment.subject.school_id == user.school_id
        and assignment.teacher.school_id == user.school_id
        and assignment.teacher.user.school_id == user.school_id
        and assignment.teacher.is_active
    )



@login_required
def student_result(request, result_id):
    result = get_object_or_404(
        ExamResult.objects.select_related("student", "exam", "exam__subject", "exam__classroom", "exam__assignment", "exam__assignment__teacher", "exam__assignment__teacher__user"),
        id=result_id,
    )
    if not _can_view_result(request, result):
        if getattr(request.user, "role", None) == "STUDENT" and result.student_id == request.user.id:
            return render(request, "exams/result_pending.html", {"result": result}, status=403)
        raise PermissionDenied("Ati result kana ilaalu hin dandeessu.")
    answers = StudentAnswer.objects.filter(attempt__student=result.student, attempt__exam=result.exam).select_related("question")
    correct_answers = answers.filter(is_correct=True).count()
    return render(request, "exams/student_result.html", {
        "result": result, "answers": answers, "total_questions": answers.count(),
        "correct_answers": correct_answers, "wrong_answers": answers.count() - correct_answers,
        "is_manager": _can_manage_result(request, result),
    })


@login_required
def download_result_pdf(request, result_id):
    result = get_object_or_404(ExamResult.objects.select_related("student", "exam", "exam__subject", "exam__classroom"), id=result_id)
    if not _can_view_result(request, result) and not _can_manage_result(request, result):
        raise PermissionDenied("Ati result kana download gochuu hin dandeessu.")
    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="Exam_Result_{result.id}.pdf"'
    pdf = canvas.Canvas(response, pagesize=A4)
    width, height = A4
    y = height - 60
    pdf.setFont("Helvetica-Bold", 18); pdf.drawCentredString(width/2, y, "EXAM RESULT")
    y -= 45; pdf.setFont("Helvetica", 11)
    for text in [
        f"Student: {result.student.get_full_name() or result.student.username}",
        f"Exam: {result.exam.title}", f"Subject: {result.exam.subject.name}", f"Class: {result.exam.classroom}",
        f"Total Mark: {result.total_mark}", f"Percentage: {result.percentage}%", f"Grade: {result.grade}",
        f"Status: {result.status}", f"Approval: {result.result_status}",
    ]:
        pdf.drawString(55, y, text); y -= 24
    pdf.showPage(); pdf.save(); return response


@login_required
def certificate_view(request, result_id):
    result = get_object_or_404(ExamResult.objects.select_related("student", "exam", "exam__subject", "exam__classroom"), id=result_id)
    if not _can_view_result(request, result) and not _can_manage_result(request, result):
        raise PermissionDenied("Certificate kana ilaalu hin dandeessu.")
    return render(request, "exams/certificate.html", {"result": result})


@login_required
def certificate_pdf(request, result_id):
    result = get_object_or_404(ExamResult.objects.select_related("student", "exam", "exam__subject", "exam__classroom"), id=result_id)
    if not _can_view_result(request, result) and not _can_manage_result(request, result):
        raise PermissionDenied("Certificate kana ilaalu/download gochuu hin dandeessu.")
    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="Certificate_{result.id}.pdf"'
    pdf = canvas.Canvas(response, pagesize=A4)
    width, height = A4
    pdf.setLineWidth(3); pdf.rect(35, 35, width-70, height-70)
    pdf.setFont("Helvetica-Bold", 24); pdf.drawCentredString(width/2, height-110, "CERTIFICATE OF ACHIEVEMENT")
    profile = getattr(result.student, "student_profile", None)
    if profile and profile.photo and os.path.exists(profile.photo.path):
        try:
            from reportlab.lib.utils import ImageReader
            img = ImageReader(profile.photo.path); pdf.drawImage(img, 55, height-255, width=110, height=135, preserveAspectRatio=True, anchor="c")
        except Exception:
            pass
    pdf.setFont("Helvetica", 14); pdf.drawCentredString(width/2, height-300, "This certificate is proudly presented to")
    pdf.setFont("Helvetica-Bold", 22); pdf.drawCentredString(width/2, height-340, result.student.get_full_name() or result.student.username)
    pdf.setFont("Helvetica", 13)
    pdf.drawCentredString(width/2, height-385, f"for successful completion of {result.exam.title}")
    pdf.drawCentredString(width/2, height-410, f"Subject: {result.exam.subject.name} | Class: {result.exam.classroom}")
    pdf.drawCentredString(width/2, height-445, f"Score: {result.total_mark} | {result.percentage}% | Grade {result.grade}")
    pdf.drawCentredString(width/2, height-480, f"Result approved: {result.submitted_at.strftime('%Y-%m-%d') if result.submitted_at else ''}")
    pdf.line(80, 110, 240, 110); pdf.line(width-240, 110, width-80, 110)
    pdf.setFont("Helvetica", 9); pdf.drawCentredString(160, 92, "Teacher / Authorized Signature"); pdf.drawCentredString(width-160, 92, "School / Administration")
    pdf.showPage(); pdf.save(); return response


@login_required
def result_management(request):
    user = request.user
    role = getattr(user, "role", None)

    if not user.is_active or user.is_superuser:
        raise PermissionDenied

    qs = ExamResult.objects.select_related(
        "student", "exam", "exam__subject",
        "exam__classroom", "exam__assignment",
        "exam__assignment__teacher",
    ).order_by("-submitted_at")

    if role == "ADMIN":
        pass

    elif role == "SCHOOL_ADMIN":
        if not user.school_id:
            raise PermissionDenied("School hin ramadamne.")
        qs = qs.filter(
            exam__assignment__is_active=True,
            exam__assignment__classroom__school_id=user.school_id,
            exam__assignment__subject__school_id=user.school_id,
            exam__assignment__teacher__school_id=user.school_id,
            exam__assignment__teacher__user__school_id=user.school_id,
        )

    elif role == "TEACHER":
        teacher = getattr(user, "teacher_profile", None)
        if not teacher:
            raise PermissionDenied
        qs = qs.filter(
            exam__assignment__teacher=teacher,
            exam__assignment__is_active=True,
        )

    else:
        raise PermissionDenied

    return render(request, "exams/result_management.html", {"results": qs})



@login_required
def approve_result(request, result_id):
    if request.method != "POST":
        raise PermissionDenied("POST qofa hayyamama.")

    result = get_object_or_404(ExamResult, id=result_id)

    if not _can_manage_result(request, result):
        raise PermissionDenied("SCHOOL_ADMIN mana barumsaa kana qofa.")

    result.result_status = "APPROVED"
    result.add_to_marklist = False
    result.save(update_fields=["result_status", "add_to_marklist"])
    messages.success(request, "Result approved. Student can now view it.")
    return redirect("result-management")



@login_required
def transfer_result_to_marklist(request, result_id):
    if request.method != "POST":
        raise PermissionDenied("POST qofa hayyamama.")

    result = get_object_or_404(
        ExamResult.objects.select_related(
            "student__student_profile",
            "exam__subject",
            "exam__classroom",
            "exam__academic_year",
            "exam__assignment__teacher",
        ),
        id=result_id,
    )

    if not _can_manage_result(request, result):
        raise PermissionDenied("SCHOOL_ADMIN mana barumsaa kana qofa.")

    if result.result_status != "APPROVED":
        messages.error(request, "Dura result approve godhi.")
        return redirect("result-management")

    if not result.exam.academic_year_id:
        messages.error(request, "Academic Year hin jiru.")
        return redirect("result-management")

    student = result.student.student_profile
    classroom = student.classroom or result.exam.classroom

    if (
        classroom is None
        or classroom.school_id != request.user.school_id
        or result.exam.subject.school_id != request.user.school_id
    ):
        raise PermissionDenied("School data wal hin simu.")

    MarkList.objects.update_or_create(
        student=student,
        classroom=classroom,
        subject=result.exam.subject,
        academic_year=result.exam.academic_year,
        semester=result.exam.semester,
        defaults={
            "student_name": student.full_name,
            "sex": student.gender or "",
            "age": student.age if student.date_of_birth else None,
            "final": result.total_mark,
            "submitted": True,
            "transferred": True,
        },
    )

    StudentResult.objects.update_or_create(
        student=student,
        subject=result.exam.subject,
        semester=result.exam.semester,
        defaults={"final": result.total_mark},
    )

    result.add_to_marklist = True
    result.save(update_fields=["add_to_marklist"])
    messages.success(request, "Result gara MarkListitti dabame.")
    return redirect("result-management")



@login_required
def reject_result(request, result_id):
    if request.method != "POST":
        raise PermissionDenied("POST qofa hayyamama.")

    result = get_object_or_404(ExamResult, id=result_id)

    if not _can_manage_result(request, result):
        raise PermissionDenied("SCHOOL_ADMIN mana barumsaa kana qofa.")

    result.result_status = "REJECTED"
    result.add_to_marklist = False
    result.save(update_fields=["result_status", "add_to_marklist"])
    messages.success(request, "Result rejected.")
    return redirect("result-management")



@login_required
def leaderboard(request, exam_id):
    exam = _get_viewable_exam(request, exam_id)

    results = list(
        ExamResult.objects.filter(
            exam=exam,
            result_status="APPROVED",
        ).select_related("student").order_by(
            "-percentage", "submitted_at"
        )
    )

    for idx, item in enumerate(results, 1):
        item.live_rank = idx

    return render(
        request,
        "exams/leaderboard.html",
        {"exam": exam, "results": results},
    )



# =========================
# DELETE EXAM RESULT

# =========================

@login_required
def delete_result(request, result_id):
    result = get_object_or_404(
        ExamResult.objects.select_related(
            "exam__assignment__teacher",
            "exam__assignment__teacher__user",
            "exam__assignment__classroom",
            "exam__assignment__subject",
        ),
        id=result_id,
    )

    if not _can_manage_result(request, result):
        raise PermissionDenied(
            "Result kana haquu kan danda'u SCHOOL_ADMIN qofa."
        )

    if request.method == "POST":
        result.delete()
        messages.success(request, "Result deleted.")
        return redirect("result-management")

    return render(
        request,
        "exams/delete_result_confirm.html",
        {"result": result},
    )


# =========================
# TAKE EXAM PAGE

# =========================

@login_required
def take_exam(request, exam_id):
    user = request.user

    if (
        not user.is_active
        or user.is_superuser
        or getattr(user, "role", None) != "STUDENT"
    ):
        raise PermissionDenied("Student qofa exam fudhachuu danda'a.")

    try:
        student = StudentProfile.objects.select_related(
            "user", "classroom"
        ).get(user=user)
    except StudentProfile.DoesNotExist:
        return render(
            request,
            "exams/no_student_profile.html",
            {"message": "Student Profile hin argamne."},
            status=403,
        )

    exam = get_object_or_404(
        Exam.objects.select_related(
            "subject", "classroom", "assignment",
            "assignment__teacher", "assignment__teacher__user",
            "assignment__subject", "assignment__classroom",
        ),
        id=exam_id,
        is_published=True,
        assignment__is_active=True,
    )

    if (
        not user.school_id
        or not student.classroom_id
        or student.classroom_id != exam.classroom_id
        or student.classroom.school_id != user.school_id
        or exam.classroom.school_id != user.school_id
        or exam.assignment.classroom.school_id != user.school_id
        or exam.assignment.subject.school_id != user.school_id
        or exam.assignment.teacher.school_id != user.school_id
        or exam.assignment.teacher.user.school_id != user.school_id
    ):
        return render(
            request,
            "exams/exam_not_allowed.html",
            {"exam": exam, "message": "Exam kanaaf hayyama hin qabdu."},
            status=403,
        )

    attempt, created = ExamAttempt.objects.get_or_create(
        student=user,
        exam=exam,
        defaults={"submitted": False},
    )

    if attempt.submitted:
        return render(
            request,
            "exams/already_submitted.html",
            {"exam": exam, "attempt": attempt},
        )

    questions = Question.objects.filter(exam=exam).order_by("id")

    return render(
        request,
        "exams/take_exam.html",
        {
            "exam": exam,
            "questions": questions,
            "attempt": attempt,
            "student": student,
        },
    )


# =========================
# IMPORT EXAM FROM WORD
# =========================

@login_required
def import_exam_word(request):

    # ---------------------------------
    # TEACHER / ADMIN ASSIGNMENTS
    # ---------------------------------

    if hasattr(request.user, "teacher_profile"):

        teacher = request.user.teacher_profile

        assignments = (
            TeacherAssignment.objects
            .filter(
                teacher=teacher,
                is_active=True,
            )
            .select_related(
                "teacher__user",
                "subject",
                "classroom",
            )
            .order_by(
                "subject__name",
                "classroom__name",
            )
        )

    else:

        assignments = (
            TeacherAssignment.objects
            .filter(
                is_active=True,
            )
            .select_related(
                "teacher__user",
                "subject",
                "classroom",
            )
            .order_by(
                "teacher__user__first_name",
                "subject__name",
                "classroom__name",
            )
        )

    # ---------------------------------
    # ACADEMIC YEARS
    # ---------------------------------

    academic_years = (
        AcademicYear.objects
        .all()
        .order_by("-start_date")
    )

    # ---------------------------------
    # POST
    # ---------------------------------

    if request.method == "POST":

        file = request.FILES.get("file")

        assignment_id = request.POST.get(
            "assignment"
        )

        title = request.POST.get(
            "title"
        )

        academic_year_id = request.POST.get(
            "academic_year"
        )

        semester = request.POST.get(
            "semester"
        )

        # ---------------------------------
        # VALIDATE FILE
        # ---------------------------------

        if not file:

            return JsonResponse(
                {
                    "error":
                    "Word file hin filatamne."
                },
                status=400,
            )

        # ---------------------------------
        # VALIDATE TITLE
        # ---------------------------------

        if not title:

            return JsonResponse(
                {
                    "error":
                    "Exam title galchi."
                },
                status=400,
            )

        # ---------------------------------
        # VALIDATE ASSIGNMENT
        # ---------------------------------

        if not assignment_id:

            return JsonResponse(
                {
                    "error":
                    "Teacher Assignment filadhu."
                },
                status=400,
            )

        # ---------------------------------
        # GET ASSIGNMENT
        # ---------------------------------

        if hasattr(
            request.user,
            "teacher_profile",
        ):

            assignment = get_object_or_404(
                TeacherAssignment,
                id=assignment_id,
                teacher=request.user.teacher_profile,
                is_active=True,
            )

        else:

            assignment = get_object_or_404(
                TeacherAssignment,
                id=assignment_id,
                is_active=True,
            )

        # ---------------------------------
        # READ WORD DOCUMENT
        # ---------------------------------

        try:

            document = Document(file)

        except Exception as e:

            return JsonResponse(
                {
                    "error":
                    (
                        "Word file dubbisuun "
                        f"hin danda'amne: {e}"
                    )
                },
                status=400,
            )

        # ---------------------------------
        # CREATE EXAM
        # ---------------------------------

        exam = Exam.objects.create(
            title=title,
            assignment=assignment,
            subject=assignment.subject,
            classroom=assignment.classroom,
            academic_year_id=(
                academic_year_id
                if academic_year_id
                else None
            ),
            semester=semester or "I",
            exam_type="PAPER",
            status="DRAFT",
            is_published=False,
            )
        # ---------------------------------
        # IMPORT QUESTIONS
        # ---------------------------------

        question_count = 0

        for paragraph in document.paragraphs:

            text = paragraph.text.strip()

            if not text:
                continue

            Question.objects.create(
                exam=exam,
                order=question_count + 1,
                question_text=text,
                question_type="TEXT",
                mark=1,
            )

            question_count += 1

        # ---------------------------------
        # IF NO QUESTIONS
        # ---------------------------------

        if question_count == 0:

            exam.delete()

            return JsonResponse(
                {
                    "error":
                    (
                        "Word document keessatti "
                        "gaaffiin tokko illee hin argamne."
                    )
                },
                status=400,
            )

        # ---------------------------------
        # SUCCESS RESPONSE
        # ---------------------------------

        messages.success(
            request,
            f"Exam '{exam.title}' Word irraa milkaa'inaan galfame."
        )

        return redirect(
            "exam-detail",
            exam_id=exam.id
        )

    # ---------------------------------
    # GET PAGE
    # ---------------------------------

    return render(
        request,
        "exams/import_exam.html",
        {
            "assignments": assignments,
            "academic_years": academic_years,
        },
    )


# =========================
# CREATE EXAM
# =========================

@login_required
def create_exam(request):

    # ---------------------------------
    # TEACHER / ADMIN ASSIGNMENTS
    # ---------------------------------

    if hasattr(request.user, "teacher_profile"):

        teacher = request.user.teacher_profile

        assignments = (
            TeacherAssignment.objects
            .filter(
                teacher=teacher,
                is_active=True,
            )
            .select_related(
                "subject",
                "classroom",
                "teacher__user",
            )
        )

    else:

        assignments = (
            TeacherAssignment.objects
            .filter(
                is_active=True,
            )
            .select_related(
                "subject",
                "classroom",
                "teacher__user",
            )
        )

    # ---------------------------------
    # ACADEMIC YEARS
    # ---------------------------------

    academic_years = (
        AcademicYear.objects
        .all()
        .order_by("-start_date")
    )

    # ---------------------------------
    # ASSESSMENT TYPES
    # ---------------------------------

    assessment_types = (
        AssessmentType.objects
        .filter(is_active=True)
        .order_by("name")
    )

    # ---------------------------------
    # POST
    # ---------------------------------

    if request.method == "POST":

        title = request.POST.get(
            "title",
            ""
        ).strip()

        assignment_id = request.POST.get(
            "assignment"
        )

        academic_year_id = request.POST.get(
            "academic_year"
        )

        semester = request.POST.get(
            "semester"
        ) or "I"

        exam_type = request.POST.get(
            "exam_type"
        ) or "ONLINE"

        duration = request.POST.get(
            "duration_minutes"
        ) or 60

        total_mark = request.POST.get(
            "total_mark"
        ) or 100

        pass_mark = request.POST.get(
            "pass_mark"
        ) or 50

        assessment_type_id = request.POST.get(
            "assessment_type"
        )

        # ---------------------------------
        # VALIDATION
        # ---------------------------------

        if not title:

            messages.error(
                request,
                "Exam title galchi."
            )

            return redirect("create-exam")

        if not assignment_id:

            messages.error(
                request,
                "Teacher Assignment filadhu."
            )

            return redirect("create-exam")

        # ---------------------------------
        # GET ASSIGNMENT
        # ---------------------------------

        if hasattr(
            request.user,
            "teacher_profile"
        ):

            assignment = get_object_or_404(
                TeacherAssignment,
                id=assignment_id,
                teacher=request.user.teacher_profile,
                is_active=True,
            )

        else:

            assignment = get_object_or_404(
                TeacherAssignment,
                id=assignment_id,
                is_active=True,
            )

        # ---------------------------------
        # NUMBER VALIDATION
        # ---------------------------------

        try:

            duration = int(duration)
            total_mark = int(total_mark)
            pass_mark = int(pass_mark)

        except (
            ValueError,
            TypeError,
        ):

            messages.error(
                request,
                "Duration, Total Mark fi Pass Mark lakkoofsa sirrii ta'uu qabu."
            )

            return redirect("create-exam")

        if duration <= 0:

            messages.error(
                request,
                "Duration 0 caalaa ta'uu qaba."
            )

            return redirect("create-exam")

        if total_mark <= 0:

            messages.error(
                request,
                "Total Mark 0 caalaa ta'uu qaba."
            )

            return redirect("create-exam")

        if pass_mark < 0 or pass_mark > total_mark:

            messages.error(
                request,
                "Pass Mark Total Mark caaluu hin danda'u."
            )

            return redirect("create-exam")

        # ---------------------------------
        # CREATE EXAM
        # ---------------------------------

        exam = Exam.objects.create(

            title=title,

            assignment=assignment,

            subject=assignment.subject,

            classroom=assignment.classroom,

            academic_year_id=(
                academic_year_id
                if academic_year_id
                else None
            ),

            semester=semester,

            exam_type=exam_type,

            duration_minutes=duration,

            total_mark=total_mark,

            pass_mark=pass_mark,

            assessment_type_id=(
                assessment_type_id
                if assessment_type_id
                else None
            ),

            status="DRAFT",

            is_published=False,
        )

        # ---------------------------------
        # SUCCESS
        # ---------------------------------

        messages.success(
            request,
            f"Exam '{exam.title}' successfully created."
        )

        return redirect(
            "question-list",
            exam_id=exam.id
        )

    # ---------------------------------
    # GET
    # ---------------------------------

    return render(
        request,
        "exams/create_exam.html",
        {
            "assignments": assignments,
            "academic_years": academic_years,
            "assessment_types": assessment_types,
        },
    )

# =========================================================
# EXAM MANAGEMENT HELPERS
# =========================================================

def _can_manage_exam(request, exam):
    user = request.user
    role = getattr(user, "role", None)

    if (
        not user.is_authenticated
        or not user.is_active
        or user.is_superuser
        or role not in ("SCHOOL_ADMIN", "TEACHER")
    ):
        return False

    assignment = exam.assignment
    if not assignment or not assignment.is_active:
        return False

    teacher = assignment.teacher

    # Every school relationship must agree.
    school_ids = (
        teacher.school_id,
        teacher.user.school_id,
        assignment.classroom.school_id,
        assignment.subject.school_id,
    )

    if not all(school_ids) or len(set(school_ids)) != 1:
        return False

    if not teacher.is_active:
        return False

    if role == "SCHOOL_ADMIN":
        return bool(
            user.school_id
            and user.school_id == school_ids[0]
            and teacher.user.is_active
        )

    if role == "TEACHER":
        profile = getattr(user, "teacher_profile", None)
        return bool(
            profile
            and profile.id == teacher.id
            and teacher.user_id == user.id
        )

    return False



def _get_managed_exam(request, exam_id):
    exam = get_object_or_404(
        Exam.objects.select_related(
            "subject",
            "classroom",
            "classroom__school",
            "assignment",
            "assignment__teacher",
            "assignment__teacher__user",
            "assignment__classroom",
            "assignment__subject",
            "academic_year",
        ).prefetch_related("questions"),
        id=exam_id,
    )

    if not _can_manage_exam(request, exam):
        raise PermissionDenied(
            "Exam kana bulchuuf hayyama hin qabdu."
        )

    return exam



# =========================================================
# EXAM DETAIL
# =========================================================

@login_required
def exam_detail(request, exam_id):
    exam = _get_viewable_exam(request, exam_id)
    questions = exam.questions.all().order_by("order", "id")
    return render(
        request,
        "exams/exam_detail.html",
        {"exam": exam, "questions": questions},
    )



# =========================================================
# EDIT EXAM
# =========================================================

@login_required
def edit_exam(request, exam_id):

    exam = _get_managed_exam(
        request,
        exam_id
    )

    if request.method == "POST":

        title = request.POST.get(
            "title",
            exam.title
        ).strip()

        duration_raw = request.POST.get(
            "duration_minutes",
            exam.duration_minutes
        )

        total_mark_raw = request.POST.get(
            "total_mark",
            exam.total_mark
        )

        pass_mark_raw = request.POST.get(
            "pass_mark",
            exam.pass_mark
        )

        semester = request.POST.get(
            "semester",
            exam.semester
        )

        exam_type = request.POST.get(
            "exam_type",
            exam.exam_type
        )

        status_value = request.POST.get(
            "status",
            exam.status
        )

        # ---------------------------------------------
        # TITLE
        # ---------------------------------------------

        if not title:
            messages.error(
                request,
                "Exam title galchi."
            )

            return redirect(
                "edit-exam",
                exam_id=exam.id
            )

        # ---------------------------------------------
        # NUMBERS
        # ---------------------------------------------

        try:
            duration = int(duration_raw)
            total_mark = int(total_mark_raw)
            pass_mark = int(pass_mark_raw)

        except (
            ValueError,
            TypeError
        ):

            messages.error(
                request,
                "Duration, Total Mark fi Pass Mark lakkoofsa ta'uu qabu."
            )

            return redirect(
                "edit-exam",
                exam_id=exam.id
            )

        # ---------------------------------------------
        # VALIDATION
        # ---------------------------------------------

        if duration <= 0:

            messages.error(
                request,
                "Duration 0 caalaa ta'uu qaba."
            )

            return redirect(
                "edit-exam",
                exam_id=exam.id
            )

        if total_mark <= 0:

            messages.error(
                request,
                "Total Mark 0 caalaa ta'uu qaba."
            )

            return redirect(
                "edit-exam",
                exam_id=exam.id
            )

        if pass_mark < 0:

            messages.error(
                request,
                "Pass Mark negative ta'uu hin danda'u."
            )

            return redirect(
                "edit-exam",
                exam_id=exam.id
            )

        if pass_mark > total_mark:

            messages.error(
                request,
                "Pass Mark Total Mark caaluu hin danda'u."
            )

            return redirect(
                "edit-exam",
                exam_id=exam.id
            )

        # ---------------------------------------------
        # STATUS VALIDATION
        # ---------------------------------------------

        allowed_statuses = {
            "DRAFT",
            "PUBLISHED",
            "CLOSED",
        }

        if status_value not in allowed_statuses:

            status_value = exam.status

        # ---------------------------------------------
        # SAVE
        # ---------------------------------------------

        exam.title = title
        exam.duration_minutes = duration
        exam.total_mark = total_mark
        exam.pass_mark = pass_mark
        exam.semester = semester
        exam.exam_type = exam_type
        exam.status = status_value

        exam.is_published = (
            status_value == "PUBLISHED"
        )

        exam.save()

        messages.success(
            request,
            f"Exam '{exam.title}' successfully saved."
        )

        return redirect(
            "exam-detail",
            exam_id=exam.id
        )

    # ---------------------------------------------
    # GET
    # ---------------------------------------------

    return render(
        request,
        "exams/edit_exam.html",
        {
            "exam": exam,
        },
    )


# =========================================================
# DELETE EXAM
# =========================================================
@login_required
def delete_exam(request, exam_id):
    exam = _get_managed_exam(request, exam_id)

    if request.method != "POST":
        messages.error(
            request,
            "Exam haquuf DELETE button fayyadami."
        )
        return redirect("exam-home")

    title = exam.title
    exam.delete()

    messages.success(
        request,
        f"Exam '{title}' successfully deleted."
    )
    return redirect("exam-home")

# =========================================================
# QUESTION LIST
# =========================================================

@login_required
def question_list(request, exam_id):
    exam = _get_viewable_exam(request, exam_id)
    questions = exam.questions.all().order_by("order", "id")
    return render(
        request,
        "exams/question_list.html",
        {"exam": exam, "questions": questions},
    )



# =========================================================
# ADD QUESTION
# =========================================================

@login_required
def add_question(request, exam_id):

    exam = _get_managed_exam(
        request,
        exam_id
    )

    if request.method == "POST":

        question_text = request.POST.get(
            "question_text",
            ""
        ).strip()

        question_type = request.POST.get(
            "question_type",
            "MCQ"
        )

        mark_raw = request.POST.get(
            "mark",
            "1"
        )

        option_a = request.POST.get(
            "option_a",
            ""
        ).strip()

        option_b = request.POST.get(
            "option_b",
            ""
        ).strip()

        option_c = request.POST.get(
            "option_c",
            ""
        ).strip()

        option_d = request.POST.get(
            "option_d",
            ""
        ).strip()

        correct_answer = request.POST.get(
            "correct_answer",
            ""
        ).strip()

        # ---------------------------------------------
        # QUESTION TEXT
        # ---------------------------------------------

        if not question_text:

            messages.error(
                request,
                "Question galchi."
            )

            return redirect(
                "add-question",
                exam_id=exam.id
            )

        # ---------------------------------------------
        # MARK
        # ---------------------------------------------

        try:
            mark = int(mark_raw)

        except (
            ValueError,
            TypeError
        ):

            messages.error(
                request,
                "Mark lakkoofsa sirrii ta'uu qaba."
            )

            return redirect(
                "add-question",
                exam_id=exam.id
            )

        if mark <= 0:

            messages.error(
                request,
                "Mark 0 caalaa ta'uu qaba."
            )

            return redirect(
                "add-question",
                exam_id=exam.id
            )

        # ---------------------------------------------
        # CREATE QUESTION
        # ---------------------------------------------

        Question.objects.create(
            exam=exam,
            order=exam.questions.count() + 1,
            question_text=question_text,
            question_type=question_type,
            mark=mark,
            option_a=option_a,
            option_b=option_b,
            option_c=option_c,
            option_d=option_d,
            correct_answer=correct_answer,
        )

        messages.success(
            request,
            "Question successfully saved."
        )

        return redirect(
            "question-list",
            exam_id=exam.id
        )

    return render(
        request,
        "exams/add_question.html",
        {
            "exam": exam,
        },
    )


# =========================================================
# EDIT QUESTION
# =========================================================

@login_required
def edit_question(request, question_id):

    question = get_object_or_404(
        Question.objects.select_related(
            "exam",
            "exam__assignment",
            "exam__assignment__teacher",
        ),
        id=question_id,
    )

    exam = question.exam

    if not _can_manage_exam(
        request,
        exam
    ):

        from django.core.exceptions import PermissionDenied

        raise PermissionDenied(
            "Ati question kana edit gochuu hin dandeessu."
        )

    if request.method == "POST":

        question_text = request.POST.get(
            "question_text",
            ""
        ).strip()

        question_type = request.POST.get(
            "question_type",
            "MCQ"
        )

        mark_raw = request.POST.get(
            "mark",
            "1"
        )

        if not question_text:

            messages.error(
                request,
                "Question galchi."
            )

            return redirect(
                "edit-question",
                question_id=question.id
            )

        try:
            mark = int(mark_raw)

        except (
            ValueError,
            TypeError
        ):

            messages.error(
                request,
                "Mark sirrii galchi."
            )

            return redirect(
                "edit-question",
                question_id=question.id
            )

        if mark <= 0:

            messages.error(
                request,
                "Mark 0 caalaa ta'uu qaba."
            )

            return redirect(
                "edit-question",
                question_id=question.id
            )

        # ---------------------------------------------
        # UPDATE
        # ---------------------------------------------

        question.question_text = question_text
        question.question_type = question_type
        question.mark = mark

        question.option_a = request.POST.get(
            "option_a",
            ""
        ).strip()

        question.option_b = request.POST.get(
            "option_b",
            ""
        ).strip()

        question.option_c = request.POST.get(
            "option_c",
            ""
        ).strip()

        question.option_d = request.POST.get(
            "option_d",
            ""
        ).strip()

        question.correct_answer = request.POST.get(
            "correct_answer",
            ""
        ).strip()

        question.save()

        messages.success(
            request,
            "Question successfully updated."
        )

        return redirect(
            "question-list",
            exam_id=exam.id
        )

    return render(
        request,
        "exams/edit_question.html",
        {
            "question": question,
            "exam": exam,
        },
    )


# =========================================================
# DELETE QUESTION
# =========================================================

@login_required
def delete_question(request, question_id):

    question = get_object_or_404(
        Question.objects.select_related(
            "exam",
            "exam__assignment",
            "exam__assignment__teacher",
        ),
        id=question_id,
    )

    exam = question.exam

    if not _can_manage_exam(
        request,
        exam
    ):

        from django.core.exceptions import PermissionDenied

        raise PermissionDenied(
            "Ati question kana delete gochuu hin dandeessu."
        )

    if request.method == "POST":

        question.delete()

        messages.success(
            request,
            "Question successfully deleted."
        )

    return redirect(
        "question-list",
        exam_id=exam.id
    )


# =========================================================
# PUBLISH EXAM
# =========================================================

@login_required
def publish_exam(request, exam_id):

    exam = _get_managed_exam(
        request,
        exam_id
    )

    if request.method != "POST":

        return redirect(
            "exam-detail",
            exam_id=exam.id
        )

    # ---------------------------------------------
    # QUESTION CHECK
    # ---------------------------------------------

    if not exam.questions.exists():

        messages.error(
            request,
            "Exam kana publish gochuu hin dandeessu. "
            "Gaaffii tokko illee hin qabu."
        )

        return redirect(
            "exam-detail",
            exam_id=exam.id
        )

    # ---------------------------------------------
    # PUBLISH
    # ---------------------------------------------

    exam.status = "PUBLISHED"
    exam.is_published = True

    exam.save(
        update_fields=[
            "status",
            "is_published",
            "updated_at",
        ]
    )

    messages.success(
        request,
        f"Exam '{exam.title}' successfully published."
    )

    return redirect(
        "exam-detail",
        exam_id=exam.id
    )


# =========================================================
# CLOSE EXAM
# =========================================================

@login_required
def close_exam(request, exam_id):

    exam = _get_managed_exam(
        request,
        exam_id
    )

    if request.method != "POST":

        return redirect(
            "exam-detail",
            exam_id=exam.id
        )

    exam.status = "CLOSED"
    exam.is_published = False

    exam.save(
        update_fields=[
            "status",
            "is_published",
            "updated_at",
        ]
    )

    messages.success(
        request,
        f"Exam '{exam.title}' closed successfully."
    )

    return redirect(
        "exam-detail",
        exam_id=exam.id
    )


def _can_view_exam(request, exam):
    user = request.user
    role = getattr(user, "role", None)

    if not user.is_authenticated or not user.is_active:
        return False

    # ADMIN can read School Exams across schools, but cannot modify them.
    if role == "ADMIN" and not user.is_superuser:
        return True

    # SCHOOL_ADMIN and TEACHER can see only exams they are allowed to manage.
    return _can_manage_exam(request, exam)

def _get_viewable_exam(request, exam_id):
    exam = get_object_or_404(
        Exam.objects.select_related(
            "subject",
            "classroom",
            "classroom__school",
            "assignment",
            "assignment__teacher",
            "assignment__teacher__user",
            "assignment__classroom",
            "assignment__subject",
            "academic_year",
        ).prefetch_related("questions"),
        id=exam_id,
    )

    if not _can_view_exam(request, exam):
        raise PermissionDenied(
            "Exam kana ilaaluuf hayyama hin qabdu."
        )

    return exam

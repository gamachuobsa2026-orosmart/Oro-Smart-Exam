import json
from django.shortcuts import render
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.decorators import login_required, user_passes_test

from .models import MarkList, Roster
from students.models import StudentProfile
from school.models import ClassRoom, Subject, AcademicYear

from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.pagesizes import landscape, A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors


def is_teacher_or_admin(user):
    return user.is_authenticated and (
        getattr(user, "role", "") in ["ADMIN", "TEACHER"] or user.is_superuser
    )


def safe_float(value, default=0.0):
    """Qabxiiwwan fuula jalqabaa irraa dhufan (string/empty) gara float tti sirriitti jijjiiruuf."""
    try:
        if value is None or str(value).strip() == "":
            return default
        return float(value)
    except (ValueError, TypeError):
        return default


# =========================
# MARKLIST PAGE
# =========================

@login_required
@user_passes_test(is_teacher_or_admin)
def marklist_view(request):
    context = {
        "academic_years": AcademicYear.objects.all(),
        "classrooms": ClassRoom.objects.all(),
        "subjects": Subject.objects.filter(is_active=True) if hasattr(Subject, 'is_active') else Subject.objects.all(),
    }
    return render(request, "results/mark_list.html", context)


# =========================
# SAVE MARKLIST
# =========================

@csrf_exempt
@login_required
@user_passes_test(is_teacher_or_admin)
def save_marklist(request):
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "Mala POST qofa fayyadami"}, status=405)

    try:
        # Request body (JSON or FORM) safe parsing
        if request.content_type == "application/json" or request.body:
            try:
                data = json.loads(request.body.decode("utf-8"))
            except Exception:
                data = request.POST
        else:
            data = request.POST

        academic_year_id = data.get("academicYear") or data.get("academic_year")
        classroom_id = data.get("classroom") or data.get("classroom_id")
        subject_id = data.get("subject") or data.get("subject_id")
        semester = data.get("semester", "I")
        students = data.get("students", [])

        # Direct form-encoded data fallback (yoo JSON miti ta'e)
        if isinstance(students, str):
            try:
                students = json.loads(students)
            except Exception:
                students = []

        # Field validation
        if not academic_year_id:
            return JsonResponse({"status": "error", "message": "Academic Year hin filatamne!"}, status=400)
        if not classroom_id:
            return JsonResponse({"status": "error", "message": "Kutaana (Class) hin filatamne!"}, status=400)
        if not subject_id:
            return JsonResponse({"status": "error", "message": "Gosa Barnootaa (Subject) hin filatamne!"}, status=400)

        academic_year = AcademicYear.objects.get(pk=int(academic_year_id))
        classroom = ClassRoom.objects.get(pk=int(classroom_id))
        subject = Subject.objects.get(pk=int(subject_id))

        saved = 0

        for item in students:
            std_identifier = item.get("student_id") or item.get("student") or item.get("id")
            if not std_identifier:
                continue

            # Student Lookup Safety (by PK or Student ID field)
            student = None
            try:
                student = StudentProfile.objects.get(pk=int(std_identifier))
            except (ValueError, TypeError, StudentProfile.DoesNotExist):
                try:
                    student = StudentProfile.objects.get(student_id=str(std_identifier))
                except StudentProfile.DoesNotExist:
                    continue

            quiz = safe_float(item.get("quiz"))
            test = safe_float(item.get("test") or item.get("test1"))
            assignment = safe_float(item.get("assignment"))
            mid = safe_float(item.get("mid"))
            final = safe_float(item.get("final"))

            total = quiz + test + assignment + mid + final

            defaults_dict = {
                "quiz": quiz,
                "assignment": assignment,
                "mid": mid,
                "final": final,
                "total": total,
            }

            if hasattr(MarkList, 'test1'):
                defaults_dict["test1"] = test
            else:
                defaults_dict["test"] = test

            MarkList.objects.update_or_create(
                student=student,
                classroom=classroom,
                subject=subject,
                academic_year=academic_year,
                semester=semester,
                defaults=defaults_dict,
            )
            saved += 1

        return JsonResponse({
            "status": "success",
            "message": f"Milkaa'inaan marklist barattoota {saved} save ta'eera."
        })

    except (AcademicYear.DoesNotExist, ClassRoom.DoesNotExist, Subject.DoesNotExist) as e:
        return JsonResponse({"status": "error", "message": f"Daataan filatame bazaasii keessa hin jiru: {str(e)}"}, status=404)
    except Exception as e:
        return JsonResponse({"status": "error", "message": f"Dogoggora Save: {str(e)}"}, status=400)


# =========================
# TRANSFER MARKLIST TO ROSTER
# =========================

@csrf_exempt
@login_required
@user_passes_test(is_teacher_or_admin)
def transfer_roster(request):  # Maqaan `transfer_roster` ikka urls.py wajjin wal-simuuf sirreeffame
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "Mala POST qofa fayyadami"}, status=405)

    try:
        if request.content_type == "application/json" or request.body:
            try:
                data = json.loads(request.body.decode("utf-8"))
            except Exception:
                data = request.POST
        else:
            data = request.POST

        classroom_id = data.get("classroom") or data.get("classroom_id")
        academic_year_id = data.get("academicYear") or data.get("academic_year")

        if not classroom_id or not academic_year_id:
            return JsonResponse({"status": "error", "message": "Class fi Academic Year filachuun dirqama!"}, status=400)

        classroom = ClassRoom.objects.get(pk=int(classroom_id))
        academic_year = AcademicYear.objects.get(pk=int(academic_year_id))

        students = StudentProfile.objects.filter(classroom=classroom)

        for student in students:
            marks = MarkList.objects.filter(
                student=student,
                classroom=classroom,
                academic_year=academic_year,
            )

            total = 0.0
            count = 0

            for mark in marks:
                total += safe_float(mark.total)
                count += 1

            average = (total / count) if count > 0 else 0.0

            Roster.objects.update_or_create(
                student=student,
                classroom=classroom,
                academic_year=academic_year,
                defaults={
                    "total": total,
                    "average": average,
                    "status": "Pending",
                },
            )

        # Calculate Rank & Status Pass/Fail
        roster_list = Roster.objects.filter(
            classroom=classroom, academic_year=academic_year
        ).order_by("-average")

        for rank, row in enumerate(roster_list, start=1):
            row.rank = rank
            row.status = "Pass" if float(row.average) >= 50 else "Fail"
            row.save()

        return JsonResponse({
            "status": "success",
            "message": "Marklist gara Rosteritti milkaa'inaan dabrameera.",
        })

    except Exception as e:
        return JsonResponse({"status": "error", "message": f"Dogoggora Roster: {str(e)}"}, status=400)


# =========================
# MARKLIST PDF GENERATION
# =========================

@login_required
@user_passes_test(is_teacher_or_admin)
def marklist_pdf(request):
    classroom_id = request.GET.get("classroom")
    subject_id = request.GET.get("subject")
    academic_year_id = request.GET.get("academic_year")

    if not (classroom_id and subject_id and academic_year_id):
        return HttpResponse("Parametara barbaachisan hin guuttamne.", status=400)

    try:
        classroom = ClassRoom.objects.get(pk=int(classroom_id))
        subject = Subject.objects.get(pk=int(subject_id))
        academic_year = AcademicYear.objects.get(pk=int(academic_year_id))

        marks = MarkList.objects.filter(
            classroom=classroom, subject=subject, academic_year=academic_year
        ).select_related("student")

        response = HttpResponse(content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="Marklist_{classroom}_{subject}.pdf"'

        doc = SimpleDocTemplate(response, pagesize=landscape(A4))
        styles = getSampleStyleSheet()
        elements = []

        header_text = f"""
        <b>SCHOOL MARK LIST</b><br/>
        <b>Class:</b> {classroom} | <b>Subject:</b> {subject} | <b>Academic Year:</b> {academic_year}
        """
        elements.append(Paragraph(header_text, styles["Heading2"]))
        elements.append(Spacer(1, 15))

        table_data = [
            ["No", "Student Name", "Test", "Quiz", "Assignment", "Mid", "Final", "Total"]
        ]

        for idx, mark in enumerate(marks, start=1):
            test_val = getattr(mark, 'test1', getattr(mark, 'test', 0))
            
            # Student Name display safety
            std = mark.student
            if hasattr(std, 'user') and std.user:
                student_name = std.user.get_full_name() or std.user.username
            elif hasattr(std, 'first_name'):
                student_name = f"{std.first_name} {getattr(std, 'last_name', '')}".strip()
            else:
                student_name = str(std)

            table_data.append([
                str(idx),
                student_name,
                str(test_val),
                str(mark.quiz),
                str(mark.assignment),
                str(mark.mid),
                str(mark.final),
                str(mark.total),
            ])

        table = Table(table_data)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#2C3E50")),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ]))

        elements.append(table)
        doc.build(elements)

        return response

    except Exception as e:
        return HttpResponse(f"PDF uumuu irratti dogoggorri uumameera: {str(e)}", status=500)

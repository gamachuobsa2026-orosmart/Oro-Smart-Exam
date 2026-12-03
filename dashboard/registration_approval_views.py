from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction, IntegrityError
from django.http import HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import RegistrationApplication
from school.models import School, Department, Subject, ClassRoom
from teachers.models import Teacher, TeacherAssignment
from students.models import StudentProfile


def _school_admin_school(request):
    user = request.user

    if (
        not user.is_authenticated
        or not user.is_active
        or user.is_superuser
        or user.role != "SCHOOL_ADMIN"
        or not user.school_id
    ):
        return None

    return School.objects.filter(
        pk=user.school_id,
        approval_status="APPROVED",
    ).first()


@login_required(login_url="web-login")
def registration_applications(request):
    school = _school_admin_school(request)

    if not school:
        return HttpResponseForbidden(
            "Approved School Admin access only."
        )

    applications = (
        RegistrationApplication.objects
        .filter(
            school=school,
            role__in=["TEACHER", "STUDENT"],
            status="PENDING",
            user__school=school,
            user__is_active=False,
        )
        .select_related("user", "school")
        .order_by("-created_at")
    )

    return render(
        request,
        "dashboard/registration_applications.html",
        {
            "school": school,
            "applications": applications,
        },
    )


@login_required(login_url="web-login")
@require_POST
def registration_application_action(request, application_id):
    school = _school_admin_school(request)

    if not school:
        return HttpResponseForbidden(
            "Approved School Admin access only."
        )

    action = request.POST.get("action", "").strip().upper()
    reason = request.POST.get("rejection_reason", "").strip()

    if action not in ("APPROVE", "REJECT"):
        messages.error(request, "Invalid application action.")
        return redirect("registration-applications")

    if action == "REJECT" and not reason:
        messages.error(
            request,
            "Rejection reason is required.",
        )
        return redirect("registration-applications")

    try:
        with transaction.atomic():
            application = get_object_or_404(
                RegistrationApplication.objects.select_for_update(),
                pk=application_id,
                school=school,
                role__in=["TEACHER", "STUDENT"],
                status="PENDING",
            )

            user = application.user

            if (
                user.school_id != school.pk
                or user.role != application.role
                or user.is_active
            ):
                messages.error(
                    request,
                    "Application account details are inconsistent. "
                    "Approval was not performed.",
                )
                return redirect("registration-applications")

            if action == "REJECT":
                application.status = "REJECTED"
                application.rejection_reason = reason
                application.reviewed_by = request.user
                application.reviewed_at = timezone.now()
                application.save()

                user.is_active = False
                user.save(update_fields=["is_active"])

                messages.success(
                    request,
                    "Application rejected.",
                )
                return redirect("registration-applications")

            data = application.application_data

            if not isinstance(data, dict):
                messages.error(
                    request,
                    "Application data is invalid. Approval was not performed.",
                )
                return redirect("registration-applications")

            if application.role == "TEACHER":
                employee_id = request.POST.get(
                    "employee_id", ""
                ).strip()

                department_id = request.POST.get(
                    "department", ""
                ).strip()

                classroom_ids = request.POST.getlist(
                    "assignment_classroom[]"
                )
                subject_ids = request.POST.getlist(
                    "assignment_subject[]"
                )

                if not employee_id or len(employee_id) > 50:
                    messages.error(
                        request,
                        "Employee ID is required and must not exceed 50 characters.",
                    )
                    return redirect("registration-applications")

                if len(classroom_ids) != len(subject_ids):
                    messages.error(
                        request,
                        "Classroom and subject assignments do not match.",
                    )
                    return redirect("registration-applications")

                department = None
                if department_id:
                    department = Department.objects.filter(
                        pk=department_id,
                        school=school,
                    ).first()

                    if not department:
                        messages.error(request, "Invalid department.")
                        return redirect("registration-applications")

                assignments = []
                used_classrooms = set()

                for classroom_id, subject_id in zip(
                    classroom_ids, subject_ids
                ):
                    classroom_id = classroom_id.strip()
                    subject_id = subject_id.strip()

                    if not classroom_id and not subject_id:
                        continue

                    if not classroom_id or not subject_id:
                        messages.error(
                            request,
                            "Select both classroom and subject for every assignment.",
                        )
                        return redirect("registration-applications")

                    classroom = ClassRoom.objects.filter(
                        pk=classroom_id,
                        school=school,
                    ).first()

                    subject = Subject.objects.filter(
                        pk=subject_id,
                        school=school,
                    ).select_related("department").first()

                    if not classroom or not subject:
                        messages.error(
                            request,
                            "One or more selected classrooms or subjects do not belong to this school.",
                        )
                        return redirect("registration-applications")

                    if (
                        subject.department_id
                        and subject.department.school_id != school.pk
                    ):
                        messages.error(
                            request,
                            "A subject has an invalid department.",
                        )
                        return redirect("registration-applications")

                    if classroom.pk in used_classrooms:
                        messages.error(
                            request,
                            "A classroom cannot be assigned more than once.",
                        )
                        return redirect("registration-applications")

                    used_classrooms.add(classroom.pk)
                    assignments.append((classroom, subject))

                if not assignments:
                    messages.error(
                        request,
                        "At least one classroom and subject assignment is required.",
                    )
                    return redirect("registration-applications")

                if Teacher.objects.filter(
                    school=school,
                    employee_id=employee_id,
                ).exists():
                    messages.error(
                        request,
                        "This Employee ID already exists.",
                    )
                    return redirect("registration-applications")

                try:
                    experience_years = int(
                        data.get("experience_years") or 0
                    )
                except (ValueError, TypeError):
                    messages.error(
                        request,
                        "Invalid teacher experience information.",
                    )
                    return redirect("registration-applications")

                if experience_years < 0:
                    messages.error(
                        request,
                        "Experience years cannot be negative.",
                    )
                    return redirect("registration-applications")

                teacher = Teacher.objects.create(
                    school=school,
                    user=user,
                    employee_id=employee_id,
                    department=department,
                    qualification=str(
                        data.get("qualification") or ""
                    ).strip(),
                    experience_years=experience_years,
                    phone=user.phone or "",
                    is_active=True,
                )

                unique_subjects = {
                    subject.pk: subject
                    for classroom, subject in assignments
                }
                unique_classrooms = {
                    classroom.pk: classroom
                    for classroom, subject in assignments
                }

                teacher.subjects.set(unique_subjects.values())
                teacher.classrooms.set(unique_classrooms.values())

                for classroom, subject in assignments:
                    TeacherAssignment.objects.create(
                        teacher=teacher,
                        classroom=classroom,
                        subject=subject,
                    )

            elif application.role == "STUDENT":
                student_id = request.POST.get(
                    "student_id", ""
                ).strip()

                classroom_id = request.POST.get(
                    "classroom", ""
                ).strip()

                if not student_id or len(student_id) > 50 or not classroom_id:
                    messages.error(
                        request,
                        "Student ID and classroom are required.",
                    )
                    return redirect("registration-applications")

                classroom = ClassRoom.objects.filter(
                    pk=classroom_id,
                    school=school,
                ).first()

                if not classroom:
                    messages.error(
                        request,
                        "Invalid classroom.",
                    )
                    return redirect("registration-applications")

                if StudentProfile.objects.filter(
                    school=school,
                    student_id=student_id,
                ).exists():
                    messages.error(
                        request,
                        "This Student ID already exists in this school.",
                    )
                    return redirect("registration-applications")

                dob_value = data.get("date_of_birth", "")

                if not isinstance(dob_value, str):
                    messages.error(
                        request,
                        "Invalid student date of birth.",
                    )
                    return redirect("registration-applications")

                dob_text = dob_value.strip()

                try:
                    dob = date.fromisoformat(dob_text) if dob_text else None
                except ValueError:
                    messages.error(
                        request,
                        "Invalid student date of birth.",
                    )
                    return redirect("registration-applications")

                if dob and dob > timezone.localdate():
                    messages.error(
                        request,
                        "Date of birth cannot be in the future.",
                    )
                    return redirect("registration-applications")

                student = StudentProfile.objects.create(
                    school=school,
                    user=user,
                    student_id=student_id,
                    classroom=classroom,
                    date_of_birth=dob,
                    gender=str(data.get("gender") or "").strip(),
                    parent_name=str(data.get("parent_name") or "").strip(),
                    parent_phone=str(data.get("parent_phone") or "").strip(),
                    is_active=True,
                )

                student.system_code = (
                    f"ORO-{timezone.localdate().year}-{student.pk:06d}"
                )

                student.save(
                    update_fields=["system_code", "updated_at"]
                )

            application.status = "APPROVED"
            application.rejection_reason = ""
            application.reviewed_by = request.user
            application.reviewed_at = timezone.now()
            application.save()

            user.is_active = True
            user.save(update_fields=["is_active"])

        messages.success(
            request,
            "Application approved successfully.",
        )

    except IntegrityError:
        messages.error(
            request,
            "Approval failed because of a duplicate or database constraint.",
        )

    except (ValueError, TypeError):
        messages.error(
            request,
            "Approval failed. Check the submitted information.",
        )

    return redirect("registration-applications")

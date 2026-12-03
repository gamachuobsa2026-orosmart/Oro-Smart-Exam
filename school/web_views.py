from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST

from school.models import School
from .models import Subject
from .forms import SubjectForm


def _subject_school(request):
    user = request.user

    if not user.is_active:
        raise PermissionDenied

    if user.is_superuser:
        school_id = request.session.get("settings_school_id")
    elif getattr(user, "role", None) == "SCHOOL_ADMIN":
        school_id = user.school_id
    else:
        return None

    if not school_id:
        return None

    return School.objects.filter(
        pk=school_id,
        approval_status="APPROVED",
    ).first()


@login_required
def subjects_page(request):
    user = request.user

    if not user.is_active:
        raise PermissionDenied

    role = getattr(user, "role", None)
    is_superadmin = user.is_superuser
    is_school_admin = role == "SCHOOL_ADMIN"
    is_admin = role == "ADMIN" and not is_superadmin

    if not (is_superadmin or is_school_admin or is_admin):
        raise PermissionDenied

    can_manage = is_superadmin or is_school_admin
    school = _subject_school(request)

    if can_manage and school is None:
        return render(
            request,
            "school/subjects.html",
            {
                "subjects": Subject.objects.none(),
                "form": SubjectForm(),
                "can_manage": can_manage,
                "school": None,
            },
        )

    if request.method == "POST":
        if not can_manage:
            raise PermissionDenied

        subject_id = request.POST.get("subject_id")

        if subject_id:
            subject = get_object_or_404(
                Subject,
                pk=subject_id,
                school=school,
            )
            form = SubjectForm(request.POST, instance=subject)
        else:
            form = SubjectForm(request.POST)

        if form.is_valid():
            subject = form.save(commit=False)
            subject.school = school
            subject.save()
            return redirect("subjects-page")
    else:
        form = SubjectForm()

    if is_admin:
        subjects = Subject.objects.select_related(
            "school"
        ).all().order_by("name")
    else:
        subjects = Subject.objects.filter(
            school=school
        ).order_by("name")

    return render(
        request,
        "school/subjects.html",
        {
            "form": form,
            "subjects": subjects,
            "can_manage": can_manage,
            "school": school,
        },
    )


@login_required
def subject_edit(request, pk):
    user = request.user

    if not user.is_active:
        raise PermissionDenied

    if not (
        user.is_superuser
        or getattr(user, "role", None) == "SCHOOL_ADMIN"
    ):
        raise PermissionDenied

    school = _subject_school(request)
    if school is None:
        raise PermissionDenied

    subject = get_object_or_404(
        Subject,
        pk=pk,
        school=school,
    )

    if request.method == "POST":
        form = SubjectForm(request.POST, instance=subject)

        if form.is_valid():
            updated_subject = form.save(commit=False)
            updated_subject.school = school
            updated_subject.save()
            return redirect("subjects-page")
    else:
        form = SubjectForm(instance=subject)

    subjects = Subject.objects.filter(
        school=school
    ).order_by("name")

    return render(
        request,
        "school/subjects.html",
        {
            "form": form,
            "subjects": subjects,
            "editing": subject,
            "can_manage": True,
            "school": school,
        },
    )


@login_required
@require_POST
def subject_delete(request, pk):
    user = request.user

    if not user.is_active:
        raise PermissionDenied

    if not (
        user.is_superuser
        or getattr(user, "role", None) == "SCHOOL_ADMIN"
    ):
        raise PermissionDenied

    school = _subject_school(request)
    if school is None:
        raise PermissionDenied

    subject = get_object_or_404(
        Subject,
        pk=pk,
        school=school,
    )
    subject.delete()

    return redirect("subjects-page")

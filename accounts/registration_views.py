from django.contrib import messages
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django.contrib.auth.decorators import login_required

from accounts.models import User, RegistrationApplication
from school.models import School


def _registration_error(request, template, context, error):
    context["error"] = error
    return render(request, template, context)


@require_http_methods(["GET", "POST"])
def school_admin_registration(request):
    template = "accounts/register_school_admin.html"

    if request.method == "POST":
        data = request.POST
        username = data.get("username", "").strip()
        email = data.get("email", "").strip()
        password = data.get("password", "")
        confirm = data.get("confirm_password", "")
        school_name = data.get("school_name", "").strip()

        context = {"data": data}

        if not all([username, email, password, school_name]):
            return _registration_error(
                request, template, context,
                "Please complete all required fields."
            )

        if password != confirm:
            return _registration_error(
                request, template, context,
                "Passwords do not match."
            )

        try:
            validate_email(email)
        except ValidationError:
            return _registration_error(
                request, template, context,
                "Enter a valid email address."
            )

        if User.objects.filter(username__iexact=username).exists():
            return _registration_error(
                request, template, context,
                "Username already exists."
            )

        if User.objects.filter(email__iexact=email).exists():
            return _registration_error(
                request, template, context,
                "Email already exists."
            )

        try:
            validate_password(password)
        except ValidationError as exc:
            return _registration_error(
                request, template, context,
                " ".join(exc.messages)
            )

        with transaction.atomic():
            school = School.objects.create(
                school_name=school_name,
                phone=data.get("school_phone", "").strip(),
                email=data.get("school_email", "").strip(),
                address=data.get("school_address", "").strip(),
                city=data.get("city", "").strip(),
                country=data.get("country", "Ethiopia").strip() or "Ethiopia",
                approval_status="PENDING",
            )

            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=data.get("first_name", "").strip(),
                last_name=data.get("last_name", "").strip(),
                phone=data.get("phone", "").strip(),
                role="SCHOOL_ADMIN",
                school=school,
                is_active=False,
                is_staff=False,
                is_superuser=False,
            )

            RegistrationApplication.objects.create(
                user=user,
                role="SCHOOL_ADMIN",
                school=school,
                status="PENDING",
            )

        messages.success(
            request,
            "Your school application was submitted. "
            "Wait for Superadmin approval."
        )
        return redirect("web-login")

    return render(request, template, {"data": {}})


@require_http_methods(["GET", "POST"])
def teacher_registration(request):
    template = "accounts/register_teacher.html"
    schools = School.objects.filter(
        approval_status="APPROVED"
    ).order_by("school_name")

    if request.method == "POST":
        data = request.POST
        username = data.get("username", "").strip()
        email = data.get("email", "").strip()
        password = data.get("password", "")
        confirm = data.get("confirm_password", "")
        school = schools.filter(pk=data.get("school")).first()

        context = {"schools": schools, "data": data}

        if not all([username, email, password, school]):
            return _registration_error(
                request, template, context,
                "Complete all required fields and select an approved school."
            )

        if password != confirm:
            return _registration_error(
                request, template, context, "Passwords do not match."
            )

        try:
            validate_email(email)
        except ValidationError:
            return _registration_error(
                request, template, context,
                "Enter a valid email address."
            )

        if User.objects.filter(username__iexact=username).exists():
            return _registration_error(
                request, template, context, "Username already exists."
            )

        if User.objects.filter(email__iexact=email).exists():
            return _registration_error(
                request, template, context, "Email already exists."
            )

        try:
            validate_password(password)
        except ValidationError as exc:
            return _registration_error(
                request, template, context, " ".join(exc.messages)
            )

        experience_text = data.get("experience_years", "0").strip()
        try:
            experience_years = int(experience_text or 0)
            if experience_years < 0:
                raise ValueError
        except (ValueError, TypeError):
            return _registration_error(
                request, template, context,
                "Experience years must be a non-negative whole number."
            )

        with transaction.atomic():
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=data.get("first_name", "").strip(),
                last_name=data.get("last_name", "").strip(),
                phone=data.get("phone", "").strip(),
                role="TEACHER",
                school=school,
                is_active=False,
                is_staff=False,
                is_superuser=False,
            )

            RegistrationApplication.objects.create(
                user=user,
                role="TEACHER",
                school=school,
                application_data={
                    "qualification": data.get("qualification", "").strip(),
                    "experience_years": experience_years,
                },
            )

        messages.success(
            request,
            "Teacher application submitted. Wait for your School Admin."
        )
        return redirect("web-login")

    return render(request, template, {"schools": schools, "data": {}})


@require_http_methods(["GET", "POST"])
def student_registration(request):
    template = "accounts/register_student.html"
    schools = School.objects.filter(
        approval_status="APPROVED"
    ).order_by("school_name")

    if request.method == "POST":
        data = request.POST
        username = data.get("username", "").strip()
        email = data.get("email", "").strip()
        password = data.get("password", "")
        confirm = data.get("confirm_password", "")
        school = schools.filter(pk=data.get("school")).first()

        context = {"schools": schools, "data": data}

        if not all([username, email, password, school]):
            return _registration_error(
                request, template, context,
                "Complete all required fields and select an approved school."
            )

        if password != confirm:
            return _registration_error(
                request, template, context, "Passwords do not match."
            )

        try:
            validate_email(email)
        except ValidationError:
            return _registration_error(
                request, template, context,
                "Enter a valid email address."
            )

        if User.objects.filter(username__iexact=username).exists():
            return _registration_error(
                request, template, context, "Username already exists."
            )

        if User.objects.filter(email__iexact=email).exists():
            return _registration_error(
                request, template, context, "Email already exists."
            )

        try:
            validate_password(password)
        except ValidationError as exc:
            return _registration_error(
                request, template, context, " ".join(exc.messages)
            )

        with transaction.atomic():
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=data.get("first_name", "").strip(),
                last_name=data.get("last_name", "").strip(),
                phone=data.get("phone", "").strip(),
                role="STUDENT",
                school=school,
                is_active=False,
                is_staff=False,
                is_superuser=False,
            )

            RegistrationApplication.objects.create(
                user=user,
                role="STUDENT",
                school=school,
                application_data={
                    "date_of_birth": data.get("date_of_birth", "").strip(),
                    "gender": data.get("gender", "").strip(),
                    "parent_name": data.get("parent_name", "").strip(),
                    "parent_phone": data.get("parent_phone", "").strip(),
                },
            )

        messages.success(
            request,
            "Student application submitted. Wait for your School Admin."
        )
        return redirect("web-login")

    return render(request, template, {"schools": schools, "data": {}})

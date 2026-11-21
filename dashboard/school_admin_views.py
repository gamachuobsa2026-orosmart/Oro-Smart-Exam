from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from accounts.decorators import admin_required
from accounts.models import User
from school.models import School


@admin_required
def create_school_admin(request):
    approved_schools = School.objects.filter(
        approval_status="APPROVED"
    ).order_by("school_name")

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        email = request.POST.get("email", "").strip()
        password = request.POST.get("password", "")
        confirm_password = request.POST.get("confirm_password", "")
        school_id = request.POST.get("school")

        errors = []

        if not username:
            errors.append("Username is required.")

        if User.objects.filter(username=username).exists():
            errors.append("This username already exists.")

        if email and User.objects.filter(email=email).exists():
            errors.append("This email is already registered.")

        if not password:
            errors.append("Password is required.")

        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not approved_schools.exists():
            errors.append("There is no approved school available.")

        school = approved_schools.filter(pk=school_id).first()

        if not school:
            errors.append("Please select a valid approved school.")

        if password:
            try:
                validate_password(password)
            except ValidationError as error:
                errors.extend(error.messages)

        if errors:
            return render(request, "dashboard/create_school_admin.html", {
                "schools": approved_schools,
                "errors": errors,
                "username": username,
                "email": email,
            })

        User.objects.create_user(
            username=username,
            email=email,
            password=password,
            role="SCHOOL_ADMIN",
            school=school,
            is_superuser=False,
            is_staff=False,
            is_active=True,
        )

        messages.success(
            request,
            f"School Admin created successfully for {school.school_name}."
        )
        return redirect("create-school-admin")

    return render(request, "dashboard/create_school_admin.html", {
        "schools": approved_schools,
        "errors": [],
    })

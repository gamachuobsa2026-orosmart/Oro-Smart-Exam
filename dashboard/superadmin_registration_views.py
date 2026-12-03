from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import render, get_object_or_404

from accounts.models import RegistrationApplication


@login_required(login_url="web-login")
def superadmin_registration_applications(request):
    if not (
        request.user.is_active
        and request.user.is_superuser
        and request.user.role == "SUPERADMIN"
    ):
        return HttpResponseForbidden("Superadmin access only.")

    applications = RegistrationApplication.objects.select_related(
        "user", "school", "reviewed_by"
    ).all()

    status = request.GET.get("status", "").strip().upper()
    role = request.GET.get("role", "").strip().upper()

    valid_statuses = {"PENDING", "APPROVED", "REJECTED"}
    valid_roles = {"SCHOOL_ADMIN", "TEACHER", "STUDENT"}

    if status in valid_statuses:
        applications = applications.filter(status=status)
    else:
        status = ""

    if role in valid_roles:
        applications = applications.filter(role=role)
    else:
        role = ""

    context = {
        "applications": applications,
        "selected_status": status,
        "selected_role": role,
        "total_count": RegistrationApplication.objects.count(),
        "pending_count": RegistrationApplication.objects.filter(
            status="PENDING"
        ).count(),
        "approved_count": RegistrationApplication.objects.filter(
            status="APPROVED"
        ).count(),
        "rejected_count": RegistrationApplication.objects.filter(
            status="REJECTED"
        ).count(),
    }

    return render(
        request,
        "dashboard/superadmin_registration_applications.html",
        context,
    )


@login_required(login_url="web-login")
def superadmin_registration_application_detail(request, application_id):
    if not (
        request.user.is_active
        and request.user.is_superuser
        and request.user.role == "SUPERADMIN"
    ):
        return HttpResponseForbidden("Superadmin access only.")

    application = get_object_or_404(
        RegistrationApplication.objects.select_related(
            "user", "school", "reviewed_by"
        ),
        pk=application_id,
    )

    # Never expose password or other credential fields from stored JSON.
    sensitive_keys = {
        "password",
        "confirm_password",
        "password1",
        "password2",
        "new_password",
        "old_password",
        "current_password",
        "secret",
        "token",
    }

    safe_application_data = {
        key: value
        for key, value in (application.application_data or {}).items()
        if str(key).strip().lower() not in sensitive_keys
    }

    context = {
        "application": application,
        "user_obj": application.user,
        "school": application.school,
        "application_data": safe_application_data,
    }

    return render(
        request,
        "dashboard/superadmin_registration_application_detail.html",
        context,
    )

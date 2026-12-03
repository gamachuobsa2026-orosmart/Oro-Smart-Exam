import logging
from functools import wraps

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.db import transaction
from django.http import HttpResponseForbidden

from school.models import School
from accounts.models import RegistrationApplication


logger = logging.getLogger(__name__)


def superadmin_only(view_func):
    @wraps(view_func)
    @login_required(login_url="web-login")
    def wrapper(request, *args, **kwargs):
        if not (
            request.user.is_active
            and request.user.is_superuser
            and request.user.role == "SUPERADMIN"
        ):
            return HttpResponseForbidden("Superadmin access only.")
        return view_func(request, *args, **kwargs)

    return wrapper


@superadmin_only
def superadmin_schools(request):
    schools = School.objects.all().order_by("-created_at")

    context = {
        "schools": schools,
        "pending_count": schools.filter(
            approval_status="PENDING"
        ).count(),
        "approved_count": schools.filter(
            approval_status="APPROVED"
        ).count(),
        "rejected_count": schools.filter(
            approval_status="REJECTED"
        ).count(),
    }

    return render(
        request,
        "dashboard/superadmin_schools.html",
        context,
    )


@superadmin_only
@require_POST
def superadmin_school_action(request, school_id):
    action = request.POST.get("action", "").strip().upper()
    reason = request.POST.get("rejection_reason", "").strip()

    if action not in ("APPROVE", "REJECT"):
        messages.error(request, "Invalid school action.")
        return redirect("superadmin-schools")

    if action == "REJECT" and not reason:
        messages.error(
            request,
            "Please enter a reason before rejecting the school.",
        )
        return redirect("superadmin-schools")

    try:
        with transaction.atomic():
            school = get_object_or_404(
                School.objects.select_for_update(),
                pk=school_id,
            )

            if school.approval_status != "PENDING":
                messages.error(
                    request,
                    "Only pending schools can be reviewed.",
                )
                return redirect("superadmin-schools")

            application = (
                RegistrationApplication.objects
                .select_for_update()
                .select_related("user")
                .filter(
                    school=school,
                    role="SCHOOL_ADMIN",
                    status="PENDING",
                )
                .first()
            )

            # A school must have a valid pending school-admin application.
            if application is None:
                messages.error(
                    request,
                    "No pending School Admin application was found. "
                    "The school was not changed.",
                )
                return redirect("superadmin-schools")

            admin_user = application.user

            # Verify the application and account belong to this school.
            if (
                admin_user.school_id != school.pk
                or admin_user.role != "SCHOOL_ADMIN"
                or admin_user.is_active
                or admin_user.is_superuser
            ):
                messages.error(
                    request,
                    "School Admin account details are inconsistent. "
                    "The school was not changed.",
                )
                return redirect("superadmin-schools")

            now = timezone.now()

            if action == "APPROVE":
                school.approval_status = "APPROVED"
                school.approved_at = now
                school.rejection_reason = ""

                application.status = "APPROVED"
                application.rejection_reason = ""

                admin_user.is_active = True
                admin_user.save(update_fields=["is_active"])

                messages.success(
                    request,
                    f"{school.school_name} approved successfully.",
                )

            else:
                school.approval_status = "REJECTED"
                school.approved_at = None
                school.rejection_reason = reason

                application.status = "REJECTED"
                application.rejection_reason = reason

                admin_user.is_active = False
                admin_user.save(update_fields=["is_active"])

                messages.success(
                    request,
                    f"{school.school_name} rejected.",
                )

            application.reviewed_by = request.user
            application.reviewed_at = now
            application.save(update_fields=[
                "status",
                "rejection_reason",
                "reviewed_by",
                "reviewed_at",
                "updated_at",
            ])

            school.save(update_fields=[
                "approval_status",
                "approved_at",
                "rejection_reason",
                "updated_at",
            ])

    except Exception:
        logger.exception(
            "Superadmin school action failed for school_id=%s",
            school_id,
        )
        messages.error(
            request,
            "School action failed. Please check the server logs.",
        )

    return redirect("superadmin-schools")

from functools import wraps

from django.core.exceptions import PermissionDenied
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import get_object_or_404
from rest_framework.permissions import SAFE_METHODS

from school.models import School


def is_global_admin(user):
    return (
        user.is_authenticated
        and getattr(user, "role", None) == "ADMIN"
    )


def is_school_admin(user):
    return (
        user.is_authenticated
        and getattr(user, "role", None) == "SCHOOL_ADMIN"
        and bool(user.school_id)
    )


def student_admin_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        user = request.user

        if not user.is_authenticated:
            return redirect_to_login(request.get_full_path())

        if is_global_admin(user):
            if request.method not in SAFE_METHODS:
                raise PermissionDenied(
                    "ADMIN has read-only access to student records."
                )
            return view_func(request, *args, **kwargs)

        if is_school_admin(user):
            approved = School.objects.filter(
                pk=user.school_id,
                approval_status="APPROVED",
            ).exists()

            if approved:
                return view_func(request, *args, **kwargs)

        raise PermissionDenied(
            "You are not allowed to manage students."
        )

    return wrapper


def resolve_management_school(user, requested_school_id=None):
    if is_global_admin(user):
        if not requested_school_id:
            return None

        return get_object_or_404(
            School,
            pk=requested_school_id,
            approval_status="APPROVED",
        )

    if is_school_admin(user):
        return get_object_or_404(
            School,
            pk=user.school_id,
            approval_status="APPROVED",
        )

    raise PermissionDenied(
        "You are not allowed to manage students."
    )

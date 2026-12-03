from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from accounts.decorators import admin_required
from accounts.models import User
from school.models import School


@admin_required
def create_school_admin(request):
    messages.error(
        request,
        "Direct School Admin creation is disabled. "
        "School Admin accounts must pass Superadmin approval."
    )
    return redirect("dashboard-home")

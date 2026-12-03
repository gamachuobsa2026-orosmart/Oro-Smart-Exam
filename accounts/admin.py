from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.core.exceptions import ValidationError

from .models import User


class SecureUserCreationForm(UserCreationForm):
    class Meta:
        model = User
        fields = (
            "username",
            "email",
            "role",
            "school",
            "phone",
        )

    def clean_role(self):
        role = self.cleaned_data.get("role")
        if role == "SUPERADMIN":
            raise ValidationError(
                "SUPERADMIN account haaraa karaa kanaan uumuu hin dandeessu."
            )
        return role


class SecureUserChangeForm(UserChangeForm):
    class Meta:
        model = User
        fields = (
            "username",
            "email",
            "first_name",
            "last_name",
            "role",
            "school",
            "phone",
            "school_name",
            "address",
            "date_of_birth",
            "profile_image",
            "is_active",
            "is_verified",
        )

    def clean_role(self):
        role = self.cleaned_data.get("role")
        if role == "SUPERADMIN":
            raise ValidationError(
                "Role SUPERADMIN karaa kanaan kennuun hin danda'amu."
            )
        return role


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    form = SecureUserChangeForm
    add_form = SecureUserCreationForm

    list_display = (
        "username",
        "email",
        "role",
        "school",
        "is_active",
        "is_verified",
    )

    list_filter = (
        "role",
        "is_active",
        "is_verified",
        "school",
    )

    search_fields = (
        "username",
        "email",
        "first_name",
        "last_name",
    )

    ordering = ("username",)

    fieldsets = (
        ("Account Information", {
            "fields": (
                "username",
                "email",
                "first_name",
                "last_name",
            )
        }),
        ("Role and School", {
            "fields": (
                "role",
                "school",
            )
        }),
        ("Profile Information", {
            "fields": (
                "phone",
                "school_name",
                "address",
                "date_of_birth",
                "profile_image",
            )
        }),
        ("Account Status", {
            "fields": (
                "is_active",
                "is_verified",
            )
        }),
        ("System Information (Read Only)", {
            "fields": (
                "last_login",
                "date_joined",
                "created_at",
                "updated_at",
            )
        }),
    )

    add_fieldsets = (
        ("Create Account", {
            "classes": ("wide",),
            "fields": (
                "username",
                "email",
                "role",
                "school",
                "phone",
                "password1",
                "password2",
            ),
        }),
    )

    readonly_fields = (
        "last_login",
        "date_joined",
        "created_at",
        "updated_at",
    )

    filter_horizontal = ()

    def _is_superadmin(self, request):
        user = request.user
        return (
            user.is_authenticated
            and user.is_active
            and user.is_staff
            and user.is_superuser
            and getattr(user, "role", None) == "SUPERADMIN"
        )

    def has_module_permission(self, request):
        return self._is_superadmin(request)

    def has_view_permission(self, request, obj=None):
        if not self._is_superadmin(request):
            return False
        if obj is not None and obj.role == "SUPERADMIN":
            return obj.pk == request.user.pk
        return True

    def has_add_permission(self, request):
        return self._is_superadmin(request)

    def has_change_permission(self, request, obj=None):
        if not self._is_superadmin(request):
            return False
        if obj is None:
            return True
        # SUPERADMIN account kamiyyuu jijjiiruun hin danda'amu.
        if obj.role == "SUPERADMIN":
            return False
        # Account ofii isaa jijjiiruun hin danda'amu.
        if obj.pk == request.user.pk:
            return False
        return True

    def has_delete_permission(self, request, obj=None):
        if not self._is_superadmin(request):
            return False
        if obj is None:
            return True
        # Ofii isaa ykn SUPERADMIN biraa haquun hin danda'amu.
        if obj.pk == request.user.pk:
            return False
        if obj.role == "SUPERADMIN":
            return False
        return True

    def save_model(self, request, obj, form, change):
        # Explicit role-based system privileges.
        if obj.role == "ADMIN":
            obj.is_staff = True
            obj.is_superuser = True
        elif obj.role == "SUPERADMIN":
            raise ValidationError(
                "SUPERADMIN account karaa Admin kanaan uumuu hin danda'amu."
            )
        else:
            obj.is_staff = False
            obj.is_superuser = False

        if obj.role == "SUPERADMIN":
            raise ValidationError(
                "SUPERADMIN account karaa Admin kanaan uumuu hin danda'amu."
            )

        super().save_model(request, obj, form, change)

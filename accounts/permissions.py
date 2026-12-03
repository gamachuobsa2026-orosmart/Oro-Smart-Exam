from rest_framework.permissions import BasePermission, SAFE_METHODS


class RolePermission(BasePermission):
    allowed_roles = []

    def has_permission(self, request, view):
        user = request.user

        if not user or not user.is_authenticated or not user.is_active:
            return False

        # Explicit role checks: superuser status grants no other role.
        role = getattr(user, "role", None)

        if role not in self.allowed_roles:
            return False

        # Normal ADMIN is strictly read-only.
        if role == "ADMIN":
            return request.method in SAFE_METHODS

        return True


class IsAdmin(RolePermission):
    allowed_roles = ["ADMIN"]


class IsTeacher(RolePermission):
    allowed_roles = ["TEACHER"]


class IsStudent(RolePermission):
    allowed_roles = ["STUDENT"]


class IsTeacherOrAdmin(RolePermission):
    allowed_roles = ["ADMIN", "TEACHER"]


class IsAnyStaff(RolePermission):
    allowed_roles = ["ADMIN", "TEACHER"]

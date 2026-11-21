from rest_framework.permissions import BasePermission


class RolePermission(BasePermission):
    allowed_roles = []

    def has_permission(self, request, view):
        user = request.user

        if not user or not user.is_authenticated:
            return False

        # Superuser ADMIN qofa akka ta'ee ilaalama.
        if user.is_superuser:
            return "ADMIN" in self.allowed_roles

        return getattr(user, "role", None) in self.allowed_roles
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

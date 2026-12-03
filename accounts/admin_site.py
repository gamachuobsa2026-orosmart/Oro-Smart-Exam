from django.contrib.admin import AdminSite

from .models import User
from .admin import UserAdmin


class SecureAdminSite(AdminSite):
    site_header = "Oro Smart Exam - Super Administration"
    site_title = "Oro Smart Exam Administration"
    index_title = "User and Role Management"

    def has_permission(self, request):
        user = request.user
        return (
            user.is_authenticated
            and user.is_active
            and user.is_staff
            and user.is_superuser
            and getattr(user, "role", None) == "SUPERADMIN"
        )


secure_admin_site = SecureAdminSite(name="admin")
secure_admin_site.register(User, UserAdmin)

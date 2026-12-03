from django.urls import path

from .school_admin_views import create_school_admin
from .views import (
    home_dashboard,
    superadmin_dashboard,
    admin_dashboard,
    SuperadminDashboardView,
    AdminDashboardView,
    SchoolAdminDashboardView,
    TeacherDashboardView,
    StudentDashboardView,
)
from .superadmin_views import (
    superadmin_schools,
    superadmin_school_action,
)
from .superadmin_registration_views import (
    superadmin_registration_applications,
    superadmin_registration_application_detail,
)
from .registration_approval_views import (
    registration_applications,
    registration_application_action,
)

urlpatterns = [
    # HTML dashboards
    path("", home_dashboard, name="dashboard-home"),
    path("admin/", admin_dashboard, name="admin-dashboard"),
    path("superadmin/", superadmin_dashboard, name="superadmin-dashboard"),

    # School admin creation
    path(
        "create-school-admin/",
        create_school_admin,
        name="create-school-admin",
    ),

    # Superadmin school management
    path(
        "superadmin/schools/",
        superadmin_schools,
        name="superadmin-schools",
    ),
    path(
        "superadmin/schools/<int:school_id>/action/",
        superadmin_school_action,
        name="superadmin-school-action",
    ),

    # Superadmin registration application visibility
    path(
        "superadmin/registration-applications/",
        superadmin_registration_applications,
        name="superadmin-registration-applications",
    ),
    path(
        "superadmin/registration-applications/<int:application_id>/",
        superadmin_registration_application_detail,
        name="superadmin-registration-application-detail",
    ),

    # School admin applications
    path(
        "school-admin/applications/",
        registration_applications,
        name="registration-applications",
    ),
    path(
        "school-admin/applications/<int:application_id>/action/",
        registration_application_action,
        name="registration-application-action",
    ),

    # Dashboard APIs
    path(
        "api/superadmin/",
        SuperadminDashboardView.as_view(),
        name="dashboard-superadmin-api",
    ),
    path(
        "api/admin/",
        AdminDashboardView.as_view(),
        name="admin-dashboard-api",
    ),
    path(
        "api/school-admin/",
        SchoolAdminDashboardView.as_view(),
        name="dashboard-school-admin-api",
    ),
    path(
        "api/teacher/",
        TeacherDashboardView.as_view(),
        name="teacher-dashboard-api",
    ),
    path(
        "api/student/",
        StudentDashboardView.as_view(),
        name="student-dashboard-api",
    ),
]

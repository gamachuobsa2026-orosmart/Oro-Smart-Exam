from django.urls import path
from .school_admin_views import create_school_admin
from .views import (
    home_dashboard,
    admin_dashboard,
    AdminDashboardView,
    TeacherDashboardView,
    StudentDashboardView,
)

urlpatterns = [
    path("", home_dashboard, name="dashboard-home"),
    path("create-school-admin/", create_school_admin, name="create-school-admin"),

    # HTML Dashboard
    path("admin/", admin_dashboard, name="admin-dashboard"),

    # API Dashboard
    path("api/admin/", AdminDashboardView.as_view(), name="admin-dashboard-api"),
    path("api/teacher/", TeacherDashboardView.as_view(), name="teacher-dashboard-api"),
    path("api/student/", StudentDashboardView.as_view(), name="student-dashboard-api"),
]

from django.urls import path

from .views import (
    RegisterView,
    ProfileView,
    AdminDashboardView,
    TeacherDashboardView,
    StudentDashboardView,
    logout_view,
    profile_page,
    login_view,
)

from django.contrib.auth import views as auth_views
from .registration_views import (
    school_admin_registration,
    teacher_registration,
    student_registration,
)


urlpatterns = [
    path("register/school-admin/", school_admin_registration,
         name="register-school-admin"),
    path("register/teacher/", teacher_registration,
         name="register-teacher"),
    path("register/student/", student_registration,
         name="register-student"),



    # HTML LOGIN
    path(
        "login/",
        login_view,
        name="web-login",
    ),



    # LOGOUT
    path(
        "logout/",
        logout_view,
        name="logout"
    ),



    # REGISTER API
    path(
        "register/",
        RegisterView.as_view(),
        name="register"
    ),



    # PROFILE API
    path(
        "profile/",
        profile_page,
        name="profile"
    ),



    # ADMIN API
    path(
        "admin-dashboard/",
        AdminDashboardView.as_view(),
        name="admin-dashboard-api"
    ),



    # TEACHER API
    path(
        "teacher-dashboard/",
        TeacherDashboardView.as_view(),
        name="teacher-dashboard"
    ),



    # STUDENT API
    path(
        "student-dashboard/",
        StudentDashboardView.as_view(),
        name="student-dashboard"
    ),

]

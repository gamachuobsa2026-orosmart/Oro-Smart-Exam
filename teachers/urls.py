from django.urls import path

from .views import (
    teachers_page,
    TeacherProfileView,
    TeacherListView,
    CreateTeacherView,
    TeacherDashboardView,
)

urlpatterns = [

    # Web Page
    path("", teachers_page, name="teachers-page"),

    # Teacher Profile
    path(
        "profile/",
        TeacherProfileView.as_view(),
        name="teacher-profile",
    ),

    # Teacher List
    path(
        "list/",
        TeacherListView.as_view(),
        name="teacher-list",
    ),

    # Create Teacher
    path(
        "create/",
        CreateTeacherView.as_view(),
        name="teacher-create",
    ),

    # Dashboard
    path(
        "dashboard/",
        TeacherDashboardView.as_view(),
        name="teacher-dashboard",
    ),
]

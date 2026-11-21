from django.urls import path

from .views import (
    StudentListCreateView,
    StudentProfileView,
    StudentExcelImportView,
    ClassRosterView,
)

urlpatterns = [
    path(
        "api/",
        StudentListCreateView.as_view(),
        name="students",
    ),
    path(
        "api/profile/",
        StudentProfileView.as_view(),
        name="student-profile-api",
    ),
    path(
        "import-excel/",
        StudentExcelImportView.as_view(),
        name="student-import-excel",
    ),
    path(
        "roster/<int:classroom_id>/",
        ClassRosterView.as_view(),
        name="class-roster",
    ),
]

from django.urls import path

from .web_views import (
    students_page,
    student_add,
    student_edit,
    student_delete,
    student_import_page,
    student_profile,
    download_student_template,
)


urlpatterns = [

    path(
        "",
        students_page,
        name="students-page"
    ),

    path(
        "add/",
        student_add,
        name="student-add"
    ),

    path(
        "import/",
        student_import_page,
        name="student-import-page"
    ),

    path(
        "edit/<int:pk>/",
        student_edit,
        name="student-edit"
    ),

    path(
        "delete/<int:pk>/",
        student_delete,
        name="student-delete"
    ),

    path(
        "template/",
        download_student_template,
        name="student-template"
    ),

    path(
        "profile/",
        student_profile,
        name="student-profile"
    ),

]

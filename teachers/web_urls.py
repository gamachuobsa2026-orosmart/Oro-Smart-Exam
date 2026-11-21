from django.urls import path

from .views import (
    teachers_page,
    create_teacher_page,
)

urlpatterns = [
    path(
        "",
        teachers_page,
        name="teachers-page",
    ),

    path(
        "create/",
        create_teacher_page,
        name="teacher-create",
    ),
]

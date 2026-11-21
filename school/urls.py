from django.urls import path

from .views import (
    subjects_page,
    SchoolView,
    AcademicYearView,
    ClassRoomView,
    SubjectView,
    simple_school_settings,
)


urlpatterns = [

    path(
        "schools/",
        SchoolView.as_view(),
        name="schools",
    ),

    path(
        "academic-years/",
        AcademicYearView.as_view(),
        name="academic-years",
    ),

    path(
        "classrooms/",
        ClassRoomView.as_view(),
        name="classrooms",
    ),

    path(
        "subjects/",
        SubjectView.as_view(),
        name="subjects",
    ),

    path(
        "subjects-page/",
        subjects_page,
        name="subjects-page",
    ),
]

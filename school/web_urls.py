from django.urls import path
from . import web_views

urlpatterns = [

    path(
        "",
        web_views.subjects_page,
        name="subjects-page",
    ),

    path(
        "edit/<int:pk>/",
        web_views.subject_edit,
        name="subject-edit",
    ),

    path(
        "delete/<int:pk>/",
        web_views.subject_delete,
        name="subject-delete",
    ),

]

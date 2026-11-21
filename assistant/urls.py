from django.urls import path
from .views import (
    assistant_page,
    AssistantView,
    exam_generator,
)

urlpatterns = [
    path("", assistant_page, name="assistant"),
    path("api/", AssistantView.as_view(), name="assistant-api"),
    path(
        "exam-generator/",
        exam_generator,
        name="exam-generator",
    ),
]

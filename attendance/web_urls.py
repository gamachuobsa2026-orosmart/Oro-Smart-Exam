from django.urls import path
from .views import attendance_home, mark_attendance, attendance_report, attendance_pdf, delete_attendance, edit_attendance

urlpatterns = [
    path("", attendance_home, name="attendance-home"),
    path("mark/", mark_attendance, name="attendance-mark"),
    path("report/", attendance_report, name="attendance-report"),
    path("pdf/", attendance_pdf, name="attendance-pdf"),
    path("edit/<int:pk>/", edit_attendance, name="attendance-edit"),
    path("delete/<int:pk>/", delete_attendance, name="attendance-delete"),
]

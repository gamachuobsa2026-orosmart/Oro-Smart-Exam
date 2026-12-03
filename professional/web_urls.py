from django.urls import path
from .views import (
    lesson_plan_generator, lesson_plan_list, lesson_plan_pdf, weekly_lesson_plan_pdf, edit_lesson_plan, delete_lesson_plan,
    annual_lesson_plan_create, annual_lesson_plan_pdf, annual_lesson_plan_delete, dow_create, dow_detail, dow_activity_add, dow_monthly_report, dow_pdf, dow_monthly_pdf, dow_delete,
    monthly_work, monthly_work_pdf, monthly_work_delete, teacher_assistant_page, teacher_assistant_delete,
)
urlpatterns=[
 path("",lesson_plan_list,name="professional-home"),
 path("daily/",lesson_plan_generator,name="lesson-plan-create"),
 path("annual/",annual_lesson_plan_create,name="annual-lesson-plan-create"),
 path("annual/<int:pk>/pdf/",annual_lesson_plan_pdf,name="annual-lesson-plan-pdf"),
 path("annual/<int:pk>/delete/",annual_lesson_plan_delete,name="annual-lesson-plan-delete"),
 path("pdf/<int:pk>/",lesson_plan_pdf,name="lesson-plan-pdf"),
    path("lesson-plan/<int:pk>/weekly-pdf/",weekly_lesson_plan_pdf,name="lesson-plan-weekly-pdf"),
 path("edit/<int:pk>/",edit_lesson_plan,name="lesson-plan-edit"),
 path("delete/<int:pk>/",delete_lesson_plan,name="lesson-plan-delete"),
 path("dow/",dow_create,name="dow-create"),
 path("dow/<int:pk>/",dow_detail,name="dow-detail"),
 path("dow/<int:pk>/pdf/",dow_pdf,name="dow-pdf"),
 path("dow/<int:pk>/delete/",dow_delete,name="dow-delete"),
 path("dow/<int:pk>/activity/",dow_activity_add,name="dow-activity-add"),
 path("dow/<int:pk>/monthly/",dow_monthly_report,name="dow-monthly-report"),
 path("dow/<int:plan_id>/monthly/<int:report_id>/pdf/",dow_monthly_pdf,name="dow-monthly-pdf"),
 path("monthly-work/",monthly_work,name="monthly-work"),
 path("monthly-work/<int:pk>/pdf/",monthly_work_pdf,name="monthly-work-pdf"),
 path("monthly-work/<int:pk>/delete/",monthly_work_delete,name="monthly-work-delete"),
 path("teacher-assistant/",teacher_assistant_page,name="teacher-assistant-page"),
 path("teacher-assistant/<int:pk>/delete/",teacher_assistant_delete,name="teacher-assistant-delete"),
]

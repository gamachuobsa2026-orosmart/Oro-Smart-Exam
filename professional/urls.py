from django.urls import path

from .views import (
    TeacherAssistantView,
    LessonPlanView,
    CPDView,
    CPDReportView,
    professional_home,

    lesson_plan_generator,
    lesson_plan_list,
    lesson_plan_pdf,
    weekly_lesson_plan_pdf,
    edit_lesson_plan,
    delete_lesson_plan,

    annual_lesson_plan_create,
    annual_lesson_plan_pdf,
    annual_lesson_plan_delete,

    dow_create,
    dow_detail,
    dow_activity_add,
    dow_monthly_report,
    dow_implementation,
    dow_pdf,
    dow_monthly_pdf,
    dow_delete,

    monthly_work,
    monthly_work_pdf,
    monthly_work_delete,

    cpd_list,

    teacher_assistant_page,
    teacher_assistant_delete,
    academic_calendar_create,
    textbook_create,
    teacher_guide_create,
)


urlpatterns = [
    path(
        "sources/calendar/",
        academic_calendar_create,
        name="academic-calendar-create",
    ),
    path(
        "sources/textbook/",
        textbook_create,
        name="textbook-create",
    ),
    path(
        "sources/teacher-guide/",
        teacher_guide_create,
        name="teacher-guide-create",
    ),

    path("", professional_home, name="professional-home"),

    path(
        "assistant/",
        TeacherAssistantView.as_view(),
        name="teacher-assistant",
    ),

    path(
        "assistant/page/",
        teacher_assistant_page,
        name="teacher-assistant-page",
    ),

    path(
        "assistant/delete/<int:pk>/",
        teacher_assistant_delete,
        name="teacher-assistant-delete",
    ),


    path(
        "api/lesson-plan/",
        LessonPlanView.as_view(),
        name="lesson-plan-api",
    ),

    path(
        "daily/",
        lesson_plan_generator,
        name="lesson-plan-create",
    ),

    path(
        "lesson-plan/list/",
        lesson_plan_list,
        name="lesson-plan-list",
    ),

    path(
        "lesson-plan/<int:pk>/pdf/",
        lesson_plan_pdf,
        name="lesson-plan-pdf",
    ),
    path(
        "lesson-plan/<int:pk>/weekly-pdf/",
        weekly_lesson_plan_pdf,
        name="lesson-plan-weekly-pdf",
    ),

    path(
        "lesson-plan/<int:pk>/edit/",
        edit_lesson_plan,
        name="lesson-plan-edit",
    ),

    path(
        "lesson-plan/<int:pk>/delete/",
        delete_lesson_plan,
        name="lesson-plan-delete",
    ),


    path(
        "annual/",
        annual_lesson_plan_create,
        name="annual-lesson-plan-create",
    ),

    path(
        "annual/<int:pk>/pdf/",
        annual_lesson_plan_pdf,
        name="annual-lesson-plan-pdf",
    ),

    path(
        "annual/<int:pk>/delete/",
        annual_lesson_plan_delete,
        name="annual-lesson-plan-delete",
    ),


    path(
        "dow/",
        dow_create,
        name="dow-create",
    ),

    path(
        "dow/<int:pk>/",
        dow_detail,
        name="dow-detail",
    ),

    path(
        "dow/<int:pk>/activity/",
        dow_activity_add,
        name="dow-activity-add",
    ),

    path(
        "dow/<int:pk>/monthly-report/",
        dow_monthly_report,
        name="dow-monthly-report",
    ),
    path(
        "dow/<int:pk>/implementation/",
        dow_implementation,
        name="dow-implementation",
    ),

    path(
        "dow/<int:pk>/pdf/",
        dow_pdf,
        name="dow-pdf",
    ),

    path(
        "dow/<int:plan_id>/<int:report_id>/pdf/",
        dow_monthly_pdf,
        name="dow-monthly-pdf",
    ),

    path(
        "dow/<int:pk>/delete/",
        dow_delete,
        name="dow-delete",
    ),


    path(
        "monthly-work/",
        monthly_work,
        name="monthly-work",
    ),

    path(
        "monthly-work/<int:pk>/pdf/",
        monthly_work_pdf,
        name="monthly-work-pdf",
    ),

    path(
        "monthly-work/<int:pk>/delete/",
        monthly_work_delete,
        name="monthly-work-delete",
    ),


    path(
        "cpd/",
        cpd_list,
        name="cpd-list",
    ),

    path(
        "api/cpd/",
        CPDView.as_view(),
        name="teacher-cpd",
    ),

    path(
        "api/cpd-report/",
        CPDReportView.as_view(),
        name="cpd-report",
    ),
]

from django.urls import path
from django.shortcuts import redirect
from . import views
from .views import transfer_marklist_to_roster


urlpatterns = [

    path(
        "",
        lambda request: redirect("result_selection"),
        name="results_home"
    ),

    path(
        "selection/",
        views.result_selection,
        name="result_selection"
    ),

    path(
        "marklist/",
        views.marklist,
        name="marklist"
    ),

    path(
        "marklist/pdf/",
        views.download_marklist,
        name="download_marklist"
    ),

    path(
        "roster/",
        views.roster,
        name="roster"
    ),

    path(
        "roster_annual/",
        views.roster_annual,
        name="roster_annual"
    ),

    path(
        "reportcard/",
        views.reportcard_list,
        name="reportcard-list"
    ),


    path(
        "reportcard/<int:student_id>/",
        views.reportcard_view,
        name="reportcard"
    ),
    path(
        "reportcard/pdf/<int:student_id>/",
        views.reportcard_pdf,
        name="reportcard_pdf"
    ),

    path(
        "open-reportcard/",
        views.open_reportcard,
        name="open_reportcard"
    ),

    path(
        "transfer-marklist/",
        transfer_marklist_to_roster,
        name="transfer_marklist"
    ),

    path(
        "my-results/",
        views.my_result,
        name="my-results"
    ),

    path(
        "my-report/",
        views.my_report,
        name="my-report"
    ),

    path(
        "student-dashboard/",
        views.student_dashboard,
        name="student_dashboard"
    ),

    path(
        "teacher-dashboard/",
        views.teacher_dashboard,
        name="teacher_dashboard"
    ),

   path(
        "marklist-selection/",
        views.marklist_selection,
        name="marklist_selection",
    ),
    path(
        "roster-selection/",
        views.roster_selection,
        name="roster_selection",
    ),

    path(
        "roster-annual-selection/",
        views.roster_annual_selection,
        name="roster_annual_selection",
    ),
]

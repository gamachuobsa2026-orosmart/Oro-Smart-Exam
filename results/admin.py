
from django.contrib import admin

from .models import (
    StudentResult,
    ResultFormula,
    AcademicSelection,
    MarkList,
    Roster,
    ReportCard,
)


@admin.register(StudentResult)
class StudentResultAdmin(admin.ModelAdmin):

    list_display = (
        "student",
        "subject",
        "semester",
        "test1",
        "test2",
        "quiz",
        "mid1",
        "mid2",
        "assignment1",
        "assignment2",
        "final",
        "total",
    )

    list_filter = (
        "semester",
        "subject",
    )

    search_fields = (
        "student__user__username",
        "student__user__first_name",
        "student__user__last_name",
        "subject__name",
    )


@admin.register(MarkList)
class MarkListAdmin(admin.ModelAdmin):

    list_display = (
        "student",
        "classroom",
        "subject",
        "semester",
        "total",
        "submitted",
        "transferred",
    )

    list_filter = (
        "semester",
        "classroom",
        "subject",
        "submitted",
        "transferred",
    )

    search_fields = (
        "student__user__username",
        "student__user__first_name",
        "student__user__last_name",
        "subject__name",
        "classroom__name",
    )


@admin.register(Roster)
class RosterAdmin(admin.ModelAdmin):

    list_display = (
        "student",
        "classroom",
        "total",
        "average",
        "rank_sem1",
        "rank_sem2",
        "rank_annual",
        "status",
    )

    list_filter = (
        "classroom",
        "academic_year",
    )

    search_fields = (
        "student__user__username",
        "student__user__first_name",
        "student__user__last_name",
    )


@admin.register(ReportCard)
class ReportCardAdmin(admin.ModelAdmin):

    list_display = (
        "student",
        "subject",
        "semester1",
        "semester2",
        "total",
        "conduct",
        "approved",
    )

    list_filter = (
        "subject",
        "approved",
    )

    search_fields = (
        "student__user__username",
        "student__user__first_name",
        "student__user__last_name",
        "subject__name",
    )


# ------------------------------------------------------------
# ResultFormula and AcademicSelection are kept in the database
# because existing result code may use them.
# They are NOT separate admin workflows.
# ------------------------------------------------------------

try:
    admin.site.unregister(ResultFormula)
except admin.sites.NotRegistered:
    pass

try:
    admin.site.unregister(AcademicSelection)
except admin.sites.NotRegistered:
    pass

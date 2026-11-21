
from django.contrib import admin

from .models import (
    School,
    AcademicYear,
    Semester,
    Grade,
    Department,
    Subject,
    ClassRoom,
)


@admin.register(School)
class SchoolAdmin(admin.ModelAdmin):

    list_display = (
        "school_name",
        "principal",
        "phone",
        "email",
    )

    search_fields = (
        "school_name",
        "principal",
        "email",
    )


@admin.register(Grade)
class GradeAdmin(admin.ModelAdmin):

    list_display = (
        "name",
        "description",
    )

    search_fields = (
        "name",
    )


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):

    list_display = (
        "name",
        "head_name",
    )

    search_fields = (
        "name",
        "head_name",
    )


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):

    list_display = (
        "name",
        "code",
        "department",
        "credit",
    )

    list_filter = (
        "department",
    )

    search_fields = (
        "name",
        "code",
    )


@admin.register(ClassRoom)
class ClassRoomAdmin(admin.ModelAdmin):

    list_display = (
        "grade",
        "name",
        "homeroom_teacher",
        "capacity",
    )

    list_filter = (
        "grade",
    )

    search_fields = (
        "name",
        "grade__name",
    )


@admin.register(AcademicYear)
class AcademicYearAdmin(admin.ModelAdmin):

    list_display = (
        "name",
        "start_date",
        "end_date",
        "is_active",
    )

    list_filter = (
        "is_active",
    )

    search_fields = (
        "name",
    )


@admin.register(Semester)
class SemesterAdmin(admin.ModelAdmin):

    list_display = (
        "academic_year",
        "name",
        "start_date",
        "end_date",
        "is_active",
    )

    list_filter = (
        "academic_year",
        "is_active",
    )


# SchoolSetting is intentionally NOT registered.
# Director/Vice Director/document settings are managed from
# the single /settings/ page.

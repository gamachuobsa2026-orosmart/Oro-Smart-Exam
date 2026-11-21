from django.contrib import admin, messages
from django.urls import path
from django.shortcuts import render, redirect
from django.core.exceptions import PermissionDenied

from .models import StudentProfile
from .utils.excel_import import import_students_excel
from .utils.credentials import credentials_excel_response

from school.models import School, ClassRoom


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    change_list_template = (
        "admin/students/studentprofile/change_list.html"
    )

    list_display = (
        "student_id",
        "user",
        "classroom",
        "parent_name",
        "parent_phone",
        "is_active",
        "created_at",
    )

    list_filter = (
        "classroom",
        "is_active",
        "created_at",
    )

    search_fields = (
        "student_id",
        "user__username",
        "user__first_name",
        "user__last_name",
        "parent_name",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    ordering = ("student_id",)

    def get_urls(self):
        urls = super().get_urls()

        custom_urls = [
            path(
                "import-excel/",
                self.admin_site.admin_view(self.import_excel),
                name="student-import-excel",
            ),
        ]

        return custom_urls + urls

    def import_excel(self, request):
        if not (
            request.user.is_superuser
            or request.user.role == "ADMIN"
        ):
            raise PermissionDenied(
                "Only Global Admin can import students here."
            )

        schools = School.objects.filter(
            approval_status="APPROVED"
        ).order_by("school_name")

        selected_school_id = (
            request.POST.get("school_id")
            or request.GET.get("school_id")
        )

        selected_school = None
        classrooms = ClassRoom.objects.none()

        if selected_school_id:
            selected_school = schools.filter(
                pk=selected_school_id
            ).first()

            if selected_school:
                classrooms = ClassRoom.objects.filter(
                    school=selected_school,
                    grade__school=selected_school,
                ).select_related("grade").order_by(
                    "grade__name",
                    "name",
                )

        if request.method == "POST":
            excel_file = request.FILES.get("excel_file")
            classroom_id = request.POST.get("classroom_id")

            if not selected_school:
                self.message_user(
                    request,
                    "Please select an approved school.",
                    level=messages.ERROR,
                )
                return redirect(request.path)

            classroom = classrooms.filter(
                pk=classroom_id
            ).first()

            if not classroom:
                self.message_user(
                    request,
                    "Please select a classroom belonging to this school.",
                    level=messages.ERROR,
                )
                return redirect(
                    f"{request.path}?school_id={selected_school.pk}"
                )

            if not excel_file:
                self.message_user(
                    request,
                    "Please select an Excel file.",
                    level=messages.ERROR,
                )
                return redirect(
                    f"{request.path}?school_id={selected_school.pk}"
                )

            if not excel_file.name.lower().endswith(".xlsx"):
                self.message_user(
                    request,
                    "Only .xlsx files are supported.",
                    level=messages.ERROR,
                )
                return redirect(
                    f"{request.path}?school_id={selected_school.pk}"
                )

            try:
                result = import_students_excel(
                    excel_file,
                    selected_school,
                    classroom,
                )

                records = result["credentials"]

                if records:
                    response = credentials_excel_response(
                        records,
                        filename="student_credentials.xlsx",
                    )
                    response["X-Students-Imported"] = str(len(records))
                    response["X-Students-Skipped"] = str(
                        result["skipped"]
                    )
                    return response

                self.message_user(
                    request,
                    "No students were imported. Check the Excel file.",
                    level=messages.WARNING,
                )

                for error in result["errors"][:10]:
                    self.message_user(
                        request,
                        error,
                        level=messages.WARNING,
                    )

                return redirect(
                    f"{request.path}?school_id={selected_school.pk}"
                )

            except Exception as error:
                self.message_user(
                    request,
                    f"Excel import failed: {error}",
                    level=messages.ERROR,
                )

        return render(
            request,
            "admin/import_excel.html",
            {
                "schools": schools,
                "classrooms": classrooms,
                "selected_school": selected_school,
            },
        )

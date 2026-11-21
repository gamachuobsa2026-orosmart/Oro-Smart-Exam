from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from rest_framework.views import APIView
from rest_framework.response import Response

from .models import (
    Subject,
    School,
    AcademicYear,
    ClassRoom,
    Department,
    Semester,
    Grade,
    SchoolSetting,
)

from .serializers import (
    SchoolSerializer,
    AcademicYearSerializer,
    ClassRoomSerializer,
    SubjectSerializer
)

from accounts.permissions import IsAdmin


# =========================
# SCHOOL LIST + CREATE
# =========================

class SchoolView(APIView):

    permission_classes = [
        IsAdmin
    ]

    def get(self, request):

        schools = School.objects.all()

        serializer = SchoolSerializer(
            schools,
            many=True
        )

        return Response(
            serializer.data
        )


    def post(self, request):

        serializer = SchoolSerializer(
            data=request.data
        )

        if serializer.is_valid():

            serializer.save()

            return Response(
                serializer.data,
                status=201
            )

        return Response(
            serializer.errors,
            status=400
        )



# =========================
# ACADEMIC YEAR
# =========================

class AcademicYearView(APIView):

    permission_classes = [
        IsAdmin
    ]


    def get(self, request):

        years = AcademicYear.objects.all()

        serializer = AcademicYearSerializer(
            years,
            many=True
        )

        return Response(
            serializer.data
        )


    def post(self, request):

        serializer = AcademicYearSerializer(
            data=request.data
        )


        if serializer.is_valid():

            serializer.save()

            return Response(
                serializer.data,
                status=201
            )


        return Response(
            serializer.errors,
            status=400
        )



# =========================
# SECTIONROOM
# =========================

class ClassRoomView(APIView):

    permission_classes = [
        IsAdmin
    ]


    def get(self, request):

        classrooms = ClassRoom.objects.all()

        serializer = ClassRoomSerializer(
            classrooms,
            many=True
        )

        return Response(
            serializer.data
        )


    def post(self, request):

        serializer = ClassRoomSerializer(
            data=request.data
        )


        if serializer.is_valid():

            serializer.save()

            return Response(
                serializer.data,
                status=201
            )


        return Response(
            serializer.errors,
            status=400
        )



# =========================
# SUBJECT
# =========================

class SubjectView(APIView):

    permission_classes = [
        IsAdmin
    ]


    def get(self, request):

        subjects = Subject.objects.all()


        serializer = SubjectSerializer(
            subjects,
            many=True
        )


        return Response(
            serializer.data
        )



    def post(self, request):

        serializer = SubjectSerializer(
            data=request.data
        )


        if serializer.is_valid():

            serializer.save()

            return Response(
                serializer.data,
                status=201
            )


        return Response(
            serializer.errors,
            status=400
        )



# =========================
# SUBJECT HTML PAGE
# =========================

def subjects_page(request):

    subjects = Subject.objects.all()


    return render(
        request,
        "school/subjects.html",
        {
            "subjects": subjects
        }
    )


# ============================================================
# SIMPLE SCHOOL SETTINGS
# ============================================================



@login_required
def simple_school_settings(request):
    """School settings CRUD. Does not modify lesson-plan logic."""
    from django.contrib import messages
    from django.shortcuts import redirect, render, get_object_or_404
    from django.db import IntegrityError, transaction

    from school.models import (
        School, SchoolSetting, Department, Grade,
        ClassRoom, Subject, AcademicYear
    )
    from school.forms import SubjectForm

    from settings_app.models import AcademicSetting
    from settings_app.forms import AcademicSettingForm, AcademicYearForm
    from results.models import ResultFormula

    user = request.user
    role = str(getattr(user, "role", "")).upper()

    if not (user.is_superuser or role == "ADMIN"):
        return simple_school_settings_forbidden(request)

    school = School.objects.first()
    if school is None:
        school = School.objects.create(school_name="My School")

    setting, _ = SchoolSetting.objects.get_or_create(school=school)

    def related_records_exist(obj):
        """Check reverse FK and one-to-one relations before deletion."""
        for relation in obj._meta.related_objects:
            try:
                model = relation.related_model
                field_name = relation.field.name
                if model._base_manager.filter(
                    **{field_name: obj}
                ).exists():
                    return True
            except Exception:
                continue
        return False

    def finish(message, level="success"):
        getattr(messages, level)(request, message)
        return redirect("settings-home")

    if request.method == "POST":
        action = request.POST.get("action", "").strip()

        try:
            # SCHOOL DETAILS AND FILES
            if action == "school":
                school.school_name = request.POST.get(
                    "school_name", school.school_name
                ).strip()
                school.principal = request.POST.get(
                    "director_name", ""
                ).strip()
                school.phone = request.POST.get("phone", "").strip()
                school.email = request.POST.get("email", "").strip()
                school.address = request.POST.get("address", "").strip()

                setting.vda_name = request.POST.get(
                    "vice_director_name", ""
                ).strip()

                logo = request.FILES.get("logo")
                stamp = request.FILES.get("stamp")

                if logo:
                    school.logo = logo
                    school.save()
                    setting.logo.name = school.logo.name

                if stamp:
                    school.stamp = stamp

                school.save()
                setting.save()
                return finish("Odeeffannoon mana barumsaa olkaa'ameera.")

            if action == "document_settings":
                setting.document_header = request.POST.get(
                    "document_header", ""
                ).strip()
                setting.document_subheader = request.POST.get(
                    "document_subheader", ""
                ).strip()
                setting.document_footer = request.POST.get(
                    "document_footer", ""
                ).strip()
                setting.save()
                return finish("Document settings olkaa'ameera.")

            # DEPARTMENT
            if action == "department_add":
                name = request.POST.get("name", "").strip()
                head = request.POST.get("head_name", "").strip()
                if not name:
                    return finish("Maqaa department galchi.", "error")
                Department.objects.create(name=name, head_name=head)
                return finish("Department dabalameera.")

            if action == "department_edit":
                obj = get_object_or_404(
                    Department, pk=request.POST.get("item_id")
                )
                obj.name = request.POST.get("name", obj.name).strip()
                obj.head_name = request.POST.get("head_name", "").strip()
                obj.save()
                return finish("Department sirreeffameera.")

            if action == "department_delete":
                obj = get_object_or_404(
                    Department, pk=request.POST.get("item_id")
                )
                if related_records_exist(obj):
                    return finish(
                        "Department kana irratti galmeen walqabatu jira; hin haqamne.",
                        "error"
                    )
                obj.delete()
                return finish("Department haqameera.")

            # GRADE
            if action == "grade_add":
                name = request.POST.get("name", "").strip()
                if not name.isdigit():
                    return finish("Grade lakkoofsa qofa ta'uu qaba.", "error")
                Grade.objects.create(name=name)
                return finish("Grade dabalameera.")

            if action == "grade_edit":
                obj = get_object_or_404(
                    Grade, pk=request.POST.get("item_id")
                )
                name = request.POST.get("name", "").strip()
                if not name.isdigit():
                    return finish("Grade lakkoofsa qofa ta'uu qaba.", "error")
                obj.name = name
                obj.save()
                return finish("Grade sirreeffameera.")

            if action == "grade_delete":
                obj = get_object_or_404(
                    Grade, pk=request.POST.get("item_id")
                )
                if related_records_exist(obj):
                    return finish(
                        "Grade kana irratti kutaan ykn galmeen jira; hin haqamne.",
                        "error"
                    )
                obj.delete()
                return finish("Grade haqameera.")

            # CLASS / SECTION
            if action == "classroom_add":
                grade_name = request.POST.get("grade", "").strip()
                section = request.POST.get("name", "").strip().upper()

                if not section or len(section) != 1 or not (
                    "A" <= section <= "Z"
                ):
                    return finish("Section qubee A hanga Z ta'uu qaba.", "error")

                grade, _ = Grade.objects.get_or_create(name=grade_name)
                ClassRoom.objects.create(
                    school=school,
                    grade=grade,
                    name=section
                )
                return finish("Section dabalameera.")

            if action == "classroom_edit":
                obj = get_object_or_404(
                    ClassRoom, pk=request.POST.get("item_id")
                )
                grade_name = request.POST.get("grade", "").strip()
                section = request.POST.get("name", "").strip().upper()

                if not section or len(section) != 1 or not (
                    "A" <= section <= "Z"
                ):
                    return finish("Section qubee A hanga Z ta'uu qaba.", "error")

                grade, _ = Grade.objects.get_or_create(name=grade_name)
                obj.grade = grade
                obj.name = section
                obj.save()
                return finish("Section sirreeffameera.")

            if action == "classroom_delete":
                obj = get_object_or_404(
                    ClassRoom, pk=request.POST.get("item_id")
                )
                if related_records_exist(obj):
                    return finish(
                        "Section kana irratti galmeen walqabatu jira; hin haqamne.",
                        "error"
                    )
                obj.delete()
                return finish("Section haqameera.")

            # SUBJECT
            if action in ("subject_add", "subject_edit"):
                if action == "subject_edit":
                    obj = get_object_or_404(
                        Subject, pk=request.POST.get("item_id")
                    )
                    form = SubjectForm(request.POST, instance=obj)
                else:
                    form = SubjectForm(request.POST)

                if form.is_valid():
                    form.save()
                    return finish("Subject olkaa'ameera.")
                for error in form.errors.values():
                    messages.error(request, " ".join(error))
                return redirect("settings-home")

            if action == "subject_delete":
                obj = get_object_or_404(
                    Subject, pk=request.POST.get("item_id")
                )
                if related_records_exist(obj):
                    return finish(
                        "Subject kana irratti galmeen walqabatu jira; hin haqamne.",
                        "error"
                    )
                obj.delete()
                return finish("Subject haqameera.")

            # ACADEMIC YEAR
            if action in ("academic_year_add", "academic_year_edit"):
                if action == "academic_year_edit":
                    obj = get_object_or_404(
                        AcademicYear, pk=request.POST.get("item_id")
                    )
                    form = AcademicYearForm(request.POST, instance=obj)
                else:
                    form = AcademicYearForm(request.POST)

                if form.is_valid():
                    form.save()
                    return finish("Academic year olkaa'ameera.")
                for error in form.errors.values():
                    messages.error(request, " ".join(error))
                return redirect("settings-home")

            if action == "academic_year_delete":
                obj = get_object_or_404(
                    AcademicYear, pk=request.POST.get("item_id")
                )
                if related_records_exist(obj):
                    return finish(
                        "Academic year kana irratti semester ykn galmeen jira; hin haqamne.",
                        "error"
                    )
                obj.delete()
                return finish("Academic year haqameera.")

            # CURRENT ACADEMIC SETTING
            if action == "academic_setting_save":
                form = AcademicSettingForm(request.POST)
                if form.is_valid():
                    form.save()
                    return finish("Academic setting olkaa'ameera.")
                for error in form.errors.values():
                    messages.error(request, " ".join(error))
                return redirect("settings-home")

            if action == "academic_setting_delete":
                obj = get_object_or_404(
                    AcademicSetting, pk=request.POST.get("item_id")
                )
                obj.delete()
                return finish("Academic setting haqameera.")

            # RESULT FORMULA: create or update status formula only
            if action == "formula_save":
                formula = ResultFormula.objects.filter(
                    name="roster_annual"
                ).first()

                status_formula = request.POST.get(
                    "status_formula", ""
                ).strip()

                if not status_formula:
                    return finish(
                        "Status formula duwwaa ta'uu hin danda'u.",
                        "error"
                    )

                if formula is None:
                    formula = ResultFormula(
                        name="roster_annual",
                        total_formula="",
                        pass_mark=50,
                        is_active=True,
                    )

                formula.status_formula = status_formula
                formula.save()
                return finish("Status formula olkaa'ameera.")

            if action == "formula_delete":
                formula = ResultFormula.objects.filter(
                    name="roster_annual"
                ).first()

                if formula is None:
                    return finish(
                        "Formula haqamu hin jiru.",
                        "error"
                    )

                formula.delete()
                return finish("Status formula haqameera.")

            return finish("Action hin beekamne.", "error")

        except IntegrityError:
            return finish(
                "Odeeffannoon kun duraan jira ykn galmee biraa waliin walqabata.",
                "error"
            )
        except Exception as exc:
            messages.error(request, f"Dogoggora: {exc}")
            return redirect("settings-home")

    context = {
        "school": school,
        "school_setting": setting,
        "departments": Department.objects.all().order_by("name"),
        "grades": Grade.objects.all().order_by("name"),
        "classrooms": ClassRoom.objects.filter(
            school=school
        ).select_related("grade").order_by("grade__name", "name"),
        "subjects": Subject.objects.all().order_by("name"),
        "academic_years": AcademicYear.objects.all().order_by("-id"),
        "academic_setting": AcademicSetting.objects.filter(
            is_current=True
        ).select_related("academic_year").first(),
        "academic_settings": AcademicSetting.objects.select_related(
            "academic_year"
        ).all().order_by("-id"),
        "subject_form": SubjectForm(),
        "academic_year_form": AcademicYearForm(),
        "academic_setting_form": AcademicSettingForm(),
        "result_formula": (
            ResultFormula.objects.filter(is_active=True).first()
            or ResultFormula.objects.first()
        ),
    }

    return render(
        request,
        "school/simple_settings.html",
        context
    )



def simple_school_settings_forbidden(request):
    return render(
        request,
        "school/settings_forbidden.html",
        status=403,
    )

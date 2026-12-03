from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.db import IntegrityError, transaction
from django.contrib.auth.decorators import login_required

from school.models import (
    School, SchoolSetting, Department, Grade,
    ClassRoom, Subject, AcademicYear,
)
from settings_app.models import AcademicSetting
from settings_app.forms import (
    SubjectForm, AcademicSettingForm, AcademicYearForm,
)
from results.models import ResultFormula


@login_required(login_url="web-login")
def simple_school_settings(request):
    user = request.user
    role = str(getattr(user, "role", "")).upper()

    is_superadmin = user.is_superuser and role == "SUPERADMIN"
    is_global_admin = role == "ADMIN" or is_superadmin
    is_school_admin = not user.is_superuser and role == "SCHOOL_ADMIN"

    if not (is_global_admin or is_school_admin):
        return render(
            request,
            "school/settings_forbidden.html",
            status=403,
        )

    # School Admin is permanently restricted to their own approved school.
    if is_school_admin:
        if not user.school_id:
            return render(
                request,
                "school/settings_forbidden.html",
                status=403,
            )

        school = School.objects.filter(
            pk=user.school_id,
            approval_status="APPROVED",
        ).first()

        if school is None:
            return render(
                request,
                "school/settings_forbidden.html",
                status=403,
            )

    else:
        approved_schools = School.objects.filter(
            approval_status="APPROVED"
        ).order_by("school_name")

        # Global Admin selects the school to manage.
        if request.method == "POST" and request.POST.get("action") == "select_school":
            selected_id = request.POST.get("school_id")

            selected_school = approved_schools.filter(
                pk=selected_id
            ).first()

            if selected_school is None:
                messages.error(request, "Mana barumsaa APPROVED ta'e filadhu.")
            else:
                request.session["settings_school_id"] = selected_school.pk
                messages.success(
                    request,
                    f"{selected_school.school_name} filatameera."
                )

            return redirect("settings-home")

        selected_id = request.GET.get("school_id")

        if selected_id:
            selected_school = approved_schools.filter(pk=selected_id).first()
            if selected_school:
                request.session["settings_school_id"] = selected_school.pk

        selected_id = request.session.get("settings_school_id")

        school = approved_schools.filter(pk=selected_id).first()

    if school is None:
        return render(
            request,
            "school/simple_settings.html",
            {
                "school": None,
                "schools": approved_schools,
                "is_global_admin": is_global_admin,
                "is_school_admin": is_school_admin,
            },
        )

    setting = SchoolSetting.objects.filter(
        school=school
    ).first()
    if setting is None:
        setting = SchoolSetting(school=school)

    departments = Department.objects.filter(
        school=school
    ).order_by("name")

    grades = Grade.objects.filter(
        school=school
    ).order_by("name")

    classrooms = ClassRoom.objects.filter(
        school=school
    ).select_related("grade").order_by("grade__name", "name")

    subjects = Subject.objects.filter(
        school=school
    ).order_by("name")

    academic_years = AcademicYear.objects.filter(
        school=school
    ).order_by("-id")

    academic_settings = AcademicSetting.objects.filter(
        academic_year__school=school
    ).select_related("academic_year").order_by("-id")

    academic_setting_form = AcademicSettingForm()
    academic_setting_form.fields["academic_year"].queryset = academic_years

    def finish(message, level="success"):
        getattr(messages, level)(request, message)
        return redirect("settings-home")

    def related_records_exist(obj):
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

    if is_global_admin and request.method == "POST":
        if request.POST.get("action") != "select_school":
            return render(
                request,
                "school/settings_forbidden.html",
                status=403,
            )

    if request.method == "POST":
        action = request.POST.get("action", "").strip()

        try:
            with transaction.atomic():

                # SCHOOL DETAILS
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

                    logo = request.FILES.get("logo")
                    stamp = request.FILES.get("stamp")

                    if logo:
                        school.logo = logo

                    if stamp:
                        school.stamp = stamp

                    school.save()

                    setting.vda_name = request.POST.get(
                        "vice_director_name", ""
                    ).strip()

                    if logo and school.logo:
                        setting.logo.name = school.logo.name

                    setting.phone = school.phone
                    setting.email = school.email
                    setting.address = school.address
                    setting.save()

                    return finish("Odeeffannoon mana barumsaa olkaa'ameera.")

                # DOCUMENT SETTINGS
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

                # DEPARTMENTS
                if action == "department_add":
                    name = request.POST.get("name", "").strip()
                    head = request.POST.get("head_name", "").strip()

                    if not name:
                        return finish("Maqaa department galchi.", "error")

                    Department.objects.create(
                        school=school,
                        name=name,
                        head_name=head,
                    )
                    return finish("Department dabalameera.")

                if action == "department_edit":
                    obj = get_object_or_404(
                        Department, pk=request.POST.get("item_id"),
                        school=school,
                    )
                    obj.name = request.POST.get("name", obj.name).strip()
                    obj.head_name = request.POST.get("head_name", "").strip()
                    obj.save()
                    return finish("Department sirreeffameera.")

                if action == "department_delete":
                    obj = get_object_or_404(
                        Department, pk=request.POST.get("item_id"),
                        school=school,
                    )
                    if related_records_exist(obj):
                        return finish(
                            "Department kana irratti galmeen walqabatu jira; hin haqamne.",
                            "error",
                        )
                    obj.delete()
                    return finish("Department haqameera.")

                # GRADES
                if action == "grade_add":
                    name = request.POST.get("name", "").strip()

                    if not name.isdigit():
                        return finish(
                            "Grade lakkoofsa qofa ta'uu qaba.", "error"
                        )

                    Grade.objects.create(school=school, name=name)
                    return finish("Grade dabalameera.")

                if action == "grade_edit":
                    obj = get_object_or_404(
                        Grade, pk=request.POST.get("item_id"),
                        school=school,
                    )
                    name = request.POST.get("name", "").strip()

                    if not name.isdigit():
                        return finish(
                            "Grade lakkoofsa qofa ta'uu qaba.", "error"
                        )

                    obj.name = name
                    obj.save()
                    return finish("Grade sirreeffameera.")

                if action == "grade_delete":
                    obj = get_object_or_404(
                        Grade, pk=request.POST.get("item_id"),
                        school=school,
                    )
                    if related_records_exist(obj):
                        return finish(
                            "Grade kana irratti kutaan ykn galmeen jira; hin haqamne.",
                            "error",
                        )
                    obj.delete()
                    return finish("Grade haqameera.")

                # CLASSROOMS
                if action in ("classroom_add", "classroom_edit"):
                    section = request.POST.get("name", "").strip().upper()
                    grade_id = request.POST.get("grade_id")

                    if not section or len(section) != 1 or not (
                        "A" <= section <= "Z"
                    ):
                        return finish(
                            "Section qubee A hanga Z ta'uu qaba.", "error"
                        )

                    grade = get_object_or_404(
                        Grade, pk=grade_id, school=school
                    )

                    if action == "classroom_add":
                        ClassRoom.objects.create(
                            school=school,
                            grade=grade,
                            name=section,
                        )
                        return finish("Section dabalameera.")

                    obj = get_object_or_404(
                        ClassRoom,
                        pk=request.POST.get("item_id"),
                        school=school,
                    )
                    obj.grade = grade
                    obj.name = section
                    obj.save()
                    return finish("Section sirreeffameera.")

                if action == "classroom_delete":
                    obj = get_object_or_404(
                        ClassRoom,
                        pk=request.POST.get("item_id"),
                        school=school,
                    )
                    if related_records_exist(obj):
                        return finish(
                            "Section kana irratti galmeen walqabatu jira; hin haqamne.",
                            "error",
                        )
                    obj.delete()
                    return finish("Section haqameera.")

                # SUBJECTS
                if action in ("subject_add", "subject_edit"):
                    if action == "subject_edit":
                        obj = get_object_or_404(
                            Subject,
                            pk=request.POST.get("item_id"),
                            school=school,
                        )
                        form = SubjectForm(request.POST, instance=obj)
                    else:
                        form = SubjectForm(request.POST)

                    if form.is_valid():
                        subject = form.save(commit=False)
                        subject.school = school
                        subject.save()
                        return finish("Subject olkaa'ameera.")

                    for errors in form.errors.values():
                        messages.error(request, " ".join(errors))
                    return redirect("settings-home")

                if action == "subject_delete":
                    obj = get_object_or_404(
                        Subject,
                        pk=request.POST.get("item_id"),
                        school=school,
                    )
                    if related_records_exist(obj):
                        return finish(
                            "Subject kana irratti galmeen walqabatu jira; hin haqamne.",
                            "error",
                        )
                    obj.delete()
                    return finish("Subject haqameera.")

                # ACADEMIC YEARS
                if action in ("academic_year_add", "academic_year_edit"):
                    if action == "academic_year_edit":
                        obj = get_object_or_404(
                            AcademicYear,
                            pk=request.POST.get("item_id"),
                            school=school,
                        )
                        form = AcademicYearForm(request.POST, instance=obj)
                    else:
                        form = AcademicYearForm(request.POST)

                    if form.is_valid():
                        year = form.save(commit=False)
                        year.school = school
                        year.save()
                        return finish("Academic year olkaa'ameera.")

                    for errors in form.errors.values():
                        messages.error(request, " ".join(errors))
                    return redirect("settings-home")

                if action == "academic_year_delete":
                    obj = get_object_or_404(
                        AcademicYear,
                        pk=request.POST.get("item_id"),
                        school=school,
                    )
                    if related_records_exist(obj):
                        return finish(
                            "Academic year kana irratti semester ykn galmeen jira; hin haqamne.",
                            "error",
                        )
                    obj.delete()
                    return finish("Academic year haqameera.")

                # CURRENT ACADEMIC SETTING
                if action == "academic_setting_save":
                    form = AcademicSettingForm(request.POST)
                    form.fields["academic_year"].queryset = academic_years

                    if form.is_valid():
                        academic_setting = form.save(commit=False)

                        if academic_setting.academic_year.school_id != school.pk:
                            return finish(
                                "Academic year school kanaa miti.", "error"
                            )

                        academic_setting.save()
                        return finish("Academic setting olkaa'ameera.")

                    for errors in form.errors.values():
                        messages.error(request, " ".join(errors))
                    return redirect("settings-home")

                if action == "academic_setting_delete":
                    obj = get_object_or_404(
                        AcademicSetting,
                        pk=request.POST.get("item_id"),
                        academic_year__school=school,
                    )
                    obj.delete()
                    return finish("Academic setting haqameera.")

                # SCHOOL-SCOPED RESULT STATUS FORMULA
                if action in ("formula_save", "formula_delete"):
                    if not is_school_admin:
                        return finish(
                            "Formula jijjiiruuf hayyama hin qabdu.",
                            "error",
                        )

                    formula = ResultFormula.objects.filter(
                        school=school,
                        name="roster_annual",
                    ).first()

                    if action == "formula_delete":
                        if formula is None:
                            return finish("Formula haqamu hin jiru.", "error")
                        formula.delete()
                        return finish("Status formula haqameera.")

                    status_formula = request.POST.get(
                        "status_formula", ""
                    ).strip()

                    if not status_formula:
                        return finish(
                            "Status formula duwwaa ta'uu hin danda'u.",
                            "error",
                        )

                    if formula is None:
                        formula = ResultFormula(
                            school=school,
                            name="roster_annual",
                            total_formula="",
                            pass_mark=50,
                            is_active=True,
                        )

                    formula.status_formula = status_formula
                    formula.save()
                    return finish("Status formula olkaa'ameera.")

                return finish("Action hin beekamne.", "error")

        except IntegrityError:
            return finish(
                "Odeeffannoon kun duraan jira ykn galmee biraa waliin walqabata.",
                "error",
            )
        except Exception as exc:
            messages.error(request, f"Dogoggora: {exc}")
            return redirect("settings-home")

    result_formula = ResultFormula.objects.filter(
        school=school,
        name="roster_annual",
        is_active=True,
    ).first()

    can_change_formula = is_school_admin

    context = {
        "school": school,
        "school_setting": setting,
        "schools": approved_schools if is_global_admin else [],
        "is_global_admin": is_global_admin,
        "is_school_admin": is_school_admin,
        "departments": departments,
        "grades": grades,
        "classrooms": classrooms,
        "subjects": subjects,
        "academic_years": academic_years,
        "academic_setting": academic_settings.filter(
            is_current=True
        ).first(),
        "academic_settings": academic_settings,
        "subject_form": SubjectForm(),
        "academic_year_form": AcademicYearForm(),
        "academic_setting_form": academic_setting_form,
        "result_formula": result_formula,
        "can_change_formula": can_change_formula,
    }

    return render(
        request,
        "school/simple_settings.html",
        context,
    )

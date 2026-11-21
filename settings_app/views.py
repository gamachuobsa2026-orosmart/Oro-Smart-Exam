from django.shortcuts import (
    render,
    redirect,
    get_object_or_404
)

from school.models import (
    Subject,
    Grade,
    ClassRoom,
    SchoolSetting,
    AcademicYear,
)

from results.models import ResultFormula

from .models import (
    AcademicSetting,
)

from .forms import (
    SubjectForm,
    GradeForm,
    ClassRoomForm,
    SchoolSettingForm,
    AcademicSettingForm,
    AcademicYearForm,
    ResultFormulaForm,
)


def settings_home(request):

    subjects = Subject.objects.all().order_by("name")

    grades = Grade.objects.all().order_by("name")

    classrooms = ClassRoom.objects.all().order_by("name")

    academic_years = AcademicYear.objects.all().order_by("-name")

    school_setting = SchoolSetting.objects.first()

    academic_setting = AcademicSetting.objects.first()

    formula_setting = ResultFormula.objects.filter(
        is_active=True
    ).first()


    if request.method == "POST":

        action = request.POST.get("action")


        # ==========================
        # SUBJECT ADD
        # ==========================
        if action == "subject_add":

            form = SubjectForm(request.POST)

            if form.is_valid():
                form.save()

            return redirect("settings-home")



        # ==========================
        # SUBJECT DELETE
        # ==========================
        elif action == "subject_delete":

            subject = get_object_or_404(
                Subject,
                id=request.POST.get("subject_id")
            )

            subject.delete()

            return redirect("settings-home")



        # ==========================
        # GRADE ADD
        # ==========================
        elif action == "grade_add":

            form = GradeForm(request.POST)

            if form.is_valid():
                form.save()

            return redirect("settings-home")



        # ==========================
        # GRADE DELETE
        # ==========================
        elif action == "grade_delete":

            grade = get_object_or_404(
                Grade,
                id=request.POST.get("grade_id")
            )

            grade.delete()

            return redirect("settings-home")



        # ==========================
        # ACADEMIC YEAR ADD
        # ==========================
        elif action == "academic_year_add":

            form = AcademicYearForm(request.POST)

            if form.is_valid():

                if form.cleaned_data["is_current"]:

                    AcademicYear.objects.update(
                        is_current=False
                    )

                form.save()

            return redirect("settings-home")
        
# ==========================
        # CLASSROOM ADD
        # ==========================
        elif action == "classroom_add":

            form = ClassRoomForm(request.POST)

            if form.is_valid():
                form.save()

            return redirect("settings-home")



        # ==========================
        # CLASSROOM DELETE
        # ==========================
        elif action == "classroom_delete":

            classroom = get_object_or_404(
                ClassRoom,
                id=request.POST.get("classroom_id")
            )

            classroom.delete()

            return redirect("settings-home")



        # ==========================
        # SCHOOL SAVE
        # ==========================
        elif action == "school_save":

            form = SchoolSettingForm(
                request.POST,
                request.FILES,
                instance=school_setting
            )

            if form.is_valid():
                form.save()

            return redirect("settings-home")



        # ==========================
        # ACADEMIC SETTING SAVE
        # ==========================
        elif action == "academic_save":

            form = AcademicSettingForm(
                request.POST,
                instance=academic_setting
            )

            if form.is_valid():

                AcademicSetting.objects.update(
                    is_current=False
                )

                form.save()

            return redirect("settings-home")



        # ==========================
        # RESULT FORMULA SAVE
        # ==========================
        elif action == "formula_save":

            form = ResultFormulaForm(
                request.POST,
                instance=formula_setting
            )

            if form.is_valid():
                form.save()

            return redirect("settings-home")



    context = {

        "subjects": subjects,

        "grades": grades,

        "classrooms": classrooms,

        "academic_years": academic_years,


        "subject_form": SubjectForm(),

        "grade_form": GradeForm(),

        "classroom_form": ClassRoomForm(),

        "academic_year_form": AcademicYearForm(),


        "school_form": SchoolSettingForm(
            instance=school_setting
        ),


        "academic_form": AcademicSettingForm(
            instance=academic_setting
        ),


        "formula_form": ResultFormulaForm(
            instance=formula_setting
        ),

    }


    return render(
        request,
        "settings_app/settings_home.html",
        context
    )

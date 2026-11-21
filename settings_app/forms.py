from django import forms

from school.models import (
    Subject,
    Grade,
    ClassRoom,
    SchoolSetting,
    AcademicYear,
)

from .models import (
    AcademicSetting,
)

from results.models import ResultFormula



# ==========================
# SUBJECT FORM
# ==========================

class SubjectForm(forms.ModelForm):

    class Meta:
        model = Subject
        fields = [
            "name",
            "code",
            "credit",
            "description",
        ]



# ==========================
# GRADE FORM
# ==========================

class GradeForm(forms.ModelForm):

    class Meta:
        model = Grade
        fields = [
            "name",
            "description",
        ]



# ==========================
# CLASSROOM FORM
# ==========================

class ClassRoomForm(forms.ModelForm):

    class Meta:
        model = ClassRoom

        fields = [
            "name",
            "grade",
            "capacity",
            "description",
        ]


# ==========================
# ACADEMIC YEAR FORM
# ==========================

class AcademicYearForm(forms.ModelForm):

    class Meta:
        model = AcademicYear
        fields = [
            "name",
            "start_date",
            "end_date",
            "is_active",
        ]

        widgets = {

            "start_date": forms.DateInput(
                attrs={
                    "type": "date"
                }
            ),

            "end_date": forms.DateInput(
                attrs={
                    "type": "date"
                }
            ),

        }



# ==========================
# ACADEMIC SETTING FORM
# ==========================

class AcademicSettingForm(forms.ModelForm):

    class Meta:
        model = AcademicSetting

        fields = [
            "academic_year",
            "semester",
            "is_current",
        ]



# ==========================
# SCHOOL FORM
# ==========================

class SchoolSettingForm(forms.ModelForm):

    class Meta:
        model = SchoolSetting

        fields = "__all__"



# ==========================
# RESULT FORMULA FORM
# ==========================

class ResultFormulaForm(forms.ModelForm):
    class Meta:
        model = ResultFormula
        fields = [
            "name",
            "total_formula",
            "status_formula",
            "pass_mark",
            "is_active",
        ]

from django import forms

from school.models import (
    AcademicYear,
    Grade,
    ClassRoom,
    Subject,
   
)

from .models import MarkList

from exams.models import AssessmentType

class SelectionForm(forms.Form):

    academic_year = forms.ModelChoiceField(
        queryset=AcademicYear.objects.all(),
        label="Academic Year"
    )


    grade = forms.ModelChoiceField(
        queryset=Grade.objects.all(),
        label="Grade"
    )


    classroom = forms.ModelChoiceField(
        queryset=ClassRoom.objects.all(),
        label="Section"
    )


    subject = forms.ModelChoiceField(
        queryset=Subject.objects.all(),
        label="Subject"
    )


    semester = forms.ChoiceField(
        choices=[
            ("I", "Semester I"),
            ("II", "Semester II"),
        ],
        label="Semester"
    )


    assessment = forms.ModelChoiceField(
        queryset=AssessmentType.objects.filter(
            is_active=True
        ),
        label="Assessment"
    )


    action = forms.ChoiceField(
        choices=[
            ("marklist", "Enter Marks"),
            ("roster", "Roster"),
            ("reportcard", "Report Card"),
        ],
        widget=forms.Select(),
        label="Action"
    )


class MarkListForm(forms.ModelForm):

    class Meta:
        model = MarkList

        fields = [
            "test1",
            "test2",
            "quiz",
            "assignment1",
            "assignment2",
            "mid",
            "final",
        ]


        widgets = {

            "test1": forms.NumberInput(
                attrs={
                    "class":"mark-input",
                    "min":0,
                }
            ),

            "test2": forms.NumberInput(
                attrs={
                    "class":"mark-input",
                    "min":0,
                }
            ),

            "quiz": forms.NumberInput(
                attrs={
                    "class":"mark-input",
                    "min":0,
                }
            ),

            "assignment1": forms.NumberInput(
                attrs={
                    "class":"mark-input",
                    "min":0,
                }
            ),

            "assignment2": forms.NumberInput(
                attrs={
                    "class":"mark-input",
                    "min":0,
                }
            ),

            "mid": forms.NumberInput(
                attrs={
                    "class":"mark-input",
                    "min":0,
                }
            ),

            "final": forms.NumberInput(
                attrs={
                    "class":"mark-input",
                    "min":0,
                }
            ),
        }

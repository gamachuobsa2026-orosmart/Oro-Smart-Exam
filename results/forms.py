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
        queryset=AcademicYear.objects.none(),
        label="Academic Year"
    )

    grade = forms.ModelChoiceField(
        queryset=Grade.objects.none(),
        label="Grade"
    )

    classroom = forms.ModelChoiceField(
        queryset=ClassRoom.objects.none(),
        label="Section"
    )

    subject = forms.ModelChoiceField(
        queryset=Subject.objects.none(),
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
        queryset=AssessmentType.objects.filter(is_active=True),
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

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)

        from school.models import School
        from teachers.models import TeacherAssignment

        self.user = user
        self.teacher = None

        if not user or not user.is_authenticated or not user.is_active:
            return

        role = getattr(user, "role", None)

        if role == "ADMIN" and user.is_superuser:
            schools = School.objects.filter(
                approval_status="APPROVED"
            )

        elif role == "SCHOOL_ADMIN" and not user.is_superuser:
            schools = School.objects.filter(
                pk=user.school_id,
                approval_status="APPROVED"
            )

        elif role == "TEACHER" and not user.is_superuser:
            self.teacher = getattr(user, "teacher_profile", None)

            if (
                self.teacher is None
                or not self.teacher.is_active
                or not self.teacher.school_id
            ):
                return

            schools = School.objects.filter(
                pk=self.teacher.school_id,
                approval_status="APPROVED"
            )

        else:
            return

        if not schools.exists():
            return

        self.fields["academic_year"].queryset = (
            AcademicYear.objects.filter(school__in=schools)
        )
        self.fields["grade"].queryset = (
            Grade.objects.filter(school__in=schools)
        )
        self.fields["classroom"].queryset = (
            ClassRoom.objects.filter(
                school__in=schools,
                grade__school__in=schools
            )
        )
        self.fields["subject"].queryset = (
            Subject.objects.filter(school__in=schools)
        )

        if role == "TEACHER":
            assignments = TeacherAssignment.objects.filter(
                teacher=self.teacher,
                is_active=True,
                classroom__school__in=schools,
                subject__school__in=schools,
            )

            self.fields["classroom"].queryset = (
                self.fields["classroom"].queryset.filter(
                    pk__in=assignments.values_list(
                        "classroom_id", flat=True
                    )
                )
            )

            self.fields["subject"].queryset = (
                self.fields["subject"].queryset.filter(
                    pk__in=assignments.values_list(
                        "subject_id", flat=True
                    )
                )
            )

    def clean(self):
        cleaned_data = super().clean()

        year = cleaned_data.get("academic_year")
        grade = cleaned_data.get("grade")
        classroom = cleaned_data.get("classroom")
        subject = cleaned_data.get("subject")

        if not all([year, grade, classroom, subject]):
            return cleaned_data

        school_id = classroom.school_id

        if not school_id:
            raise forms.ValidationError(
                "The selected classroom has no school assigned."
            )

        if not (
            year.school_id == school_id
            and grade.school_id == school_id
            and subject.school_id == school_id
            and classroom.grade_id == grade.id
        ):
            raise forms.ValidationError(
                "Academic year, grade, classroom and subject "
                "must belong to the same school and grade."
            )

        if getattr(self.user, "role", None) == "TEACHER":
            from teachers.models import TeacherAssignment

            assigned = TeacherAssignment.objects.filter(
                teacher=self.teacher,
                classroom=classroom,
                subject=subject,
                is_active=True,
            ).exists()

            if not assigned:
                raise forms.ValidationError(
                    "You are not assigned to this classroom and subject."
                )

        return cleaned_data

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

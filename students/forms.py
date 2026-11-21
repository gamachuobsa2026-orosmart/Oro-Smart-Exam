from django import forms
from django.contrib.auth import get_user_model

from .models import StudentProfile
from school.models import ClassRoom

User = get_user_model()


class UserForm(forms.ModelForm):
    class Meta:
        model = User
        fields = [
            "first_name",
            "last_name",
            "username",
            "email",
        ]


class StudentProfileForm(forms.ModelForm):
    class Meta:
        model = StudentProfile
        fields = [
            "student_id",
            "classroom",
            "photo",
            "parent_name",
            "parent_phone",
            "parent_email",
            "emergency_contact",
            "address",
            "date_of_birth",
            "gender",
            "blood_group",
            "remark",
            "is_active",
        ]
        widgets = {
            "date_of_birth": forms.DateInput(
                attrs={"type": "date"}
            ),
        }

    def __init__(self, *args, school=None, **kwargs):
        super().__init__(*args, **kwargs)

        if school is None:
            self.fields["classroom"].queryset = (
                ClassRoom.objects.none()
            )
        else:
            self.fields["classroom"].queryset = (
                ClassRoom.objects.filter(
                    school=school,
                    grade__school=school,
                )
                .select_related("grade")
                .order_by("grade__name", "name")
            )

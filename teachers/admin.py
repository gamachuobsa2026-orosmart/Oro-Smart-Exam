
from django import forms
from django.contrib import admin
from django.contrib.auth import get_user_model

from .models import Teacher, TeacherAssignment
from school.models import Subject, ClassRoom

User = get_user_model()


class TeacherAdminForm(forms.ModelForm):

    username = forms.CharField(label="Username")
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput,
        required=False,
    )
    first_name = forms.CharField(label="First name", required=False)
    last_name = forms.CharField(label="Last name", required=False)
    email = forms.EmailField(label="Email", required=False)

    subjects = forms.ModelMultipleChoiceField(
        queryset=Subject.objects.all(),
        required=False,
        label="Subjects",
    )

    classrooms = forms.ModelMultipleChoiceField(
        queryset=ClassRoom.objects.all(),
        required=False,
        label="Classes / Sections",
    )

    class Meta:
        model = Teacher
        fields = [
            "username",
            "password",
            "first_name",
            "last_name",
            "email",
            "employee_id",
            "department",
            "subjects",
            "classrooms",
            "phone",
            "qualification",
            "experience_years",
            "is_active",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.instance and self.instance.pk:
            u = self.instance.user
            self.fields["username"].initial = u.username
            self.fields["first_name"].initial = u.first_name
            self.fields["last_name"].initial = u.last_name
            self.fields["email"].initial = u.email

            self.fields["subjects"].initial = self.instance.subjects.all()
            self.fields["classrooms"].initial = self.instance.classrooms.all()

    def clean_username(self):
        username = self.cleaned_data["username"]

        qs = User.objects.filter(username=username)

        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.user_id)

        if qs.exists():
            raise forms.ValidationError(
                "Username kun duraan jira."
            )

        return username

    def save(self, commit=True):
        teacher = super().save(commit=False)

        data = self.cleaned_data

        if teacher.pk:
            user = teacher.user

            user.username = data["username"]
            user.first_name = data.get("first_name", "")
            user.last_name = data.get("last_name", "")
            user.email = data.get("email", "")
            user.role = "TEACHER"

            if data.get("password"):
                user.set_password(data["password"])

            user.save()

        else:
            user = User.objects.create_user(
                username=data["username"],
                password=data.get("password") or "teacher123",
                first_name=data.get("first_name", ""),
                last_name=data.get("last_name", ""),
                email=data.get("email", ""),
                role="TEACHER",
            )

            teacher.user = user

        if commit:
            teacher.save()
            self.save_m2m()

        return teacher


@admin.register(Teacher)
class TeacherAdmin(admin.ModelAdmin):

    form = TeacherAdminForm

    list_display = (
        "user",
        "employee_id",
        "department",
        "is_active",
    )

    list_filter = (
        "department",
        "is_active",
    )

    search_fields = (
        "user__username",
        "user__first_name",
        "user__last_name",
        "employee_id",
    )

    fieldsets = (
        (
            "1. Login Account",
            {
                "fields": (
                    "username",
                    "password",
                )
            },
        ),
        (
            "2. Teacher Information",
            {
                "fields": (
                    "first_name",
                    "last_name",
                    "email",
                    "employee_id",
                    "department",
                    "phone",
                    "qualification",
                    "experience_years",
                    "is_active",
                )
            },
        ),
        (
            "3. Teaching Assignment",
            {
                "fields": (
                    "subjects",
                    "classrooms",
                ),
                "description": (
                    "Subject fi Class/Section filadhu. "
                    "Teacher Assignment ofumaan uumama."
                ),
            },
        ),
    )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)

        teacher = form.instance
        subjects = teacher.subjects.all()
        classrooms = teacher.classrooms.all()

        # Create one assignment for every selected
        # subject/class combination.
        for subject in subjects:
            for classroom in classrooms:
                TeacherAssignment.objects.get_or_create(
                    teacher=teacher,
                    subject=subject,
                    classroom=classroom,
                    defaults={"is_active": True},
                )


# Assignment is managed INSIDE Teacher.
# Do not show it as a second confusing admin menu.
try:
    admin.site.unregister(TeacherAssignment)
except admin.sites.NotRegistered:
    pass

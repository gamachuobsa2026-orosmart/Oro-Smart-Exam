from django import forms
from django.contrib.auth import get_user_model

from .models import Teacher
from school.models import Subject, ClassRoom


User = get_user_model()


class TeacherCreateForm(forms.Form):

    # User information
    username = forms.CharField(
        max_length=150,
        label="Username"
    )

    password = forms.CharField(
        widget=forms.PasswordInput,
        label="Password"
    )

    first_name = forms.CharField(
        max_length=150,
        label="First Name"
    )

    last_name = forms.CharField(
        max_length=150,
        label="Last Name"
    )

    email = forms.EmailField(
        required=False,
        label="Email"
    )


    # Teacher information
    employee_id = forms.CharField(
        max_length=50,
        label="Employee ID"
    )


    phone = forms.CharField(
        max_length=30,
        required=False,
        label="Phone"
    )


    qualification = forms.CharField(
        max_length=200,
        required=False,
        label="Qualification"
    )


    experience_years = forms.IntegerField(
        min_value=0,
        initial=0,
        label="Experience Years"
    )


    subjects = forms.ModelMultipleChoiceField(
        queryset=Subject.objects.all(),
        required=False,
        widget=forms.SelectMultiple,
        label="Subjects"
    )


    classrooms = forms.ModelMultipleChoiceField(
        queryset=ClassRoom.objects.all(),
        required=False,
        widget=forms.SelectMultiple,
        label="Classrooms"
    )


    def clean_username(self):

        username = self.cleaned_data["username"]

        if User.objects.filter(
            username=username
        ).exists():

            raise forms.ValidationError(
                "Username already exists"
            )

        return username



    def save(self):

        data = self.cleaned_data


        user = User.objects.create_user(

            username=data["username"],

            password=data["password"],

            first_name=data["first_name"],

            last_name=data["last_name"],

            email=data["email"],

            role="TEACHER"

        )


        teacher = Teacher.objects.create(

            user=user,

            employee_id=data["employee_id"],

            phone=data["phone"],

            qualification=data["qualification"],

            experience_years=data["experience_years"]

        )


        teacher.subjects.set(
            data["subjects"]
        )


        teacher.classrooms.set(
            data["classrooms"]
        )


        return teacher

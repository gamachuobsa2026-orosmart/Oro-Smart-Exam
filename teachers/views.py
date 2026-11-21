from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated


from .models import Teacher

from .serializers import TeacherSerializer


from accounts.permissions import (
    IsAdmin,
    IsTeacher
)

from django.shortcuts import render

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from accounts.decorators import admin_required

from django.contrib.auth import get_user_model

User = get_user_model()

from django.shortcuts import render, redirect, get_object_or_404


# =========================
# TEACHER PROFILE
# =========================

class TeacherProfileView(APIView):


    permission_classes = [

        IsTeacher

    ]


    def get(self, request):

        try:

            teacher = Teacher.objects.get(

                user=request.user

            )


            serializer = TeacherSerializer(

                teacher

            )


            return Response(

                serializer.data

            )


        except Teacher.DoesNotExist:


            return Response(

                {
                    "message":
                    "Teacher profile not found"
                },

                status=404

            )





# =========================
# ADMIN VIEW ALL TEACHERS
# =========================

class TeacherListView(APIView):


    permission_classes = [

        IsAdmin

    ]


    def get(self, request):

        teachers = Teacher.objects.all()


        serializer = TeacherSerializer(

            teachers,

            many=True

        )


        return Response(

            serializer.data

        )





# =========================
# ADMIN CREATE TEACHER PROFILE
# =========================

class CreateTeacherView(APIView):


    permission_classes = [

        IsAdmin

    ]


    def post(self, request):

        serializer = TeacherSerializer(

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
# TEACHER DASHBOARD INFO
# =========================

class TeacherDashboardView(APIView):


    permission_classes = [

        IsTeacher

    ]


    def get(self, request):

        return Response(

            {

                "message":
                "Teacher Dashboard",

                "features":[

                    "Create Exam",

                    "Manage Questions",

                    "View Students",

                    "View Results",

                    "Manage Lesson Plans"

                ]

            }

        )


@admin_required
def teachers_page(request):
    teachers = Teacher.objects.all()

    return render(
        request,
        "teachers/teachers.html",
        {
            "teachers": teachers
        }
    )

@admin_required
def create_teacher_page(request):

    if request.method == "POST":

        username = request.POST.get("username")
        first_name = request.POST.get("first_name")
        last_name = request.POST.get("last_name")
        password = request.POST.get("password")
        employee_id = request.POST.get("employee_id")
        phone = request.POST.get("phone")
        qualification = request.POST.get("qualification")
        experience_years = request.POST.get("experience_years")
       
        if User.objects.filter(username=username).exists():
            messages.error(
                request,
                "Username already exists. Choose another username."
            )
            return redirect("teacher-create")
        user = User.objects.create_user(
            username=username,
            first_name=first_name,
            last_name=last_name,
            password=password,
            role="TEACHER"
        )

        teacher = Teacher.objects.create(
            user=user,
            employee_id=employee_id,
            phone=phone,
            qualification=qualification,
            experience_years=experience_years
        )

        messages.success(
            request,
            "Teacher created successfully"
        )

        return redirect("teachers-page")


    return render(
        request,
        "teachers/create_teacher.html"
    )

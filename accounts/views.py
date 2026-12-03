from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated


from .models import User

from .serializers import (
    UserSerializer,
    RegisterSerializer
)


from .permissions import (
    IsAdmin,
    IsTeacher,
    IsStudent
)

from django.contrib.auth.decorators import login_required
from django.contrib.auth import authenticate
from rest_framework_simplejwt.tokens import RefreshToken
from django.contrib.auth import logout
from django.shortcuts import redirect, render

from django.contrib.auth import authenticate, login
from django.contrib import messages
from django.views.decorators.http import require_POST

# =========================
# USER REGISTER
# =========================

class RegisterView(APIView):
    """
    Public API registration is disabled.
    New accounts must use the approval application workflow.
    """

    def post(self, request):
        return Response(
            {
                "detail": (
                    "Direct registration is disabled. "
                    "Submit a registration application for approval."
                )
            },
            status=403,
        )


# =========================
# USER PROFILE
# =========================

class ProfileView(APIView):


    permission_classes = [
        IsAuthenticated
    ]


    def get(self, request):

        return Response(

            UserSerializer(
                request.user
            ).data

        )




    def put(self, request):

        serializer = UserSerializer(

            request.user,

            data=request.data,

            partial=True

        )


        if serializer.is_valid():

            serializer.save()


            return Response(

                serializer.data

            )


        return Response(

            serializer.errors,

            status=400

        )





# =========================
# ADMIN DASHBOARD
# =========================

class AdminDashboardView(APIView):


    permission_classes = [

        IsAdmin

    ]


    def get(self, request):

        return Response({

            "role": "ADMIN",

            "message":
            "Welcome to Admin Dashboard",

            "permissions": [

                "Manage Users",

                "Manage Teachers",

                "Manage Students",

                "Manage Exams",

                "View Reports",

                "System Settings"

            ]

        })





# =========================
# TEACHER DASHBOARD
# =========================

class TeacherDashboardView(APIView):


    permission_classes = [

        IsTeacher

    ]


    def get(self, request):

        return Response({

            "role": "TEACHER",

            "message":
            "Welcome to Teacher Dashboard",

            "permissions": [

                "Create Exam",

                "Create Questions",

                "Publish Exam",

                "Mark Students",

                "View Results",

                "Lesson Plan",

                "CPD Management"

            ]

        })





# =========================
# STUDENT DASHBOARD
# =========================

class StudentDashboardView(APIView):


    permission_classes = [

        IsStudent

    ]


    def get(self, request):

        return Response({

            "role": "STUDENT",

            "message":
            "Welcome to Student Dashboard",

            "permissions": [

                "View Profile",

                "View Exams",

                "Take Exam",

                "Save Answer",

                "Submit Exam",

                "View Result",

                "Download Certificate"

            ]

        })



@login_required
def profile_page(request):

    return render(
        request,
        "accounts/profile.html",
        {
            "user": request.user
        }
    )



def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard-home")

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")

        user = authenticate(
            request,
            username=username,
            password=password
        )

        if user is not None:
            if not user.is_active:
                messages.error(
                    request,
                    "Your account is inactive."
                )
                return redirect("web-login")

            login(request, user)

            # ROLE-BASED REDIRECT
            if user.role == "ADMIN":
                return redirect("dashboard-home")

            elif user.role == "TEACHER":
                return redirect("dashboard-home")

            elif user.role == "STUDENT":
                return redirect("dashboard-home")

            return redirect("dashboard-home")

        messages.error(
            request,
            "Username or password is incorrect."
        )

    return render(
        request,
        "accounts/login.html"
    )
@login_required
@require_POST
def logout_view(request):
    logout(request)
    return redirect("web-login")

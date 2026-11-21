from django.conf import settings
from django.conf.urls.static import static

from django.contrib import admin
from school.scoped_settings import simple_school_settings
from django.urls import include, path


from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
)


urlpatterns = [

    # ==========================
    # ADMIN
    # ==========================
    path(
        "admin/",
        admin.site.urls
    ),


    # ==========================
    # JWT AUTH API
    # ==========================
    path(
        "api/token/",
        TokenObtainPairView.as_view(),
        name="token"
    ),

    path(
        "api/token/refresh/",
        TokenRefreshView.as_view(),
        name="token-refresh"
    ),


    # ==========================
    # AUTH
    # ==========================
    path(
        "accounts/",
        include("accounts.urls")
    ),
    path(
        "accounts/",
        include(("django.contrib.auth.urls", "django_auth"), namespace="django_auth")
    ),



    # ==========================
    # API ROUTES
    # ==========================

    path(
        "api/accounts/",
        include(("accounts.urls", "accounts_api"), namespace="accounts_api")
    ),


    path(
        "api/teachers/",
        include("teachers.urls")
    ),

    path(
        "api/students/",
        include("students.urls")
    ),

    path(
        "api/school/",
        include("school.urls")
    ),

    path(
        "api/exams/",
        include("exams.urls")
    ),

    path(
        "api/reports/",
        include("reports.urls")
    ),

    path(
        "api/professional/",
        include("professional.urls")
    ),

    path(
        "api/dashboard/",
        include("dashboard.urls")
    ),

    path(
        "api/cpd/",
        include("cpd.urls")
    ),
    path(
        "cpd/",
        include("cpd.urls")
    ),

    path(
        "api/attendance/",
        include("attendance.urls")
    ),

    path(
        "api/assistant/",
        include("assistant.urls")
    ),
    path("assistant/", include("assistant.urls")),



    # ==========================
    # WEB DASHBOARD
    # ==========================

    path(
        "dashboard/",
        include("dashboard.urls")
    ),



    # ==========================
    # RESULTS WEB
    # ==========================

    path(
        "official-marklist/",
        include("results.urls")
    ),



    # ==========================
    # STUDENTS WEB
    # ==========================

    path(
        "students/",
        include("students.web_urls")
    ),



    # ==========================
    # SCHOOL WEB
    # ==========================

    path(
        "school/",
        include("school.web_urls")
    ),



    # ==========================
    # TEACHERS WEB
    # ==========================

    path(
       "teachers/",
       include("teachers.web_urls")
    ),



    # ==========================
    # EXAMS WEB
    # ==========================

    path(
        "exams/",
        include("exams.urls")
    ),
    # ==========================
    # PROFESSIONAL WEB
    # ==========================

    path(
        "professional/",
        include("professional.web_urls")
    ),
    # ==========================
    # ATTENDANCE WEB
    # ==========================

    path(
        "attendance/",
        include("attendance.web_urls")
    ),



    # ==========================
    # SETTINGS
    # ==========================

    # ======================================================
    # ONE SCHOOL SETTINGS PAGE
    # Grade + Section + Department + Head + Director +
    # Vice Director + School information
    # ======================================================
    path(
        "settings/",
        simple_school_settings,
        name="settings-home",
    ),

]



# ==========================
# MEDIA
# ==========================

if settings.DEBUG:

    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT
    )

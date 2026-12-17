import os
import dj_database_url
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


# ==========================
# SECURITY
# ==========================

DEBUG = os.environ.get("DEBUG", "False").lower() in ("true", "1", "yes")

SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "local-development-only-change-before-deployment"
    else:
        raise RuntimeError("SECRET_KEY environment variable is required in production.")

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        "ALLOWED_HOSTS",
        "localhost,127.0.0.1,.onrender.com"
    ).split(",")
    if host.strip()
]

# Always allow the production EthioDeploy domains.
for host in (
    "oro-smart-exam-deploy.ethiodeploy.app",
    "oro-smart-exam.ethiodeploy.app",
    "oro-smart-exam.ethiodeploy.xyz",
):
    if host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(host)


# ==========================
# INSTALLED APPS
# ==========================

INSTALLED_APPS = [

    # Django
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",


    # Third party
    "rest_framework",
    "corsheaders",


    # Local apps
    "accounts",
    "students",
    "teachers",
    "school",
    "exams",
    "results.apps.ResultsConfig",
    "reports",
    "dashboard",
    "professional",
    "cpd",
    "attendance",
    "assistant",
    "settings_app",

]


# ==========================
# MIDDLEWARE
# ==========================

MIDDLEWARE = [

    "corsheaders.middleware.CorsMiddleware",

    "django.middleware.security.SecurityMiddleware",

    "whitenoise.middleware.WhiteNoiseMiddleware",

    "django.contrib.sessions.middleware.SessionMiddleware",

    "django.middleware.common.CommonMiddleware",

    "django.middleware.csrf.CsrfViewMiddleware",

    "django.contrib.auth.middleware.AuthenticationMiddleware",

    "django.contrib.messages.middleware.MessageMiddleware",

    "django.middleware.clickjacking.XFrameOptionsMiddleware",

]


ROOT_URLCONF = "config.urls"


# ==========================
# TEMPLATES
# ==========================

TEMPLATES = [

    {

        "BACKEND":
        "django.template.backends.django.DjangoTemplates",

        "DIRS": [
            BASE_DIR / "templates"
        ],

        "APP_DIRS": True,

        "OPTIONS": {

            "context_processors": [

                "django.template.context_processors.request",

                "django.contrib.auth.context_processors.auth",

                "django.contrib.messages.context_processors.messages",

            ],

        },

    },

]


WSGI_APPLICATION = "config.wsgi.application"

ASGI_APPLICATION = "config.asgi.application"



# ==========================
# DATABASE
# ==========================

DATABASE_URL = os.environ.get("DATABASE_URL")

# Production deployment: PostgreSQL URL is mandatory when enabled.
REQUIRE_DATABASE_URL = os.environ.get(
    "REQUIRE_DATABASE_URL", "False"
).lower() in ("true", "1", "yes")

if REQUIRE_DATABASE_URL and not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL is required for production deployment."
    )

if DATABASE_URL:
    DATABASES = {
        "default": dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=600,
            ssl_require=False,
        )
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "database.sqlite3",
        }
    }


# ==========================
# PASSWORD
# ==========================

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]



# ==========================
# LANGUAGE
# ==========================

LANGUAGE_CODE = "en-us"

TIME_ZONE = "Africa/Addis_Ababa"

USE_I18N = True

USE_TZ = True



# ==========================
# STATIC
# ==========================

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

STATICFILES_DIRS = [
    BASE_DIR / "static",
]

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}



# ==========================
# MEDIA
# ==========================

MEDIA_URL = "/media/"

MEDIA_ROOT = Path(
    os.environ.get("MEDIA_ROOT", str(BASE_DIR / "media"))
)
# ==========================
# DEFAULT MODEL
# ==========================

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"



# ==========================
# CUSTOM USER
# ==========================

AUTH_USER_MODEL = "accounts.User"



# ==========================
# REST FRAMEWORK
# ==========================

REST_FRAMEWORK = {

    "DEFAULT_AUTHENTICATION_CLASSES": (

        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",

    ),

}



# ==========================
# CORS
# ==========================

CORS_ALLOW_ALL_ORIGINS = False

CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]



# ==========================
# CSRF
# ==========================

CSRF_TRUSTED_ORIGINS = [
    "https://*.github.dev",
    "http://127.0.0.1:8000",
    "http://localhost:8000",
] + [
    origin.strip()
    for origin in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_SECURE = not DEBUG
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = not DEBUG
SECURE_REDIRECT_EXEMPT = [r"^healthz$"]



# ==========================
# LOGIN
# ==========================

LOGIN_URL = "/accounts/login/"

LOGIN_REDIRECT_URL = "/dashboard/"
LOGOUT_REDIRECT_URL = "/accounts/login/"

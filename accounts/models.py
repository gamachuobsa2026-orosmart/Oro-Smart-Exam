from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models



class User(AbstractUser):

    school = models.ForeignKey(
        "school.School", on_delete=models.PROTECT,
        null=True, blank=True, related_name="users",
    )


    ROLE_CHOICES = (
        ("SUPERADMIN", "Super Admin"),
        ("ADMIN", "Admin"),
        ("SCHOOL_ADMIN", "School Admin"),
        ("TEACHER", "Teacher"),
        ("STUDENT", "Student"),
    )


    role = models.CharField(

        max_length=20,

        choices=ROLE_CHOICES,

        default="STUDENT"

    )


    phone = models.CharField(

        max_length=20,

        blank=True,

        null=True

    )


    profile_image = models.ImageField(

        upload_to="profiles/",

        blank=True,

        null=True

    )


    school_name = models.CharField(

        max_length=200,

        blank=True,

        null=True

    )


    address = models.CharField(

        max_length=255,

        blank=True,

        null=True

    )


    date_of_birth = models.DateField(

        blank=True,

        null=True

    )


    is_verified = models.BooleanField(

        default=False

    )


    created_at = models.DateTimeField(

        auto_now_add=True

    )


    updated_at = models.DateTimeField(

        auto_now=True

    )


    def is_admin(self):
        return self.role == "ADMIN"

    def is_superadmin(self):
        return self.is_superuser and self.role == "SUPERADMIN"



    def is_teacher(self):

        return self.role == "TEACHER"



    def is_student(self):

        return self.role == "STUDENT"



    def __str__(self):

        return f"{self.username} - {self.role}"


class RegistrationApplication(models.Model):
    ROLE_CHOICES = (
        ("SCHOOL_ADMIN", "School Admin"),
        ("TEACHER", "Teacher"),
        ("STUDENT", "Student"),
    )

    STATUS_CHOICES = (
        ("PENDING", "Pending"),
        ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
    )

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="registration_application",
    )

    role = models.CharField(max_length=20, choices=ROLE_CHOICES)

    school = models.ForeignKey(
        "school.School",
        on_delete=models.PROTECT,
        related_name="registration_applications",
        null=True,
        blank=True,
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PENDING",
    )

    application_data = models.JSONField(default=dict, blank=True)
    rejection_reason = models.TextField(blank=True, default="")

    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_registration_applications",
    )

    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.username} - {self.role} - {self.status}"

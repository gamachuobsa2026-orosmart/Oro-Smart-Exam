from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import RegistrationApplication
from school.models import School


User = get_user_model()


@override_settings(
    SECURE_SSL_REDIRECT=False,
    AUTH_PASSWORD_VALIDATORS=[],
)
class RegistrationViewTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.school = School.objects.create(
            school_name="Registration Test School",
            approval_status="APPROVED",
        )

    def valid_account_data(self, username, email):
        return {
            "username": username,
            "email": email,
            "password": "StrongPass!9382",
            "confirm_password": "StrongPass!9382",
            "first_name": "Test",
            "last_name": "User",
            "phone": "0912345678",
        }

    def test_school_admin_registration_creates_pending_application(self):
        data = self.valid_account_data(
            "schooladmin_new", "schooladmin@example.com"
        )
        data.update({
            "school_name": "New Registration School",
            "school_phone": "0911111111",
        })

        response = self.client.post(
            reverse("register-school-admin"), data
        )

        self.assertRedirects(response, reverse("web-login"))

        user = User.objects.get(username="schooladmin_new")
        application = RegistrationApplication.objects.get(user=user)

        self.assertEqual(user.role, "SCHOOL_ADMIN")
        self.assertFalse(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(application.status, "PENDING")
        self.assertEqual(application.school.approval_status, "PENDING")

    def test_teacher_registration_creates_pending_application(self):
        data = self.valid_account_data(
            "teacher_new", "teacher_new@example.com"
        )
        data.update({
            "school": str(self.school.pk),
            "qualification": "BSc",
            "experience_years": "5",
        })

        response = self.client.post(
            reverse("register-teacher"), data
        )

        self.assertRedirects(response, reverse("web-login"))

        user = User.objects.get(username="teacher_new")
        application = RegistrationApplication.objects.get(user=user)

        self.assertEqual(user.role, "TEACHER")
        self.assertFalse(user.is_active)
        self.assertEqual(application.status, "PENDING")
        self.assertEqual(application.school, self.school)
        self.assertEqual(
            application.application_data["experience_years"], 5
        )

    def test_student_registration_creates_pending_application(self):
        data = self.valid_account_data(
            "student_new", "student_new@example.com"
        )
        data.update({
            "school": str(self.school.pk),
            "date_of_birth": "2010-05-12",
            "gender": "Male",
            "parent_name": "Parent Test",
            "parent_phone": "0912345678",
        })

        response = self.client.post(
            reverse("register-student"), data
        )

        self.assertRedirects(response, reverse("web-login"))

        user = User.objects.get(username="student_new")
        application = RegistrationApplication.objects.get(user=user)

        self.assertEqual(user.role, "STUDENT")
        self.assertFalse(user.is_active)
        self.assertEqual(application.status, "PENDING")
        self.assertEqual(application.school, self.school)
        self.assertEqual(
            application.application_data["date_of_birth"], "2010-05-12"
        )

    def test_invalid_email_is_rejected(self):
        data = self.valid_account_data(
            "invalid_email_user", "not-an-email"
        )
        data["school"] = str(self.school.pk)

        response = self.client.post(
            reverse("register-student"), data
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            User.objects.filter(username="invalid_email_user").exists()
        )

    def test_password_mismatch_is_rejected(self):
        data = self.valid_account_data(
            "mismatch_user", "mismatch@example.com"
        )
        data["school"] = str(self.school.pk)
        data["confirm_password"] = "DifferentPass!9382"

        response = self.client.post(
            reverse("register-student"), data
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            User.objects.filter(username="mismatch_user").exists()
        )

    def test_negative_teacher_experience_is_rejected(self):
        data = self.valid_account_data(
            "teacher_negative", "teacher_negative@example.com"
        )
        data.update({
            "school": str(self.school.pk),
            "experience_years": "-2",
        })

        response = self.client.post(
            reverse("register-teacher"), data
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            User.objects.filter(username="teacher_negative").exists()
        )

    def test_unapproved_school_is_rejected_for_student(self):
        pending_school = School.objects.create(
            school_name="Pending Registration School",
            approval_status="PENDING",
        )

        data = self.valid_account_data(
            "student_pending_school", "student_pending@example.com"
        )
        data["school"] = str(pending_school.pk)

        response = self.client.post(
            reverse("register-student"), data
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            User.objects.filter(username="student_pending_school").exists()
        )

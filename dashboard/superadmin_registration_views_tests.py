from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import RegistrationApplication
from school.models import School

User = get_user_model()


@override_settings(SECURE_SSL_REDIRECT=False)
class SuperadminRegistrationApplicationTests(TestCase):

    def setUp(self):
        self.superadmin = User.objects.create_user(
            username="registration_superadmin",
            password="test-password-123",
            role="SUPERADMIN",
            is_superuser=True,
            is_staff=True,
        )

        self.school = School.objects.create(
            school_name="Registration Test School",
            approval_status="PENDING",
        )

        self.applications = []

        test_records = [
            (
                "school_admin_applicant",
                "SCHOOL_ADMIN",
                "PENDING",
                {
                    "school_phone": "111111",
                    "school_email": "school@example.com",
                },
            ),
            (
                "teacher_applicant",
                "TEACHER",
                "APPROVED",
                {
                    "qualification": "BSc",
                    "experience_years": "5",
                },
            ),
            (
                "student_applicant",
                "STUDENT",
                "REJECTED",
                {
                    "date_of_birth": "2010-01-01",
                    "gender": "Male",
                    "parent_name": "Parent Test",
                    "parent_phone": "222222",
                },
            ),
        ]

        for username, role, status, data in test_records:
            user = User.objects.create_user(
                username=username,
                password="test-password-123",
                first_name="Test",
                last_name=role.title(),
                email=f"{username}@example.com",
                phone="123456789",
                role=role,
                school=self.school,
                is_active=False,
            )

            application = RegistrationApplication.objects.create(
                user=user,
                role=role,
                school=self.school,
                status=status,
                application_data=data,
            )
            self.applications.append(application)

        self.list_url = reverse(
            "superadmin-registration-applications"
        )

        self.client.force_login(self.superadmin)

    def test_superadmin_sees_all_roles_and_statuses(self):
        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        for application in self.applications:
            self.assertContains(
                response,
                application.user.username,
            )

        self.assertEqual(len(response.context["applications"]), 3)

    def test_role_filters_work(self):
        for role in ("SCHOOL_ADMIN", "TEACHER", "STUDENT"):
            response = self.client.get(
                self.list_url,
                {"role": role},
            )

            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                list(response.context["applications"].values_list(
                    "role", flat=True
                )),
                [role],
            )

    def test_status_filters_work(self):
        for status in ("PENDING", "APPROVED", "REJECTED"):
            response = self.client.get(
                self.list_url,
                {"status": status},
            )

            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                list(response.context["applications"].values_list(
                    "status", flat=True
                )),
                [status],
            )

    def test_detail_page_shows_submitted_information(self):
        application = next(
            item for item in self.applications
            if item.role == "TEACHER"
        )

        url = reverse(
            "superadmin-registration-application-detail",
            args=[application.pk],
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "BSc")
        self.assertContains(response, "5")
        self.assertContains(response, application.user.username)
        self.assertContains(response, "Registration Test School")

    def test_detail_page_does_not_show_password_fields(self):
        application = self.applications[0]
        application.application_data = {
            "school_phone": "111111",
            "password": "SECRET_PASSWORD_VALUE",
            "confirm_password": "SECRET_CONFIRM_VALUE",
            "password1": "SECRET_PASSWORD_ONE",
            "password2": "SECRET_PASSWORD_TWO",
        }
        application.save(update_fields=["application_data"])

        url = reverse(
            "superadmin-registration-application-detail",
            args=[application.pk],
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)

        self.assertNotContains(response, "SECRET_PASSWORD_VALUE")
        self.assertNotContains(response, "SECRET_CONFIRM_VALUE")
        self.assertNotContains(response, "SECRET_PASSWORD_ONE")
        self.assertNotContains(response, "SECRET_PASSWORD_TWO")

        self.assertContains(response, "111111")

    def test_non_superadmin_cannot_view_application_list(self):
        ordinary_user = User.objects.create_user(
            username="ordinary_registration_user",
            password="test-password-123",
            role="ADMIN",
        )
        self.client.force_login(ordinary_user)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 403)

    def test_non_superadmin_cannot_view_application_detail(self):
        ordinary_user = User.objects.create_user(
            username="ordinary_detail_user",
            password="test-password-123",
            role="ADMIN",
        )
        self.client.force_login(ordinary_user)

        url = reverse(
            "superadmin-registration-application-detail",
            args=[self.applications[0].pk],
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 403)

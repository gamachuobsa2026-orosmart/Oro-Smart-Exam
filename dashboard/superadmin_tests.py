from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import RegistrationApplication
from school.models import School


User = get_user_model()


@override_settings(SECURE_SSL_REDIRECT=False)
class SuperadminSchoolApprovalTests(TestCase):

    def setUp(self):
        self.superadmin = User.objects.create_user(
            username="superadmin_approval_test",
            password="test-password-123",
            role="SUPERADMIN",
            is_superuser=True,
            is_staff=True,
        )

        self.school = School.objects.create(
            school_name="Approval Test School",
            approval_status="PENDING",
        )

        self.admin_user = User.objects.create_user(
            username="school_admin_approval_test",
            password="test-password-123",
            role="SCHOOL_ADMIN",
            school=self.school,
            is_active=False,
        )

        self.application = RegistrationApplication.objects.create(
            user=self.admin_user,
            role="SCHOOL_ADMIN",
            school=self.school,
            status="PENDING",
        )

        self.client.force_login(self.superadmin)
        self.url = reverse(
            "superadmin-school-action",
            args=[self.school.pk],
        )

    def test_approve_activates_admin_and_approves_application(self):
        response = self.client.post(
            self.url,
            {"action": "APPROVE"},
        )

        self.assertRedirects(
            response,
            reverse("superadmin-schools"),
        )

        self.school.refresh_from_db()
        self.admin_user.refresh_from_db()
        self.application.refresh_from_db()

        self.assertEqual(self.school.approval_status, "APPROVED")
        self.assertIsNotNone(self.school.approved_at)
        self.assertTrue(self.admin_user.is_active)
        self.assertEqual(self.application.status, "APPROVED")
        self.assertEqual(
            self.application.reviewed_by_id,
            self.superadmin.pk,
        )

    def test_reject_deactivates_admin_and_rejects_application(self):
        response = self.client.post(
            self.url,
            {
                "action": "REJECT",
                "rejection_reason": "Incomplete application",
            },
        )

        self.assertRedirects(
            response,
            reverse("superadmin-schools"),
        )

        self.school.refresh_from_db()
        self.admin_user.refresh_from_db()
        self.application.refresh_from_db()

        self.assertEqual(self.school.approval_status, "REJECTED")
        self.assertIsNone(self.school.approved_at)
        self.assertFalse(self.admin_user.is_active)
        self.assertEqual(self.application.status, "REJECTED")
        self.assertEqual(
            self.application.rejection_reason,
            "Incomplete application",
        )

    def test_school_without_application_cannot_be_approved(self):
        self.application.delete()

        self.client.post(
            self.url,
            {"action": "APPROVE"},
        )

        self.school.refresh_from_db()
        self.assertEqual(self.school.approval_status, "PENDING")

    def test_inconsistent_admin_account_cannot_be_approved(self):
        self.admin_user.role = "TEACHER"
        self.admin_user.save(update_fields=["role"])

        self.client.post(
            self.url,
            {"action": "APPROVE"},
        )

        self.school.refresh_from_db()
        self.admin_user.refresh_from_db()
        self.application.refresh_from_db()

        self.assertEqual(self.school.approval_status, "PENDING")
        self.assertFalse(self.admin_user.is_active)
        self.assertEqual(self.application.status, "PENDING")

    def test_rejection_requires_reason(self):
        self.client.post(
            self.url,
            {"action": "REJECT"},
        )

        self.school.refresh_from_db()
        self.assertEqual(self.school.approval_status, "PENDING")

    def test_non_superadmin_cannot_review_school(self):
        ordinary_user = User.objects.create_user(
            username="ordinary_approval_test",
            password="test-password-123",
            role="ADMIN",
        )

        self.client.force_login(ordinary_user)

        response = self.client.post(
            self.url,
            {"action": "APPROVE"},
        )

        self.assertEqual(response.status_code, 403)

        self.school.refresh_from_db()
        self.assertEqual(self.school.approval_status, "PENDING")

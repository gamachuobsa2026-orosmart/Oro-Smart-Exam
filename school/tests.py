from django.test import TestCase, Client, override_settings
from django.urls import reverse

from accounts.models import User
from school.models import School
from results.models import ResultFormula


@override_settings(SECURE_SSL_REDIRECT=False)
class ResultFormulaPermissionTests(TestCase):

    def setUp(self):
        self.school_a = School.objects.create(
            school_name="Test School A",
            approval_status="APPROVED",
        )
        self.school_b = School.objects.create(
            school_name="Test School B",
            approval_status="APPROVED",
        )

        self.superadmin = User.objects.create_superuser(
            username="test_superadmin",
            email="superadmin@example.com",
            password="test-password-123",
            role="SUPERADMIN",
        )

        self.school_admin = User.objects.create_user(
            username="test_school_admin",
            password="test-password-123",
            role="SCHOOL_ADMIN",
            school=self.school_a,
        )

        self.admin = User.objects.create_user(
            username="test_admin",
            password="test-password-123",
            role="ADMIN",
        )

        self.teacher = User.objects.create_user(
            username="test_teacher",
            password="test-password-123",
            role="TEACHER",
        )

        self.formula_a = ResultFormula.objects.create(
            school=self.school_a,
            name="roster_annual",
            total_formula="test1+test2+final",
            status_formula="PROMOTED if average >= 50",
            pass_mark=50,
            is_active=True,
        )

        self.formula_b = ResultFormula.objects.create(
            school=self.school_b,
            name="roster_annual",
            total_formula="exam1+exam2+final",
            status_formula="PROMOTED if average >= 60",
            pass_mark=60,
            is_active=True,
        )

        self.url = reverse("settings-home").rstrip("/") + "/"

    def test_superadmin_can_view_but_cannot_edit_selected_school_formula(self):
        client = Client()
        client.force_login(self.superadmin)

        session = client.session
        session["settings_school_id"] = self.school_b.pk
        session.save()

        get_response = client.get(self.url)
        self.assertEqual(get_response.status_code, 200)

        response = client.post(self.url, {
            "action": "formula_save",
            "status_formula": "PROMOTED if average >= 75",
        })

        self.assertEqual(response.status_code, 403)

        self.formula_b.refresh_from_db()
        self.assertEqual(
            self.formula_b.status_formula,
            "PROMOTED if average >= 60",
        )
        self.assertEqual(
            self.formula_b.total_formula,
            "exam1+exam2+final",
        )

    def test_school_admin_can_edit_own_school_formula(self):
        client = Client()
        client.force_login(self.school_admin)

        response = client.post(self.url, {
            "action": "formula_save",
            "status_formula": "PROMOTED if average >= 70",
        })

        self.assertEqual(response.status_code, 302)

        self.formula_a.refresh_from_db()
        self.formula_b.refresh_from_db()

        self.assertEqual(
            self.formula_a.status_formula,
            "PROMOTED if average >= 70",
        )
        self.assertEqual(
            self.formula_b.status_formula,
            "PROMOTED if average >= 60",
        )

        self.assertEqual(
            self.formula_a.total_formula,
            "test1+test2+final",
        )

    def test_school_admin_cannot_edit_another_school_formula(self):
        client = Client()
        client.force_login(self.school_admin)

        response = client.post(
            self.url + f"?school_id={self.school_b.pk}",
            {
                "action": "formula_save",
                "status_formula": "PROMOTED if average >= 99",
            },
        )

        self.assertEqual(response.status_code, 302)

        self.formula_b.refresh_from_db()
        self.assertEqual(
            self.formula_b.status_formula,
            "PROMOTED if average >= 60",
        )

    def test_admin_cannot_edit_or_delete_formula(self):
        client = Client()
        client.force_login(self.admin)

        session = client.session
        session["settings_school_id"] = self.school_a.pk
        session.save()

        response = client.post(self.url, {
            "action": "formula_save",
            "status_formula": "PROMOTED if average >= 99",
        })
        self.assertEqual(response.status_code, 403)

        response = client.post(self.url, {
            "action": "formula_delete",
        })
        self.assertEqual(response.status_code, 403)

        self.formula_a.refresh_from_db()
        self.assertEqual(
            self.formula_a.status_formula,
            "PROMOTED if average >= 50",
        )
        self.assertEqual(
            self.formula_a.total_formula,
            "test1+test2+final",
        )

    def test_teacher_cannot_access_settings(self):
        client = Client()
        client.force_login(self.teacher)

        response = client.get(self.url)

        self.assertEqual(response.status_code, 403)

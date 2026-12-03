from django.test import TestCase, Client
from django.urls import reverse
from django.core.exceptions import PermissionDenied

from accounts.models import User
from school.models import School
from students.models import StudentProfile


class StudentRolePermissionTests(TestCase):
    def setUp(self):
        self.school_a = School.objects.create(
            school_name="Student Test School A",
            approval_status="APPROVED",
        )
        self.school_b = School.objects.create(
            school_name="Student Test School B",
            approval_status="APPROVED",
        )

        self.admin = User.objects.create_user(
            username="student_test_admin",
            password="test-password-123",
            role="ADMIN",
        )

        self.superadmin = User.objects.create_superuser(
            username="student_test_superadmin",
            email="student_superadmin@example.com",
            password="test-password-123",
            role="SUPERADMIN",
        )

        self.school_admin_a = User.objects.create_user(
            username="student_test_school_admin_a",
            password="test-password-123",
            role="SCHOOL_ADMIN",
            school=self.school_a,
        )

        self.school_admin_b = User.objects.create_user(
            username="student_test_school_admin_b",
            password="test-password-123",
            role="SCHOOL_ADMIN",
            school=self.school_b,
        )

        self.student_user_a = User.objects.create_user(
            username="student_test_record_a",
            password="test-password-123",
            role="STUDENT",
            school=self.school_a,
        )
        self.student_a = StudentProfile.objects.create(
            user=self.student_user_a,
            school=self.school_a,
            student_id="TEST-STU-A",
        )

        self.student_user_b = User.objects.create_user(
            username="student_test_record_b",
            password="test-password-123",
            role="STUDENT",
            school=self.school_b,
        )
        self.student_b = StudentProfile.objects.create(
            user=self.student_user_b,
            school=self.school_b,
            student_id="TEST-STU-B",
        )

        self.students_url = reverse("students-page")
        self.add_url = reverse("student-add")
        self.import_url = reverse("student-import-page")
        self.template_url = reverse("student-template")

    def test_admin_can_view_students_from_all_schools(self):
        client = Client()
        client.force_login(self.admin)

        response = client.get(self.students_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TEST-STU-A")
        self.assertContains(response, "TEST-STU-B")

    def test_admin_cannot_add_students(self):
        client = Client()
        client.force_login(self.admin)

        response = client.post(self.add_url, {})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(StudentProfile.objects.count(), 2)

    def test_admin_cannot_import_students(self):
        client = Client()
        client.force_login(self.admin)

        response = client.post(self.import_url, {})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(StudentProfile.objects.count(), 2)

    def test_admin_cannot_edit_students(self):
        client = Client()
        client.force_login(self.admin)

        response = client.post(
            reverse("student-edit", args=[self.student_a.pk]),
            {},
        )

        self.assertEqual(response.status_code, 403)

    def test_admin_cannot_delete_students(self):
        client = Client()
        client.force_login(self.admin)

        response = client.post(
            reverse("student-delete", args=[self.student_a.pk]),
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(
            StudentProfile.objects.filter(pk=self.student_a.pk).exists()
        )

    def test_school_admin_can_view_own_school_students_only(self):
        client = Client()
        client.force_login(self.school_admin_a)

        response = client.get(self.students_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TEST-STU-A")
        self.assertNotContains(response, "TEST-STU-B")

    def test_school_admin_cannot_edit_other_school_student(self):
        client = Client()
        client.force_login(self.school_admin_a)

        response = client.get(
            reverse("student-edit", args=[self.student_b.pk]),
        )

        self.assertEqual(response.status_code, 404)

    def test_school_admin_can_open_own_student_edit_page(self):
        client = Client()
        client.force_login(self.school_admin_a)

        response = client.get(
            reverse("student-edit", args=[self.student_a.pk]),
        )

        self.assertEqual(response.status_code, 200)

    def test_school_admin_can_delete_own_school_student(self):
        client = Client()
        client.force_login(self.school_admin_a)

        response = client.post(
            reverse("student-delete", args=[self.student_a.pk]),
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            StudentProfile.objects.filter(pk=self.student_a.pk).exists()
        )

    def test_superadmin_cannot_access_student_management(self):
        client = Client()
        client.force_login(self.superadmin)

        response = client.get(self.students_url)

        self.assertEqual(response.status_code, 403)

    def test_school_admin_cannot_access_another_school_student_list(self):
        client = Client()
        client.force_login(self.school_admin_b)

        response = client.get(self.students_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TEST-STU-B")
        self.assertNotContains(response, "TEST-STU-A")

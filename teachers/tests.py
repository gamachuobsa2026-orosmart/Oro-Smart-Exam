from django.test import TestCase, Client
from django.contrib.auth import get_user_model

from school.models import School
from teachers.models import Teacher

User = get_user_model()


class TeacherRolePermissionTests(TestCase):

    def setUp(self):
        self.school_a = School.objects.create(
            school_name="Teacher Test School A",
            approval_status="APPROVED",
        )
        self.school_b = School.objects.create(
            school_name="Teacher Test School B",
            approval_status="APPROVED",
        )

        self.admin = User.objects.create_user(
            username="teacher_test_admin",
            password="test-password-123",
            role="ADMIN",
        )

        self.superadmin = User.objects.create_superuser(
            username="teacher_test_superadmin",
            email="teacher_superadmin@example.com",
            password="test-password-123",
            role="SUPERADMIN",
        )

        self.school_admin_a = User.objects.create_user(
            username="teacher_test_school_admin_a",
            password="test-password-123",
            role="SCHOOL_ADMIN",
            school=self.school_a,
        )

        self.school_admin_b = User.objects.create_user(
            username="teacher_test_school_admin_b",
            password="test-password-123",
            role="SCHOOL_ADMIN",
            school=self.school_b,
        )

        self.teacher_user_a = User.objects.create_user(
            username="teacher_record_a",
            password="test-password-123",
            role="TEACHER",
            school=self.school_a,
        )
        self.teacher_a = Teacher.objects.create(
            user=self.teacher_user_a,
            school=self.school_a,
            employee_id="TEST-TEACHER-A",
        )

        self.teacher_user_b = User.objects.create_user(
            username="teacher_record_b",
            password="test-password-123",
            role="TEACHER",
            school=self.school_b,
        )
        self.teacher_b = Teacher.objects.create(
            user=self.teacher_user_b,
            school=self.school_b,
            employee_id="TEST-TEACHER-B",
        )

        self.web_list_url = "/teachers/"
        self.web_create_url = "/teachers/create/"
        self.api_list_url = "/api/teachers/list/"
        self.api_create_url = "/api/teachers/create/"

    def test_admin_can_view_teachers_from_all_schools(self):
        client = Client()
        client.force_login(self.admin)

        response = client.get(self.web_list_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TEST-TEACHER-A")
        self.assertContains(response, "TEST-TEACHER-B")
        self.assertNotContains(response, "Add Teacher")

    def test_admin_cannot_create_teacher(self):
        client = Client()
        client.force_login(self.admin)

        response = client.get(self.web_create_url)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(Teacher.objects.count(), 2)

    def test_school_admin_sees_own_school_teachers_only(self):
        client = Client()
        client.force_login(self.school_admin_a)

        response = client.get(self.web_list_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TEST-TEACHER-A")
        self.assertNotContains(response, "TEST-TEACHER-B")
        self.assertContains(response, "Add Teacher")

    def test_school_admin_can_open_teacher_creation_page(self):
        client = Client()
        client.force_login(self.school_admin_a)

        response = client.get(self.web_create_url)

        self.assertEqual(response.status_code, 200)

    def test_school_admin_can_create_teacher_in_own_school(self):
        client = Client()
        client.force_login(self.school_admin_a)

        response = client.post(
            self.web_create_url,
            {
                "username": "new_school_teacher",
                "first_name": "New",
                "last_name": "Teacher",
                "password": "new-test-password-123",
                "employee_id": "NEW-TEACHER-A",
                "experience_years": "2",
            },
        )

        self.assertEqual(response.status_code, 302)

        new_user = User.objects.get(username="new_school_teacher")
        new_teacher = Teacher.objects.get(user=new_user)

        self.assertEqual(new_user.school_id, self.school_a.id)
        self.assertEqual(new_teacher.school_id, self.school_a.id)
        self.assertEqual(new_teacher.employee_id, "NEW-TEACHER-A")

    def test_school_admin_cannot_see_other_school_teachers(self):
        client = Client()
        client.force_login(self.school_admin_b)

        response = client.get(self.web_list_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TEST-TEACHER-B")
        self.assertNotContains(response, "TEST-TEACHER-A")

    def test_superadmin_cannot_access_teacher_list(self):
        client = Client()
        client.force_login(self.superadmin)

        response = client.get(self.web_list_url)

        self.assertEqual(response.status_code, 403)

    def test_superadmin_cannot_access_teacher_creation(self):
        client = Client()
        client.force_login(self.superadmin)

        response = client.get(self.web_create_url)

        self.assertEqual(response.status_code, 403)

    def test_admin_can_read_teacher_api_list(self):
        client = Client()
        client.force_login(self.admin)

        response = client.get(self.api_list_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TEST-TEACHER-A")
        self.assertContains(response, "TEST-TEACHER-B")

    def test_school_admin_cannot_use_admin_teacher_api(self):
        client = Client()
        client.force_login(self.school_admin_a)

        response = client.get(self.api_list_url)

        self.assertEqual(response.status_code, 403)

    def test_superadmin_cannot_use_teacher_api(self):
        client = Client()
        client.force_login(self.superadmin)

        response = client.get(self.api_list_url)

        self.assertEqual(response.status_code, 403)

    def test_teacher_api_creation_route_is_closed(self):
        client = Client()
        client.force_login(self.school_admin_a)

        response = client.post(
            self.api_create_url,
            {
                "employee_id": "API-TEACHER",
            },
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(Teacher.objects.count(), 2)

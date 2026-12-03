from django.contrib.auth import get_user_model
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from school.models import School, Grade, ClassRoom, Subject
from teachers.models import Teacher, TeacherAssignment
from students.models import StudentProfile
from exams.models import Exam


User = get_user_model()


@override_settings(SECURE_SSL_REDIRECT=False)
class DashboardRoleIsolationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.school_a = School.objects.create(
            school_name="School A", approval_status="APPROVED"
        )
        cls.school_b = School.objects.create(
            school_name="School B", approval_status="APPROVED"
        )

        cls.grade_a = Grade.objects.create(school=cls.school_a, name="9")
        cls.grade_b = Grade.objects.create(school=cls.school_b, name="9")

        cls.class_a = ClassRoom.objects.create(
            school=cls.school_a, grade=cls.grade_a, name="A"
        )
        cls.class_a2 = ClassRoom.objects.create(
            school=cls.school_a, grade=cls.grade_a, name="B"
        )
        cls.class_b = ClassRoom.objects.create(
            school=cls.school_b, grade=cls.grade_b, name="A"
        )

        cls.subject_a = Subject.objects.create(
            school=cls.school_a, name="Mathematics", code="MATH-A"
        )
        cls.subject_a2 = Subject.objects.create(
            school=cls.school_a, name="English", code="ENG-A"
        )
        cls.subject_b = Subject.objects.create(
            school=cls.school_b, name="Mathematics", code="MATH-B"
        )

        cls.superadmin = User.objects.create_user(
            username="superadmin_test",
            password="test-pass",
            role="SUPERADMIN",
            is_superuser=True,
            is_staff=True,
        )
        cls.admin = User.objects.create_user(
            username="admin_test",
            password="test-pass",
            role="ADMIN",
            is_superuser=True,
            is_staff=True,
        )
        cls.school_admin = User.objects.create_user(
            username="school_admin_test",
            password="test-pass",
            role="SCHOOL_ADMIN",
            school=cls.school_a,
        )

        cls.teacher_user = User.objects.create_user(
            username="teacher_test",
            password="test-pass",
            role="TEACHER",
            school=cls.school_a,
        )
        cls.other_teacher_user = User.objects.create_user(
            username="other_teacher_test",
            password="test-pass",
            role="TEACHER",
            school=cls.school_a,
        )

        cls.teacher = Teacher.objects.create(
            user=cls.teacher_user,
            school=cls.school_a,
            employee_id="T-A1",
            is_active=True,
        )
        cls.other_teacher = Teacher.objects.create(
            user=cls.other_teacher_user,
            school=cls.school_a,
            employee_id="T-A2",
            is_active=True,
        )

        cls.assignment = TeacherAssignment.objects.create(
            teacher=cls.teacher,
            classroom=cls.class_a,
            subject=cls.subject_a,
            is_active=True,
        )
        cls.other_assignment = TeacherAssignment.objects.create(
            teacher=cls.other_teacher,
            classroom=cls.class_a2,
            subject=cls.subject_a2,
            is_active=True,
        )

        cls.student_user = User.objects.create_user(
            username="student_test",
            password="test-pass",
            role="STUDENT",
            school=cls.school_a,
        )
        cls.student = StudentProfile.objects.create(
            user=cls.student_user,
            school=cls.school_a,
            classroom=cls.class_a,
            student_id="ST-A1",
        )

        cls.own_exam = Exam.objects.create(
            title="Student own published exam",
            subject=cls.subject_a,
            classroom=cls.class_a,
            assignment=cls.assignment,
            is_published=True,
            status="PUBLISHED",
        )

        Exam.objects.create(
            title="Other classroom exam",
            subject=cls.subject_a2,
            classroom=cls.class_a2,
            assignment=cls.other_assignment,
            is_published=True,
            status="PUBLISHED",
        )

        Exam.objects.create(
            title="Other school exam",
            subject=cls.subject_b,
            classroom=cls.class_b,
            is_published=True,
            status="PUBLISHED",
        )

        Exam.objects.create(
            title="Unpublished exam",
            subject=cls.subject_a,
            classroom=cls.class_a,
            assignment=cls.assignment,
            is_published=False,
            status="DRAFT",
        )

    def setUp(self):
        self.client = APIClient()

    def get_as(self, user, route_name):
        self.client.force_authenticate(user=user)
        return self.client.get(reverse(route_name), format="json")

    def test_each_role_can_access_its_own_dashboard_api(self):
        cases = (
            (self.superadmin, "dashboard-superadmin-api"),
            (self.admin, "admin-dashboard-api"),
            (self.school_admin, "dashboard-school-admin-api"),
            (self.teacher_user, "teacher-dashboard-api"),
            (self.student_user, "student-dashboard-api"),
        )

        for user, route_name in cases:
            with self.subTest(role=user.role, route=route_name):
                response = self.get_as(user, route_name)
                self.assertEqual(
                    response.status_code, 200, response.content
                )

    def test_each_dashboard_rejects_other_roles(self):
        dashboards = (
            ("SUPERADMIN", "dashboard-superadmin-api"),
            ("ADMIN", "admin-dashboard-api"),
            ("SCHOOL_ADMIN", "dashboard-school-admin-api"),
            ("TEACHER", "teacher-dashboard-api"),
            ("STUDENT", "student-dashboard-api"),
        )

        users = {
            "SUPERADMIN": self.superadmin,
            "ADMIN": self.admin,
            "SCHOOL_ADMIN": self.school_admin,
            "TEACHER": self.teacher_user,
            "STUDENT": self.student_user,
        }

        for expected_role, route_name in dashboards:
            for actual_role, user in users.items():
                if actual_role == expected_role:
                    continue

                with self.subTest(
                    expected=expected_role,
                    actual=actual_role,
                ):
                    response = self.get_as(user, route_name)
                    self.assertEqual(response.status_code, 403)

    def test_school_admin_sees_only_own_school_exams(self):
        response = self.get_as(
            self.school_admin,
            "dashboard-school-admin-api",
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["school"]["id"], self.school_a.id)
        self.assertEqual(
            response.data["statistics"]["total_exams"], 3
        )

    def test_teacher_sees_only_own_assignment_exams(self):
        response = self.get_as(
            self.teacher_user,
            "teacher-dashboard-api",
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            response.data["statistics"]["my_exams"], 2
        )

    def test_student_sees_only_published_exams_in_own_class(self):
        response = self.get_as(
            self.student_user,
            "student-dashboard-api",
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            response.data["statistics"]["available_exams"], 1
        )
        self.assertEqual(
            [item["id"] for item in response.data["exams"]],
            [self.own_exam.id],
        )

    def test_html_dashboards_require_login(self):
        routes = (
            "dashboard-home",
            "superadmin-dashboard",
            "admin-dashboard",
        )

        client = Client()

        for route_name in routes:
            with self.subTest(route=route_name):
                response = client.get(reverse(route_name))
                self.assertEqual(response.status_code, 302)

    def test_superadmin_html_dashboard_rejects_other_roles(self):
        route = reverse("superadmin-dashboard")

        for user in (
            self.admin,
            self.school_admin,
            self.teacher_user,
            self.student_user,
        ):
            with self.subTest(user=user.username):
                client = Client()
                client.force_login(user)
                response = client.get(route)
                self.assertEqual(response.status_code, 403)

    def test_admin_html_dashboard_rejects_other_roles(self):
        route = reverse("admin-dashboard")

        for user in (
            self.superadmin,
            self.school_admin,
            self.teacher_user,
            self.student_user,
        ):
            with self.subTest(user=user.username):
                client = Client()
                client.force_login(user)
                response = client.get(route)
                self.assertEqual(response.status_code, 403)

    def test_home_dashboard_routes_users_by_role(self):
        cases = (
            (self.superadmin, "superadmin-dashboard"),
            (self.admin, "admin-dashboard"),
        )

        for user, expected_route in cases:
            with self.subTest(user=user.username):
                client = Client()
                client.force_login(user)
                response = client.get(reverse("dashboard-home"))
                self.assertRedirects(
                    response,
                    reverse(expected_route),
                )

        for user in (
            self.school_admin,
            self.teacher_user,
            self.student_user,
        ):
            with self.subTest(user=user.username):
                client = Client()
                client.force_login(user)
                response = client.get(reverse("dashboard-home"))
                self.assertEqual(
                    response.status_code,
                    200,
                    response.content[:500],
                )

    def test_all_dashboard_apis_require_authentication(self):
        routes = (
            "dashboard-superadmin-api",
            "admin-dashboard-api",
            "dashboard-school-admin-api",
            "teacher-dashboard-api",
            "student-dashboard-api",
        )

        client = APIClient()

        for route_name in routes:
            with self.subTest(route=route_name):
                response = client.get(
                    reverse(route_name),
                    format="json",
                )
                self.assertIn(
                    response.status_code,
                    (401, 403),
                )

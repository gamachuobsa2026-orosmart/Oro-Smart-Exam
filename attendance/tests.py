from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework import status

from school.models import School, ClassRoom, Subject
from teachers.models import Teacher, TeacherAssignment
from students.models import StudentProfile
from attendance.models import Attendance


User = get_user_model()


class AttendanceRoleSeparationTests(TestCase):

    def setUp(self):
        self.client = APIClient()

        self.school_a = School.objects.create(
            school_name="School A",
            approval_status="APPROVED",
        )
        self.school_b = School.objects.create(
            school_name="School B",
            approval_status="APPROVED",
        )

        self.class_a = ClassRoom.objects.create(
            school=self.school_a,
            name="A",
        )
        self.class_b = ClassRoom.objects.create(
            school=self.school_b,
            name="B",
        )

        self.subject_a = Subject.objects.create(
            school=self.school_a,
            name="Mathematics",
            code="MATH-A",
        )

        self.admin = User.objects.create_user(
            username="test_admin",
            password="test-password",
            role="ADMIN",
            school=self.school_a,
            is_staff=True,
            is_superuser=True,
        )

        self.superadmin = User.objects.create_user(
            username="test_superadmin",
            password="test-password",
            role="SUPERADMIN",
            is_staff=True,
            is_superuser=True,
        )

        self.school_admin = User.objects.create_user(
            username="test_school_admin",
            password="test-password",
            role="SCHOOL_ADMIN",
            school=self.school_a,
        )

        self.teacher_user = User.objects.create_user(
            username="test_teacher",
            password="test-password",
            role="TEACHER",
            school=self.school_a,
        )

        self.teacher = Teacher.objects.create(
            user=self.teacher_user,
            school=self.school_a,
            employee_id="EMP-TEST-1",
        )

        self.assignment = TeacherAssignment.objects.create(
            teacher=self.teacher,
            classroom=self.class_a,
            subject=self.subject_a,
            is_active=True,
        )

        self.student_user = User.objects.create_user(
            username="test_student",
            password="test-password",
            role="STUDENT",
            school=self.school_a,
        )

        self.student_profile = StudentProfile.objects.create(
            user=self.student_user,
            school=self.school_a,
            student_id="STU-TEST-1",
            classroom=self.class_a,
            is_active=True,
        )

        self.other_student = User.objects.create_user(
            username="other_student",
            password="test-password",
            role="STUDENT",
            school=self.school_a,
        )

        StudentProfile.objects.create(
            user=self.other_student,
            school=self.school_a,
            student_id="STU-TEST-2",
            classroom=self.class_a,
            is_active=True,
        )

        self.own_record = Attendance.objects.create(
            student=self.student_user,
            classroom=self.class_a,
            date=date.today(),
            status="PRESENT",
            marked_by=self.teacher_user,
        )

        self.other_record = Attendance.objects.create(
            student=self.other_student,
            classroom=self.class_a,
            date=date(2020, 1, 1),
            status="ABSENT",
            marked_by=self.teacher_user,
        )

    def test_teacher_can_view_own_attendance_records(self):
        self.client.force_authenticate(self.teacher_user)

        response = self.client.get("/api/attendance/teacher/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 2)

    def test_teacher_cannot_view_other_school_records(self):
        other_teacher_user = User.objects.create_user(
            username="other_teacher",
            password="test-password",
            role="TEACHER",
            school=self.school_b,
        )

        Teacher.objects.create(
            user=other_teacher_user,
            school=self.school_b,
            employee_id="EMP-TEST-2",
        )

        self.client.force_authenticate(other_teacher_user)

        response = self.client.get("/api/attendance/teacher/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 0)

    def test_teacher_cannot_record_attendance_in_unassigned_class(self):
        self.client.force_authenticate(self.teacher_user)

        response = self.client.post(
            "/api/attendance/teacher/",
            {
                "student": self.student_user.id,
                "classroom": self.class_b.id,
                "status": "PRESENT",
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_student_can_view_only_own_attendance(self):
        self.client.force_authenticate(self.student_user)

        response = self.client.get("/api/attendance/student/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        student_ids = [
            item["student"]
            for item in response.data
        ]

        self.assertEqual(student_ids, [self.student_user.id])

    def test_admin_can_read_attendance(self):
        self.client.force_authenticate(self.admin)

        response = self.client.get("/api/attendance/admin/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(response.data), 2)

    def test_admin_cannot_create_attendance(self):
        self.client.force_authenticate(self.admin)

        response = self.client.post(
            "/api/attendance/admin/",
            {},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_superadmin_cannot_access_admin_attendance_api(self):
        self.client.force_authenticate(self.superadmin)

        response = self.client.get("/api/attendance/admin/")

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_school_admin_cannot_access_admin_attendance_api(self):
        self.client.force_authenticate(self.school_admin)

        response = self.client.get("/api/attendance/admin/")

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_unauthenticated_user_cannot_access_attendance_api(self):
        response = self.client.get("/api/attendance/admin/")

        self.assertIn(
            response.status_code,
            [
                status.HTTP_401_UNAUTHORIZED,
                status.HTTP_403_FORBIDDEN,
            ],
        )

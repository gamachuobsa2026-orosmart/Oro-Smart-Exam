from django.test import TestCase, override_settings
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.utils import timezone

from accounts.models import RegistrationApplication
from school.models import School, Grade, ClassRoom, Subject
from teachers.models import Teacher, TeacherAssignment
from students.models import StudentProfile


User = get_user_model()


@override_settings(SECURE_SSL_REDIRECT=False)
class RegistrationApprovalTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.school_a = School.objects.create(
            school_name="Registration Test School A",
            approval_status="APPROVED",
        )
        cls.school_b = School.objects.create(
            school_name="Registration Test School B",
            approval_status="APPROVED",
        )

        cls.admin = User.objects.create_user(
            username="registration_admin_test",
            password="test-password-123",
            role="SCHOOL_ADMIN",
            school=cls.school_a,
            is_active=True,
        )

        cls.grade_a = Grade.objects.create(
            school=cls.school_a,
            name="9",
        )
        cls.grade_b = Grade.objects.create(
            school=cls.school_b,
            name="9",
        )

        cls.class_a = ClassRoom.objects.create(
            school=cls.school_a,
            grade=cls.grade_a,
            name="A",
        )
        cls.class_b = ClassRoom.objects.create(
            school=cls.school_a,
            grade=cls.grade_a,
            name="B",
        )
        cls.class_other = ClassRoom.objects.create(
            school=cls.school_b,
            grade=cls.grade_b,
            name="A",
        )

        cls.subject_a = Subject.objects.create(
            school=cls.school_a,
            name="Mathematics",
            code="REG-MATH-A",
        )
        cls.subject_b = Subject.objects.create(
            school=cls.school_a,
            name="English",
            code="REG-ENG-A",
        )
        cls.subject_other = Subject.objects.create(
            school=cls.school_b,
            name="Mathematics",
            code="REG-MATH-B",
        )

    def setUp(self):
        self.client.force_login(self.admin)
        self.action_url = reverse(
            "registration-application-action",
            args=[1],
        )

    def create_application(self, role, data=None):
        username = f"pending_{role.lower()}_{RegistrationApplication.objects.count()}"

        user = User.objects.create_user(
            username=username,
            password="test-password-123",
            role=role,
            school=self.school_a,
            is_active=False,
            phone="0911000000",
        )

        application = RegistrationApplication.objects.create(
            user=user,
            school=self.school_a,
            role=role,
            status="PENDING",
            application_data=data or {},
        )

        return user, application

    def post_action(self, application, data):
        url = reverse(
            "registration-application-action",
            args=[application.pk],
        )
        return self.client.post(
            url,
            {"action": "APPROVE", **data},
        )

    def test_teacher_approval_creates_exact_classroom_subject_pairs(self):
        user, application = self.create_application(
            "TEACHER",
            {
                "qualification": "BSc",
                "experience_years": 4,
            },
        )

        response = self.post_action(
            application,
            {
                "employee_id": "REG-T-001",
                "assignment_classroom[]": [
                    str(self.class_a.pk),
                    str(self.class_b.pk),
                ],
                "assignment_subject[]": [
                    str(self.subject_a.pk),
                    str(self.subject_b.pk),
                ],
            },
        )

        self.assertEqual(response.status_code, 302)

        teacher = Teacher.objects.get(user=user)

        assignments = TeacherAssignment.objects.filter(
            teacher=teacher,
        )

        self.assertEqual(assignments.count(), 2)

        user.refresh_from_db()
        self.assertTrue(user.is_active)

        self.assertEqual(
            set(
                assignments.values_list(
                    "classroom_id",
                    "subject_id",
                )
            ),
            {
                (self.class_a.pk, self.subject_a.pk),
                (self.class_b.pk, self.subject_b.pk),
            },
        )

        application.refresh_from_db()
        self.assertEqual(application.status, "APPROVED")

        self.assertEqual(
            set(teacher.classrooms.values_list("pk", flat=True)),
            {self.class_a.pk, self.class_b.pk},
        )

        self.assertEqual(
            set(teacher.subjects.values_list("pk", flat=True)),
            {self.subject_a.pk, self.subject_b.pk},
        )

    def test_teacher_approval_rejects_classroom_from_another_school(self):
        user, application = self.create_application("TEACHER")

        self.post_action(
            application,
            {
                "employee_id": "REG-T-002",
                "assignment_classroom[]": [
                    str(self.class_other.pk),
                ],
                "assignment_subject[]": [
                    str(self.subject_a.pk),
                ],
            },
        )

        self.assertFalse(
            Teacher.objects.filter(user=user).exists()
        )
        user.refresh_from_db()
        application.refresh_from_db()

        self.assertFalse(user.is_active)
        self.assertEqual(application.status, "PENDING")

    def test_teacher_approval_rejects_subject_from_another_school(self):
        user, application = self.create_application("TEACHER")

        self.post_action(
            application,
            {
                "employee_id": "REG-T-003",
                "assignment_classroom[]": [
                    str(self.class_a.pk),
                ],
                "assignment_subject[]": [
                    str(self.subject_other.pk),
                ],
            },
        )

        self.assertFalse(
            Teacher.objects.filter(user=user).exists()
        )
        user.refresh_from_db()
        application.refresh_from_db()

        self.assertFalse(user.is_active)
        self.assertEqual(application.status, "PENDING")

    def test_teacher_approval_rejects_duplicate_classrooms(self):
        user, application = self.create_application("TEACHER")

        self.post_action(
            application,
            {
                "employee_id": "REG-T-004",
                "assignment_classroom[]": [
                    str(self.class_a.pk),
                    str(self.class_a.pk),
                ],
                "assignment_subject[]": [
                    str(self.subject_a.pk),
                    str(self.subject_b.pk),
                ],
            },
        )

        self.assertFalse(
            Teacher.objects.filter(user=user).exists()
        )
        user.refresh_from_db()
        application.refresh_from_db()

        self.assertFalse(user.is_active)
        self.assertEqual(application.status, "PENDING")

    def test_teacher_approval_rejects_mismatched_assignment_lists(self):
        user, application = self.create_application("TEACHER")

        self.post_action(
            application,
            {
                "employee_id": "REG-T-005",
                "assignment_classroom[]": [
                    str(self.class_a.pk),
                    str(self.class_b.pk),
                ],
                "assignment_subject[]": [
                    str(self.subject_a.pk),
                ],
            },
        )

        self.assertFalse(
            Teacher.objects.filter(user=user).exists()
        )
        user.refresh_from_db()
        application.refresh_from_db()

        self.assertFalse(user.is_active)
        self.assertEqual(application.status, "PENDING")

    def test_teacher_approval_rejects_employee_id_over_50_characters(self):
        user, application = self.create_application("TEACHER")

        self.post_action(
            application,
            {
                "employee_id": "T" * 51,
                "assignment_classroom[]": [str(self.class_a.pk)],
                "assignment_subject[]": [str(self.subject_a.pk)],
            },
        )

        self.assertFalse(
            Teacher.objects.filter(user=user).exists()
        )
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    def test_student_approval_creates_profile_and_system_code(self):
        user, application = self.create_application(
            "STUDENT",
            {
                "date_of_birth": "2010-05-10",
                "gender": "Male",
                "parent_name": "Test Parent",
                "parent_phone": "0911223344",
            },
        )

        response = self.post_action(
            application,
            {
                "student_id": "REG-ST-001",
                "classroom": str(self.class_a.pk),
            },
        )

        self.assertEqual(response.status_code, 302)

        student = StudentProfile.objects.get(user=user)

        self.assertEqual(student.school, self.school_a)
        self.assertEqual(student.classroom, self.class_a)
        self.assertEqual(student.student_id, "REG-ST-001")
        self.assertTrue(student.system_code)
        self.assertTrue(student.system_code.startswith(
            f"ORO-{timezone.localdate().year}-"
        ))

        user.refresh_from_db()
        application.refresh_from_db()

        self.assertTrue(user.is_active)
        self.assertEqual(application.status, "APPROVED")

    def test_student_approval_rejects_classroom_from_another_school(self):
        user, application = self.create_application("STUDENT")

        self.post_action(
            application,
            {
                "student_id": "REG-ST-002",
                "classroom": str(self.class_other.pk),
            },
        )

        self.assertFalse(
            StudentProfile.objects.filter(user=user).exists()
        )
        user.refresh_from_db()
        application.refresh_from_db()

        self.assertFalse(user.is_active)
        self.assertEqual(application.status, "PENDING")

    def test_student_approval_rejects_student_id_over_50_characters(self):
        user, application = self.create_application("STUDENT")

        self.post_action(
            application,
            {
                "student_id": "S" * 51,
                "classroom": str(self.class_a.pk),
            },
        )

        self.assertFalse(
            StudentProfile.objects.filter(user=user).exists()
        )
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    def test_rejection_keeps_account_inactive_and_records_reason(self):
        user, application = self.create_application("STUDENT")

        url = reverse(
            "registration-application-action",
            args=[application.pk],
        )

        response = self.client.post(
            url,
            {
                "action": "REJECT",
                "rejection_reason": "Registration information could not be verified.",
            },
        )

        self.assertEqual(response.status_code, 302)

        user.refresh_from_db()
        application.refresh_from_db()

        self.assertFalse(user.is_active)
        self.assertEqual(application.status, "REJECTED")
        self.assertEqual(
            application.rejection_reason,
            "Registration information could not be verified.",
        )
        self.assertIsNotNone(application.reviewed_at)
        self.assertEqual(application.reviewed_by, self.admin)

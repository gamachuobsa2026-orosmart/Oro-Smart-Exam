from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied

from .models import DOWPlan


User = get_user_model()


class DOWSecurityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher_a = User.objects.create_user(
            username="dow_teacher_a",
            password="TestPass123!",
            role="TEACHER",
        )
        cls.teacher_b = User.objects.create_user(
            username="dow_teacher_b",
            password="TestPass123!",
            role="TEACHER",
        )
        cls.student = User.objects.create_user(
            username="dow_student",
            password="TestPass123!",
            role="STUDENT",
        )
        cls.admin = User.objects.create_user(
            username="dow_admin",
            password="TestPass123!",
            role="ADMIN",
        )

        cls.plan = DOWPlan.objects.create(
            teacher=cls.teacher_a,
            academic_year="2018",
            priority_issue="Test priority",
            desired_change="Test desired change",
        )

    def test_student_cannot_open_dow_pages(self):
        self.client.force_login(self.student)

        urls = [
            reverse("dow-create"),
            reverse("dow-detail", args=[self.plan.pk]),
            reverse("dow-activity-add", args=[self.plan.pk]),
            reverse("dow-monthly-report", args=[self.plan.pk]),
            reverse("dow-implementation", args=[self.plan.pk]),
            reverse("dow-pdf", args=[self.plan.pk]),
            reverse("dow-delete", args=[self.plan.pk]),
        ]

        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 403)

    def test_teacher_cannot_open_another_teachers_plan(self):
        self.client.force_login(self.teacher_b)

        urls = [
            reverse("dow-detail", args=[self.plan.pk]),
            reverse("dow-activity-add", args=[self.plan.pk]),
            reverse("dow-monthly-report", args=[self.plan.pk]),
            reverse("dow-implementation", args=[self.plan.pk]),
            reverse("dow-pdf", args=[self.plan.pk]),
            reverse("dow-delete", args=[self.plan.pk]),
        ]

        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 404)

    def test_teacher_can_open_own_dow_detail(self):
        self.client.force_login(self.teacher_a)
        response = self.client.get(
            reverse("dow-detail", args=[self.plan.pk])
        )
        self.assertEqual(response.status_code, 200)

    def test_teacher_get_request_does_not_delete_plan(self):
        self.client.force_login(self.teacher_a)
        response = self.client.get(
            reverse("dow-delete", args=[self.plan.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            DOWPlan.objects.filter(pk=self.plan.pk).exists()
        )

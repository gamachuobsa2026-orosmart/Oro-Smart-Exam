from django.db import models
from accounts.models import User
from school.models import Subject, ClassRoom, Department


class Teacher(models.Model):

    school = models.ForeignKey(
        "school.School", on_delete=models.PROTECT,
        null=True, blank=True, related_name="teachers",
    )

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="teacher_profile",
    )

    employee_id = models.CharField(
        max_length=50,
    )

    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="teachers",
    )

    subjects = models.ManyToManyField(
        Subject,
        blank=True,
        related_name="teachers",
    )

    classrooms = models.ManyToManyField(
        ClassRoom,
        blank=True,
        related_name="teachers",
    )

    phone = models.CharField(
        max_length=30,
        blank=True,
        null=True,
    )

    qualification = models.CharField(
        max_length=200,
        blank=True,
        null=True,
    )

    experience_years = models.PositiveIntegerField(
        default=0,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["user__first_name"]
        constraints = [models.UniqueConstraint(
            fields=("school", "employee_id"),
            name="uniq_employee_id_per_school",
        )]

    def __str__(self):
        return self.user.get_full_name() or self.user.username


class TeacherAssignment(models.Model):
    teacher = models.ForeignKey(
        Teacher,
        on_delete=models.CASCADE,
        related_name="assignments",
    )

    classroom = models.ForeignKey(
        ClassRoom,
        on_delete=models.CASCADE,
    )

    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        unique_together = (
            "teacher",
            "classroom",
            "subject",
        )

    def __str__(self):
        return f"{self.teacher.user.username} - {self.subject.name} ({self.classroom.name})"

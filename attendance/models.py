from django.db import models
from django.utils import timezone
from accounts.models import User
from school.models import ClassRoom


class Attendance(models.Model):
    STATUS_CHOICES = (("PRESENT", "Present"), ("ABSENT", "Absent"), ("LATE", "Late"))
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="attendance_records")
    classroom = models.ForeignKey(ClassRoom, on_delete=models.CASCADE, related_name="attendance_records")
    date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="PRESENT")
    marked_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="attendance_marked")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("student", "date"), name="unique_student_attendance_day")]
        ordering = ["-date", "student__username"]

    def __str__(self):
        return f"{self.student.username} - {self.date} - {self.status}"

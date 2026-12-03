from rest_framework import serializers

from .models import Attendance
from students.models import StudentProfile
from teachers.models import TeacherAssignment


class AttendanceSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(
        source="student.username",
        read_only=True,
    )

    marked_by_name = serializers.CharField(
        source="marked_by.username",
        read_only=True,
    )

    class Meta:
        model = Attendance
        fields = [
            "id",
            "student",
            "student_name",
            "classroom",
            "date",
            "status",
            "marked_by",
            "marked_by_name",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "date",
            "marked_by",
            "marked_by_name",
            "created_at",
        ]

    def validate(self, attrs):
        teacher = self.context.get("teacher")

        if not teacher or not teacher.is_active:
            raise serializers.ValidationError(
                "Active teacher context is required."
            )

        student = attrs.get("student")
        classroom = attrs.get("classroom")

        if not student or not classroom:
            raise serializers.ValidationError(
                "Student and classroom are required."
            )

        if not student.is_active or student.role != "STUDENT":
            raise serializers.ValidationError(
                "Student account is not active."
            )

        if classroom.school_id != teacher.school_id:
            raise serializers.ValidationError(
                "Classroom belongs to another school."
            )

        if not classroom.school or classroom.school.approval_status != "APPROVED":
            raise serializers.ValidationError(
                "School is not approved."
            )

        profile = StudentProfile.objects.filter(
            user=student,
            school_id=teacher.school_id,
            classroom=classroom,
            is_active=True,
            user__is_active=True,
            user__role="STUDENT",
        ).first()

        if not profile:
            raise serializers.ValidationError(
                "Student is not active in this classroom and school."
            )

        assigned = TeacherAssignment.objects.filter(
            teacher=teacher,
            classroom=classroom,
            is_active=True,
            classroom__school_id=teacher.school_id,
            classroom__school__approval_status="APPROVED",
        ).exists()

        if not assigned:
            raise serializers.ValidationError(
                "Teacher is not assigned to this classroom."
            )

        return attrs

    def create(self, validated_data):
        return Attendance.objects.create(**validated_data)

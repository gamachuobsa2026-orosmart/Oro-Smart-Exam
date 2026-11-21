from rest_framework import serializers

from .models import StudentProfile


class StudentSerializer(serializers.ModelSerializer):
    username = serializers.CharField(
        source="user.username",
        read_only=True,
    )

    first_name = serializers.CharField(
        source="user.first_name",
        read_only=True,
    )

    last_name = serializers.CharField(
        source="user.last_name",
        read_only=True,
    )

    school_name = serializers.CharField(
        source="school.school_name",
        read_only=True,
    )

    class Meta:
        model = StudentProfile
        fields = [
            "id",
            "user",
            "username",
            "first_name",
            "last_name",
            "school",
            "school_name",
            "student_id",
            "classroom",
            "photo",
            "parent_name",
            "parent_phone",
            "parent_email",
            "emergency_contact",
            "address",
            "date_of_birth",
            "gender",
            "blood_group",
            "remark",
            "is_active",
            "admission_date",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "user",
            "school",
            "username",
            "first_name",
            "last_name",
            "school_name",
            "admission_date",
            "created_at",
            "updated_at",
        ]

from rest_framework import serializers

from .models import (
    School,
    AcademicYear,
    Semester,
    Department,
    Subject,
    ClassRoom,
    Grade,
    SchoolSetting,
    Department,
)


# =========================
# SCHOOL SERIALIZER
# =========================

class SchoolSerializer(serializers.ModelSerializer):

    class Meta:
        model = School
        fields = "__all__"


# =========================
# ACADEMIC YEAR
# =========================

class AcademicYearSerializer(serializers.ModelSerializer):

    class Meta:
        model = AcademicYear
        fields = "__all__"


# =========================
# SEMESTER
# =========================

class SemesterSerializer(serializers.ModelSerializer):

    class Meta:
        model = Semester
        fields = "__all__"


# =========================
# CLASS ROOM
# =========================

class ClassRoomSerializer(serializers.ModelSerializer):

    class Meta:
        model = ClassRoom
        fields = "__all__"


# =========================
# DEPARTMENT
# =========================

class DepartmentSerializer(serializers.ModelSerializer):

    class Meta:
        model = Department
        fields = "__all__"


# =========================
# SUBJECT
# =========================

class SubjectSerializer(serializers.ModelSerializer):

    department_name = serializers.CharField(
        source="department.name",
        read_only=True
    )

    class Meta:
        model = Subject

        fields = [
            "id",
            "name",
            "code",
            "credit",
            "department",
            "department_name",
        ]


class GradeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Grade
        fields = "__all__"


class SchoolSettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = SchoolSetting
        fields = "__all__"


class DepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = "__all__"

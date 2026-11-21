from rest_framework import serializers
from .models import TeacherAssistant, LessonPlan, CPD, CPDReport

class TeacherAssistantSerializer(serializers.ModelSerializer):
    teacher_name = serializers.CharField(source="teacher.username", read_only=True)
    class Meta:
        model = TeacherAssistant
        fields = ["id", "teacher", "teacher_name", "qualification", "specialization", "phone", "created_at"]
        read_only_fields = ["id", "created_at"]

class LessonPlanSerializer(serializers.ModelSerializer):
    teacher_name = serializers.CharField(source="teacher.username", read_only=True)
    class Meta:
        model = LessonPlan
        fields = ["id", "teacher", "teacher_name", "subject", "classroom", "section", "topic", "objective", "teaching_method", "learning_activity", "assessment", "date", "plan_type", "academic_year", "week_periods", "annual_periods", "period_duration", "sub_topic", "phases", "teacher_activity", "student_activity", "teaching_aids", "prior_knowledge", "homework", "reflection", "competency", "created_at"]
        read_only_fields = ["id", "teacher", "created_at"]

class CPDSerializer(serializers.ModelSerializer):
    teacher_name = serializers.CharField(source="teacher.username", read_only=True)
    class Meta:
        model = CPD
        fields = ["id", "teacher", "teacher_name", "title", "description", "month", "hours", "status", "created_at"]
        read_only_fields = ["id", "teacher", "created_at"]

class CPDReportSerializer(serializers.ModelSerializer):
    teacher_name = serializers.CharField(source="teacher.username", read_only=True)
    class Meta:
        model = CPDReport
        fields = ["id", "teacher", "teacher_name", "month", "completed_cpd", "total_hours", "comment", "created_at"]
        read_only_fields = ["id", "created_at"]

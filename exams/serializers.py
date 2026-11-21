from rest_framework import serializers

from .models import (
    Exam,
    Question,
    ExamAttempt,
    StudentAnswer,
    ExamResult,
)

from teachers.models import TeacherAssignment


# =========================
# QUESTION
# =========================

class QuestionSerializer(serializers.ModelSerializer):

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get("request")
        if request is not None and getattr(request.user, "role", None) == "STUDENT":
            fields.pop("correct_answer", None)
        return fields

    class Meta:
        model = Question

        fields = [
            "id",
            "exam",
            "question_text",
            "question_type",
            "mark",
            "option_a",
            "option_b",
            "option_c",
            "option_d",
            "correct_answer",
        ]


# =========================
# EXAM
# =========================

class ExamSerializer(serializers.ModelSerializer):

    questions = QuestionSerializer(
        many=True,
        read_only=True,
    )

    assignment = serializers.PrimaryKeyRelatedField(
        queryset=TeacherAssignment.objects.filter(
            is_active=True
        )
    )

    def validate(self, data):

        request = self.context.get("request")

        assignment = data.get("assignment")

        # -------------------------
        # ASSIGNMENT REQUIRED
        # -------------------------

        if not assignment:

            raise serializers.ValidationError(
                {
                    "assignment":
                    "Teacher assignment is required."
                }
            )

        # -------------------------
        # TEACHER PERMISSION
        # -------------------------

        if request:

            if assignment.teacher.user != request.user:

                raise serializers.ValidationError(
                    {
                        "assignment":
                        "You cannot create an exam for this teacher assignment."
                    }
                )

        # -------------------------
        # SUBJECT CHECK
        # -------------------------

        subject = data.get("subject")

        if subject:

            if subject != assignment.subject:

                raise serializers.ValidationError(
                    {
                        "subject":
                        "Subject does not match the selected teacher assignment."
                    }
                )

        # -------------------------
        # CLASSROOM CHECK
        # -------------------------

        classroom = data.get("classroom")

        if classroom:

            if classroom != assignment.classroom:

                raise serializers.ValidationError(
                    {
                        "classroom":
                        "Class does not match the selected teacher assignment."
                    }
                )

        return data

    class Meta:

        model = Exam

        fields = [
            "id",
            "title",
            "assignment",
            "subject",
            "classroom",
            "academic_year",
            "semester",
            "exam_type",
            "duration_minutes",
            "total_mark",
            "pass_mark",
            "status",
            "is_published",
            "start_time",
            "end_time",
            "created_at",
            "updated_at",
            "questions",
        ]

        read_only_fields = [
            "teacher",
            "created_at",
            "updated_at",
        ]


# =========================
# EXAM ATTEMPT
# =========================

class ExamAttemptSerializer(serializers.ModelSerializer):

    class Meta:

        model = ExamAttempt

        fields = [
            "id",
            "student",
            "exam",
            "started_at",
            "submitted",
            "submitted_at",
        ]


# =========================
# STUDENT ANSWER
# =========================

class StudentAnswerSerializer(serializers.ModelSerializer):

    class Meta:

        model = StudentAnswer

        fields = [
            "id",
            "attempt",
            "question",
            "answer",
            "is_correct",
            "mark_obtained",
        ]


# =========================
# EXAM RESULT
# =========================

class ExamResultSerializer(serializers.ModelSerializer):

    class Meta:

        model = ExamResult

        fields = [
            "id",
            "student",
            "exam",
            "total_mark",
            "percentage",
            "grade",
            "status",
            "rank",
            "submitted_at",
        ]

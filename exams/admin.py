
from django import forms
from django.contrib import admin

from .models import (
    AssessmentType,
    Exam,
    Question,
    ExamAttempt,
    StudentAnswer,
    ExamResult,
)
from teachers.models import TeacherAssignment


class ExamAdminForm(forms.ModelForm):

    assignment = forms.ModelChoiceField(
        queryset=TeacherAssignment.objects.select_related(
            "teacher__user",
            "subject",
            "classroom",
        ).filter(is_active=True),
        required=True,
        label="Teacher Assignment",
    )

    class Meta:
        model = Exam
        fields = [
            "title",
            "assignment",
            "academic_year",
            "semester",
            "assessment_type",
            "exam_type",
            "duration_minutes",
            "total_mark",
            "pass_mark",
            "status",
            "is_published",
            "start_time",
            "end_time",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.instance and self.instance.pk:
            self.fields["assignment"].initial = (
                self.instance.assignment_id
            )

    def save(self, commit=True):
        obj = super().save(commit=False)

        assignment = self.cleaned_data["assignment"]

        obj.assignment = assignment
        obj.subject = assignment.subject
        obj.classroom = assignment.classroom

        if commit:
            obj.save()

        return obj


@admin.register(AssessmentType)
class AssessmentTypeAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "weight",
        "is_active",
    )
    list_filter = ("is_active",)
    search_fields = ("name",)


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):

    form = ExamAdminForm

    list_display = (
        "title",
        "assignment",
        "academic_year",
        "semester",
        "exam_type",
        "status",
        "is_published",
    )

    list_filter = (
        "status",
        "is_published",
        "semester",
        "academic_year",
        "exam_type",
    )

    search_fields = (
        "title",
        "assignment__teacher__user__username",
        "assignment__teacher__user__first_name",
        "assignment__teacher__user__last_name",
        "assignment__subject__name",
        "assignment__classroom__name",
    )


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "exam",
        "question_type",
        "mark",
    )
    list_filter = (
        "question_type",
        "exam",
    )
    search_fields = (
        "question_text",
        "exam__title",
    )


@admin.register(ExamAttempt)
class ExamAttemptAdmin(admin.ModelAdmin):
    list_display = (
        "student",
        "exam",
        "started_at",
        "submitted",
        "submitted_at",
    )
    list_filter = (
        "submitted",
        "exam",
    )


@admin.register(StudentAnswer)
class StudentAnswerAdmin(admin.ModelAdmin):
    list_display = (
        "attempt",
        "question",
        "is_correct",
        "mark_obtained",
    )
    list_filter = ("is_correct",)


@admin.register(ExamResult)
class ExamResultAdmin(admin.ModelAdmin):
    list_display = (
        "student",
        "exam",
        "total_mark",
        "percentage",
        "grade",
        "status",
        "rank",
    )
    list_filter = (
        "status",
        "grade",
        "exam",
    )

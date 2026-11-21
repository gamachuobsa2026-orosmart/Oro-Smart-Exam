from django.db import models
from accounts.models import User
from school.models import Subject, ClassRoom


class TeacherAssistant(models.Model):
    teacher = models.OneToOneField(User, on_delete=models.CASCADE, related_name="teacher_assistant")
    qualification = models.CharField(max_length=200)
    specialization = models.CharField(max_length=200)
    phone = models.CharField(max_length=50, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.teacher.username


class LessonPlan(models.Model):
    PLAN_TYPES = (("DAILY", "Daily"), ("ANNUAL", "Annual"))
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, related_name="lesson_plans")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE)
    classroom = models.ForeignKey(ClassRoom, on_delete=models.CASCADE)
    section = models.CharField(max_length=100, blank=True)
    topic = models.CharField(max_length=200)
    objective = models.TextField()
    teaching_method = models.TextField(blank=True)
    learning_activity = models.TextField(blank=True)
    assessment = models.TextField(blank=True)
    date = models.DateField(null=True, blank=True)
    plan_type = models.CharField(max_length=10, choices=PLAN_TYPES, default="DAILY")
    academic_year = models.CharField(max_length=30, blank=True)
    week_periods = models.PositiveIntegerField(default=0)
    annual_periods = models.PositiveIntegerField(default=0)
    period_duration = models.PositiveIntegerField(default=45)
    sub_topic = models.CharField(max_length=200, blank=True)
    phases = models.TextField(blank=True)
    teacher_activity = models.TextField(blank=True)
    student_activity = models.TextField(blank=True)
    teaching_aids = models.TextField(blank=True)
    prior_knowledge = models.TextField(blank=True)
    homework = models.TextField(blank=True)
    reflection = models.TextField(blank=True)
    competency = models.TextField(blank=True)

    # Approval / signature footer
    teacher_date = models.DateField(null=True, blank=True)
    teacher_signature = models.CharField(max_length=255, blank=True)
    dept_head_date = models.DateField(null=True, blank=True)
    dept_head_signature = models.CharField(max_length=255, blank=True)
    vda_date = models.DateField(null=True, blank=True)
    vda_signature = models.CharField(max_length=255, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.topic


class AnnualLessonPlan(models.Model):
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, related_name="annual_lesson_plans")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE)
    classroom = models.ForeignKey(ClassRoom, on_delete=models.CASCADE)
    school_name = models.CharField(max_length=255, blank=True)
    academic_year = models.CharField(max_length=30)
    number_of_periods_year = models.PositiveIntegerField(default=0)
    number_of_periods_week = models.PositiveIntegerField(default=0)
    period_duration = models.PositiveIntegerField(default=45)
    general_objectives = models.TextField()
    units_topics = models.TextField(blank=True)
    methodology = models.TextField(blank=True)
    resources = models.TextField(blank=True)
    evaluation = models.TextField(blank=True)

    material_file = models.FileField(
        upload_to="annual_lesson_materials/",
        blank=True,
        null=True,
    )
    material_text = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)


class DOWPlan(models.Model):
    teacher = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="dow_plans",
    )

    teacher_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
    )

    # DB-linked professional profile
    subject = models.ForeignKey(
        "school.Subject",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dow_plans",
    )

    classroom = models.ForeignKey(
        "school.ClassRoom",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dow_plans",
    )

    academic_year_obj = models.ForeignKey(
        "school.AcademicYear",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dow_plans",
    )

    # Kept for compatibility with existing DOW records.
    academic_year = models.CharField(max_length=30)

    # DOW coordinator name stored with the DOW plan.
    # This keeps the generated DOW/PDF linked to DB data.
    dow_coordinator_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
    )

    # Selected DOW document language:
    # om = Afaan Oromoo, en = English, am = አማርኛ
    language = models.CharField(
        max_length=2,
        choices=(
            ("om", "Afaan Oromoo"),
            ("en", "English"),
            ("am", "አማርኛ"),
        ),
        default="om",
    )

    # DOW priorities / mata-duree
    priority_issue = models.TextField()
    priority_issue_2 = models.TextField(blank=True)
    priority_issue_3 = models.TextField(blank=True)

    desired_change = models.TextField()
    participants = models.TextField(blank=True)
    responsible_people = models.TextField(blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    place = models.CharField(max_length=255, blank=True)
    resources = models.TextField(blank=True)
    baseline_strength = models.TextField(blank=True)
    improvement_need = models.TextField(blank=True)
    recommendation = models.TextField(blank=True)

    # AI-generated complete DOW sections.
    ai_overview = models.TextField(blank=True)
    ai_monthly_plan = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)


class DOWActivity(models.Model):
    plan = models.ForeignKey(
        DOWPlan,
        on_delete=models.CASCADE,
        related_name="activities",
    )

    serial_no = models.PositiveIntegerField(default=1)

    # One activity belongs to one of the three DOW priority modules.
    module_no = models.PositiveIntegerField(default=1)

    activity_type = models.CharField(max_length=255)
    timeframe = models.CharField(max_length=255, blank=True)

    objective = models.TextField()
    expected_change = models.TextField(blank=True)

    indicator = models.TextField(blank=True)
    baseline = models.TextField(blank=True)
    target = models.TextField(blank=True)
    means_of_verification = models.TextField(blank=True)

    participants = models.TextField(blank=True)
    responsible = models.TextField(blank=True)

    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    # Clock time for monthly DOW implementation.
    # Separate from start_date/end_date so existing DOW dates remain intact.
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)

    hours = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=0,
    )

    evidence = models.TextField(blank=True)

    implementation_status = models.CharField(
        max_length=20,
        default="PLANNED",
        choices=(
            ("PLANNED", "Planned"),
            ("IN_PROGRESS", "In progress"),
            ("COMPLETED", "Completed"),
            ("DELAYED", "Delayed"),
        ),
    )

    actual_result = models.TextField(blank=True)
    reflection = models.TextField(blank=True)


class DOWMonthlyImplementation(models.Model):
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, related_name="dow_monthly_reports")
    plan = models.ForeignKey(DOWPlan, on_delete=models.CASCADE, related_name="monthly_reports")
    month = models.CharField(max_length=30)

    # Implementation period is selected here, not in the annual DOW plan.
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    planned_count = models.PositiveIntegerField(default=0)
    completed_count = models.PositiveIntegerField(default=0)
    planned_hours = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    completed_hours = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    achievement_percent = models.FloatField(default=0)
    evidence = models.TextField(blank=True)
    challenges = models.TextField(blank=True)
    corrective_action = models.TextField(blank=True)
    supervisor_comment = models.TextField(blank=True)
    activity_entries = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        self.achievement_percent = round((self.completed_count / self.planned_count) * 100, 2) if self.planned_count else 0
        super().save(*args, **kwargs)


class TeacherMonthlyWork(models.Model):
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, related_name="monthly_work_reports")
    month = models.CharField(max_length=30)
    teaching_periods = models.PositiveIntegerField(default=0)
    lesson_plans_completed = models.PositiveIntegerField(default=0)
    exams_prepared = models.PositiveIntegerField(default=0)
    assessments_marked = models.PositiveIntegerField(default=0)
    student_support_sessions = models.PositiveIntegerField(default=0)
    parent_contacts = models.PositiveIntegerField(default=0)
    attendance_followups = models.PositiveIntegerField(default=0)
    cpd_hours = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    dow_activities_completed = models.PositiveIntegerField(default=0)
    achievements = models.TextField(blank=True)
    challenges = models.TextField(blank=True)
    next_month_plan = models.TextField(blank=True)
    evidence = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class CPD(models.Model):
    STATUS = (("Pending", "Pending"), ("Completed", "Completed"))
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, related_name="cpds")
    title = models.CharField(max_length=200)
    description = models.TextField()
    month = models.CharField(max_length=50)
    hours = models.IntegerField(default=0)
    status = models.CharField(max_length=50, choices=STATUS, default="Pending")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


class CPDReport(models.Model):
    teacher = models.ForeignKey(User, on_delete=models.CASCADE)
    month = models.CharField(max_length=50)
    completed_cpd = models.IntegerField(default=0)
    total_hours = models.IntegerField(default=0)
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("teacher", "month")

# ============================================================
# ACADEMIC CALENDAR / TEXTBOOK / TEACHER GUIDE
# Used as source context for AI Annual Lesson Plan generation.
# ============================================================

class AcademicCalendar(models.Model):
    SEMESTER_CHOICES = (
        ("I", "Semester I"),
        ("II", "Semester II"),
    )

    academic_year = models.CharField(max_length=30)
    semester = models.CharField(
        max_length=10,
        choices=SEMESTER_CHOICES,
        default="I",
    )
    month = models.CharField(max_length=30, blank=True)
    week = models.CharField(max_length=30, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    teaching_days = models.PositiveIntegerField(default=0)
    teaching_periods = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["academic_year", "semester", "start_date", "id"]

    def __str__(self):
        return f"{self.academic_year} - {self.semester} - {self.title}"


class Textbook(models.Model):
    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        related_name="professional_textbooks",
    )
    grade = models.CharField(max_length=100, blank=True)
    title = models.CharField(max_length=255)
    authors = models.CharField(max_length=255, blank=True)
    edition = models.CharField(max_length=100, blank=True)
    academic_year = models.CharField(max_length=30, blank=True)
    unit = models.CharField(max_length=100, blank=True)
    chapter = models.CharField(max_length=100, blank=True)
    content = models.TextField(blank=True)
    page_range = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["subject__name", "grade", "unit", "chapter", "id"]

    def __str__(self):
        return self.title


class TeacherGuide(models.Model):
    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        related_name="professional_teacher_guides",
    )
    grade = models.CharField(max_length=100, blank=True)
    academic_year = models.CharField(max_length=30, blank=True)
    title = models.CharField(max_length=255)
    unit = models.CharField(max_length=100, blank=True)
    topic = models.CharField(max_length=255, blank=True)
    guidance = models.TextField(blank=True)
    competencies = models.TextField(blank=True)
    suggested_methods = models.TextField(blank=True)
    suggested_aids = models.TextField(blank=True)
    assessment_guidance = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = [
            "subject__name",
            "grade",
            "unit",
            "topic",
            "id",
        ]

    def __str__(self):
        return self.title

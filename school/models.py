from django.db import models
from django.core.validators import RegexValidator
from accounts.models import User


# =========================
# ACADEMIC YEAR
# =========================

class AcademicYear(models.Model):

    school = models.ForeignKey(
        "school.School", on_delete=models.PROTECT,
        null=True, blank=True, related_name="academic_years",
    )


    name = models.CharField(
        max_length=50
    )

    start_date = models.DateField()

    end_date = models.DateField()

    is_active = models.BooleanField(
        default=False
    )

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("school", "name"),
            name="uniq_academic_year_name_per_school",
        )]

    def __str__(self):
        return self.name



# =========================
# SEMESTER
# =========================

class Semester(models.Model):

    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.CASCADE,
        related_name="semesters"
    )

    name = models.CharField(
        max_length=50
    )

    start_date = models.DateField()

    end_date = models.DateField()

    is_active = models.BooleanField(
        default=False
    )


    class Meta:
        unique_together = (
            "academic_year",
            "name",
        )


    def __str__(self):
        return f"{self.academic_year} - {self.name}"



# =========================
# SCHOOL
# =========================

class School(models.Model):

    school_name = models.CharField(
        max_length=200
    )

    motto = models.CharField(
        max_length=255,
        blank=True
    )

    logo = models.ImageField(
        upload_to="school/logo/",
        blank=True,
        null=True
    )

    stamp = models.ImageField(
        upload_to="school/stamp/",
        blank=True,
        null=True
    )

    principal = models.CharField(
        max_length=150,
        blank=True,
        default="N/A"
    )

    phone = models.CharField(
        max_length=30,
        blank=True
    )

    email = models.EmailField(
        blank=True
    )

    website = models.URLField(
        blank=True
    )

    address = models.TextField(
        blank=True
    )

    city = models.CharField(
        max_length=100,
        blank=True
    )

    country = models.CharField(
        max_length=100,
        default="Ethiopia"
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    APPROVAL_STATUS_CHOICES = (
        ("PENDING", "Pending"),
        ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
    )
    approval_status = models.CharField(
        max_length=20, choices=APPROVAL_STATUS_CHOICES,
        default="PENDING", db_index=True,
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    def __str__(self):
        return self.school_name



# =========================
# SCHOOL SETTING
# =========================

class SchoolSetting(models.Model):

    school = models.OneToOneField(
        School,
        on_delete=models.PROTECT,
        null=True,
        blank=True
    )

    logo = models.ImageField(
        upload_to="school/",
        null=True,
        blank=True
    )

    address = models.CharField(
        max_length=255,
        blank=True
    )

    phone = models.CharField(
        max_length=50,
        blank=True
    )

    email = models.EmailField(
        blank=True
    )

    document_header = models.CharField(
        max_length=500,
        blank=True,
        help_text="Optional professional document header text used on planning/report PDFs."
    )

    document_subheader = models.CharField(
        max_length=500,
        blank=True,
        help_text="Optional second header line used on planning/report PDFs."
    )

    document_footer = models.CharField(
        max_length=500,
        blank=True,
        help_text="Optional footer text used on planning/report PDFs."
    )

    vda_name = models.CharField(
        max_length=200,
        blank=True,
        help_text="Vice Director / VDA name used on professional document PDFs."
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )


    def __str__(self):
        return self.school.school_name if self.school else "School Setting"



# =========================
# GRADE
# =========================

class Grade(models.Model):

    school = models.ForeignKey(
        "school.School", on_delete=models.PROTECT,
        null=True, blank=True, related_name="grades",
    )

    name = models.CharField(
        max_length=50,
        validators=[
            RegexValidator(
                regex=r"^\d+$",
                message="Grade must contain numbers only.",
            )
        ],
    )
    description = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("school", "name"),
            name="uniq_grade_name_per_school",
        )]

    def __str__(self):
        return self.name

class Department(models.Model):

    school = models.ForeignKey(
        "school.School", on_delete=models.PROTECT,
        null=True, blank=True, related_name="departments",
    )


    name = models.CharField(
        max_length=100
    )

    head_name = models.CharField(
        max_length=150,
        blank=True,
        default="N/A"
    )

    description = models.TextField(
        blank=True
    )


    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("school", "name"),
            name="uniq_department_name_per_school",
        )]

    def __str__(self):
        return self.name



# =========================
# SUBJECT
# =========================

class Subject(models.Model):

    school = models.ForeignKey(
        "school.School", on_delete=models.PROTECT,
        null=True, blank=True, related_name="subjects",
    )


    department = models.ForeignKey(
        Department,
        on_delete=models.CASCADE,
        related_name="subjects",
        blank=True,
        null=True
    )

    name = models.CharField(
        max_length=100
    )

    code = models.CharField(
        max_length=20
    )

    credit = models.PositiveIntegerField(
        default=1
    )

    description = models.TextField(
        blank=True
    )


    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("school", "code"),
            name="uniq_subject_code_per_school",
        )]

    def __str__(self):
        return self.name



# =========================
# CLASS ROOM
# =========================

class ClassRoom(models.Model):
    school = models.ForeignKey(
        School,
        on_delete=models.PROTECT,
        related_name="classrooms",
        null=True,
        blank=True,
    )

    name = models.CharField(
        max_length=1,
        validators=[
            RegexValidator(
                regex=r"^[A-Za-z]$",
                message="Class must contain one letter only: A-Z.",
            )
        ],
    )

    grade = models.ForeignKey(
        Grade,
        on_delete=models.CASCADE,
        related_name="classrooms",
        null=True,
        blank=True,
    )

    homeroom_teacher = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="homeroom_classes",
    )

    department = models.CharField(
        max_length=100,
        blank=True,
        null=True,
    )

    capacity = models.PositiveIntegerField(default=50)

    description = models.TextField(blank=True)

    def __str__(self):
        if self.grade_id:
            return f"{self.grade.name}{self.name.upper()}"
        return self.name.upper()

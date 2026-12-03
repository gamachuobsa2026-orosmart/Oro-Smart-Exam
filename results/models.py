from django.db import models
from students.models import StudentProfile
from school.models import ClassRoom, Subject, AcademicYear, School


class StudentResult(models.Model):

    SEMESTER_CHOICES = [
        ("I", "Semester I"),
        ("II", "Semester II"),
    ]

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.CASCADE,
        related_name="results"
    )

    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        related_name="results"
    )

    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="student_results"
    )

    semester = models.CharField(
        max_length=10,
        choices=SEMESTER_CHOICES,
        default="I"
    )


    test1 = models.FloatField(default=0)
    test2 = models.FloatField(default=0)
    quiz = models.FloatField(default=0)

    mid1 = models.FloatField(default=0)
    mid2 = models.FloatField(default=0)

    assignment1 = models.FloatField(default=0)
    assignment2 = models.FloatField(default=0)

    final = models.FloatField(default=0)

    total = models.FloatField(default=0)


    def save(self,*args,**kwargs):

        self.total = (
            self.test1 +
            self.test2 +
            self.quiz +
            self.mid1 +
            self.mid2 +
            self.assignment1 +
            self.assignment2 +
            self.final
        )

        super().save(*args,**kwargs)


    def __str__(self):
        return f"{self.student}-{self.subject}"

class ResultFormula(models.Model):
    school = models.ForeignKey(
        School,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="result_formulas",
    )



    name = models.CharField(
        max_length=100
    )

    total_formula = models.TextField(
        help_text="Example: test1+test2+quiz+mid1+mid2+assignment1+assignment2+final"
    )

    status_formula = models.TextField(
        help_text="Example: total>=50"
    )

    pass_mark = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=50
    )

    is_active = models.BooleanField(
        default=True
    )


    def __str__(self):
        return self.name


class AcademicSelection(models.Model):

    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.CASCADE
    )

    classroom = models.ForeignKey(
        ClassRoom,
        on_delete=models.CASCADE
    )

    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE
    )

    semester = models.CharField(
        max_length=20,
        choices=[
            ("I", "Semester I"),
            ("II", "Semester II"),
        ],
        default="I"
    )

    def __str__(self):
        return f"{self.classroom} - {self.subject}"


class MarkList(models.Model):

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    student_name = models.CharField(
        max_length=150,
        blank=True,
        null=True
    )

    sex = models.CharField(
        max_length=20,
        blank=True,
        null=True
    )

    age = models.IntegerField(
        null=True,
        blank=True
    )

    classroom = models.ForeignKey(
        ClassRoom,
        on_delete=models.CASCADE
    )

    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE
    )

    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.CASCADE
    )

    semester = models.CharField(
        max_length=10,
        choices=[
            ("I", "Semester I"),
            ("II", "Semester II"),
        ],
        default="I"
    )


    # Continuous Assessment

    test1 = models.FloatField(
        default=0
    )

    test2 = models.FloatField(
        default=0
    )

    quiz = models.FloatField(
        default=0
    )

    assignment1 = models.FloatField(
        default=0
    )

    assignment2 = models.FloatField(
        default=0
    )

    mid = models.FloatField(
        default=0
    )

    final = models.FloatField(
        default=0
    )


    total = models.FloatField(
        default=0
    )


    submitted = models.BooleanField(
        default=False
    )


    transferred = models.BooleanField(
        default=False
    )


    created_at = models.DateTimeField(
        auto_now_add=True
    )


    updated_at = models.DateTimeField(
        auto_now=True
    )


    def calculate_total(self):

        self.total = (
            self.test1 +
            self.test2 +
            self.quiz +
            self.assignment1 +
            self.assignment2 +
            self.mid +
            self.final
        )

        return self.total



    def save(self, *args, **kwargs):

        self.calculate_total()

        super().save(*args, **kwargs)



    def __str__(self):

        return (
            f"{self.student} - "
            f"{self.subject} - "
            f"{self.semester}"
        )


class Roster(models.Model):

    SEMESTER_CHOICES = [
        ("I", "Semester I"),
        ("II", "Semester II"),
        ("ANNUAL", "Annual"),
    ]

    classroom = models.ForeignKey(
        ClassRoom,
        on_delete=models.CASCADE
    )

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.CASCADE
    )
    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="rosters"
    )

    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.CASCADE
    )

    semester = models.CharField(
        max_length=10,
        choices=SEMESTER_CHOICES,
        default="I"
    )

    total = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=0
    )

    average = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=0
    )

    rank_sem1 = models.IntegerField(
        default=0
    )

    rank_sem2 = models.IntegerField(
        default=0
    )

    rank_annual = models.IntegerField(
        default=0
    )

    status = models.CharField(
        max_length=50,
        default="Pending"
    )

    def __str__(self):
        return (
            f"{self.student} - "
            f"{self.classroom} - "
            f"{self.academic_year} - "
            f"{self.semester}"
        )  



class ReportCard(models.Model):

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.CASCADE
    )

    classroom = models.ForeignKey(
        ClassRoom,
        on_delete=models.CASCADE
    )

    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE
    )

    semester1 = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0
    )

    semester2 = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0
    )

    total = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0
    )

    conduct = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    comment = models.TextField(
        blank=True,
        null=True
    )

    approved = models.BooleanField(
        default=False
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )


    def __str__(self):
        return f"{self.student}-{self.subject}"

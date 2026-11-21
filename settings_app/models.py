from django.db import models
from school.models import AcademicYear


class AcademicSetting(models.Model):

    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.CASCADE,
        related_name="academic_settings"
    )

    semester = models.CharField(
        max_length=20,
        choices=[
            ("I", "Semester I"),
            ("II", "Semester II"),
        ],
        default="I"
    )

    is_current = models.BooleanField(
        default=True
    )


    def save(self, *args, **kwargs):

        if self.is_current:
            AcademicSetting.objects.filter(
                academic_year__school_id=self.academic_year.school_id
            ).exclude(
                id=self.id
            ).update(
                is_current=False
            )

        super().save(*args, **kwargs)


    def __str__(self):
        return f"{self.academic_year} - {self.semester}"



class ResultFormula(models.Model):

    name = models.CharField(
        max_length=100,
        default="Default Formula"
    )

    total_formula = models.TextField(
        default="test1+test2+quiz+mid+assignment1+assignment2+final"
    )

    status_formula = models.TextField(
        default="total>=50"
    )

    pass_mark = models.FloatField(
        default=50
    )
    pass_text = models.CharField(
        max_length=50,
        default="Promoted"
    )

    fail_text = models.CharField(
        max_length=50,
        default="Detained"
    )

    incomplete_text = models.CharField(
        max_length=50,
        default="Incomplete"
    )

    is_active = models.BooleanField(
        default=True
    )


    def __str__(self):
        return self.name

from django.db import models

from accounts.models import User

from school.models import ClassRoom



class StudentProfile(models.Model):

    school = models.ForeignKey(
        "school.School", on_delete=models.PROTECT,
        null=True, blank=True, related_name="student_profiles",
    )



    user = models.OneToOneField(

        User,

        on_delete=models.CASCADE,

        related_name="student_profile"

    )


    student_id = models.CharField(

        max_length=50

    )
    system_code = models.CharField(
        max_length=30,
        unique=True,
        null=True,
        blank=True,
    )



    classroom = models.ForeignKey(

        ClassRoom,

        on_delete=models.SET_NULL,

        null=True,

        blank=True,

        related_name="students"

    )


    photo = models.ImageField(

        upload_to="students/",

        blank=True,

        null=True

    )


    parent_name = models.CharField(

        max_length=200,

        blank=True,

        null=True

    )


    parent_phone = models.CharField(

        max_length=50,

        blank=True,

        null=True

    )

    parent_email = models.EmailField(
        blank=True,
        null=True,
    )

    emergency_contact = models.CharField(
        max_length=100,
        blank=True,
        null=True,
    )

    blood_group = models.CharField(
        max_length=5,
        blank=True,
        null=True,
    )

    admission_date = models.DateField(
        auto_now_add=True,
    )

    remark = models.TextField(
        blank=True,
        null=True,
    )
    address = models.TextField(

        blank=True,

        null=True

    )


    date_of_birth = models.DateField(

        blank=True,

        null=True

    )


    gender = models.CharField(

        max_length=20,

        blank=True,

        null=True

    )


    is_active = models.BooleanField(

        default=True

    )


    created_at = models.DateTimeField(

        auto_now_add=True

    )


    updated_at = models.DateTimeField(

        auto_now=True

    )

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("school", "student_id"),
            name="uniq_student_id_per_school",
        )]

    @property
    def age(self):
        from datetime import date

        if not self.date_of_birth:
            return ""

        today = date.today()

        age = today.year - self.date_of_birth.year

        if (today.month, today.day) < (
            self.date_of_birth.month,
            self.date_of_birth.day,
        ):
            age -= 1

        return age

    def __str__(self):
        return (
            self.student_id
            + " - "
            + self.user.username
        )

    @property
    def full_name(self):
        return self.user.get_full_name() or self.user.username

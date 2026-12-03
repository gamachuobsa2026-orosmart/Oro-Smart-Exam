from django.db import migrations
from django.utils import timezone


PILOT_SCHOOL_NAME = "Ambo University Special Secondary School"
REQUIRED_CLASSROOMS = ("A", "B", "C", "D")


def related_count(obj):
    total = 0
    for relation in obj._meta.related_objects:
        accessor = relation.get_accessor_name()
        if not accessor:
            continue
        manager = getattr(obj, accessor, None)
        if manager is not None:
            total += manager.count()
    return total


def prepare_pilot_school(apps, schema_editor):
    db = schema_editor.connection.alias

    School = apps.get_model("school", "School")
    Department = apps.get_model("school", "Department")
    Grade = apps.get_model("school", "Grade")
    Subject = apps.get_model("school", "Subject")
    AcademicYear = apps.get_model("school", "AcademicYear")
    ClassRoom = apps.get_model("school", "ClassRoom")
    SchoolSetting = apps.get_model("school", "SchoolSetting")

    # 1. Pilot school uumi ykn kan jiru mirkaneessi.
    school = (
        School.objects.using(db)
        .filter(school_name=PILOT_SCHOOL_NAME)
        .order_by("pk")
        .first()
    )

    if school is None:
        school = School.objects.using(db).create(
            school_name=PILOT_SCHOOL_NAME,
            approval_status="APPROVED",
            approved_at=timezone.now(),
            rejection_reason="",
        )
    else:
        school.approval_status = "APPROVED"
        if school.approved_at is None:
            school.approved_at = timezone.now()
        school.rejection_reason = ""
        school.save(
            using=db,
            update_fields=[
                "approval_status",
                "approved_at",
                "rejection_reason",
            ],
        )

    # 2. Department, Subject fi AcademicYear keessatti
    # maqaa/code wal-fakkaataa school tokko keessatti hin uumamin.
    for Model, field_name in (
        (Department, "name"),
        (Subject, "code"),
        (AcademicYear, "name"),
    ):
        for obj in Model.objects.using(db).filter(school__isnull=True):
            value = getattr(obj, field_name)
            collision = Model.objects.using(db).filter(
                school_id=school.pk,
                **{field_name: value},
            ).exists()

            if collision:
                raise RuntimeError(
                    f"{Model.__name__} collision: {field_name}={value!r}. "
                    "Migration dhaabbate; data hin haqamne."
                )

        Model.objects.using(db).filter(
            school__isnull=True
        ).update(school_id=school.pk)

    # 3. Grade duplicate: kan school waliin jiru hambisi.
    # Kan school hin qabne garuu maqaan isaa kan jiru waliin
    # wal-fakkaatu, yoo references hin qabne qofa haqi.
    for orphan in list(
        Grade.objects.using(db).filter(school__isnull=True).order_by("pk")
    ):
        existing = Grade.objects.using(db).filter(
            school_id=school.pk,
            name=orphan.name,
        ).order_by("pk").first()

        if existing:
            if related_count(orphan):
                raise RuntimeError(
                    f"Duplicate Grade {orphan.name!r} (ID {orphan.pk}) "
                    "has related records. Migration dhaabbate; "
                    "records hin haqamne."
                )
            orphan.delete(using=db)
        else:
            orphan.school_id = school.pk
            orphan.save(using=db, update_fields=["school"])

    # 4. Grade hafan school kanaaf ramadi.
    Grade.objects.using(db).filter(
        school__isnull=True
    ).update(school_id=school.pk)

    # 5. Classroom school hin qabne pilot school'itti ramadi.
    ClassRoom.objects.using(db).filter(
        school__isnull=True
    ).update(school_id=school.pk)

    # 6. Grade 9, 10, 11, 12 mirkaneessi.
    grades = {}
    for grade_name in ("9", "10", "11", "12"):
        grade = Grade.objects.using(db).filter(
            school_id=school.pk,
            name=grade_name,
        ).order_by("pk").first()

        if grade is None:
            grade = Grade.objects.using(db).create(
                school_id=school.pk,
                name=grade_name,
                description="",
            )

        grades[grade_name] = grade

    # 7. Classroom A-D keessatti duplicate yoo jiraate,
    # kan ID xiqqaa hambisi. Kan biraa references yoo qabaate
    # hin haqu; migration dhaabbata.
    for grade_name, grade in grades.items():
        for room_name in REQUIRED_CLASSROOMS:
            rooms = list(
                ClassRoom.objects.using(db).filter(
                    school_id=school.pk,
                    grade_id=grade.pk,
                    name=room_name,
                ).order_by("pk")
            )

            if rooms:
                keeper = rooms[0]

                for duplicate in rooms[1:]:
                    if related_count(duplicate):
                        raise RuntimeError(
                            f"Duplicate Classroom {grade_name}-{room_name} "
                            f"(ID {duplicate.pk}) has related records. "
                            "Migration dhaabbate; records hin haqamne."
                        )
                    duplicate.delete(using=db)

            else:
                ClassRoom.objects.using(db).create(
                    school_id=school.pk,
                    grade_id=grade.pk,
                    name=room_name,
                    capacity=50,
                    description="",
                )

    # 8. SchoolSetting hin qabne qofa ramadi.
    unassigned_settings = SchoolSetting.objects.using(db).filter(
        school__isnull=True
    )
    if unassigned_settings.count() > 1:
        raise RuntimeError(
            "Multiple unassigned SchoolSetting records found. "
            "Migration dhaabbate; data hin haqamne."
        )

    if unassigned_settings.exists():
        if SchoolSetting.objects.using(db).filter(
            school_id=school.pk
        ).exists():
            raise RuntimeError(
                "Pilot school already has a SchoolSetting and another "
                "unassigned setting exists. Manual review required."
            )
        unassigned_settings.update(school_id=school.pk)


class Migration(migrations.Migration):

    dependencies = [
        ("school", "0017_prepare_pilot_school"),
    ]

    # Initial school data is imported from postgres_initial_data.json.
    # Do not create or modify records during this migration.
    operations = [
        migrations.RunPython(
            migrations.RunPython.noop,
            migrations.RunPython.noop,
        ),
    ]

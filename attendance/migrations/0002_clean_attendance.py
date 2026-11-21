from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone

def remove_duplicate_attendance(apps, schema_editor):
    Attendance = apps.get_model("attendance", "Attendance")
    seen = set()
    for row in Attendance.objects.order_by("id"):
        key = (row.student_id, row.date)
        if key in seen:
            row.delete()
        else:
            seen.add(key)


class Migration(migrations.Migration):
    dependencies = [("attendance", "0001_initial")]
    operations = [
        migrations.RunPython(remove_duplicate_attendance, migrations.RunPython.noop),
        migrations.AlterField(model_name="attendance", name="date", field=models.DateField(default=django.utils.timezone.localdate)),
        migrations.AlterField(model_name="attendance", name="classroom", field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="attendance_records", to="school.classroom")),
        migrations.AddConstraint(model_name="attendance", constraint=models.UniqueConstraint(fields=("student", "date"), name="unique_student_attendance_day")),
    ]

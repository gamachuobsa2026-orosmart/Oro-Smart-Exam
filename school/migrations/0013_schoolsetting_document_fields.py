from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("school", "0005_schoolsetting") if False else ("school", "0012_classroom_department") ]

    operations = [
        migrations.AddField(
            model_name="schoolsetting",
            name="document_header",
            field=models.CharField(blank=True, max_length=500, help_text="Optional professional document header text used on planning/report PDFs."),
        ),
        migrations.AddField(
            model_name="schoolsetting",
            name="document_subheader",
            field=models.CharField(blank=True, max_length=500, help_text="Optional second header line used on planning/report PDFs."),
        ),
        migrations.AddField(
            model_name="schoolsetting",
            name="document_footer",
            field=models.CharField(blank=True, max_length=500, help_text="Optional footer text used on planning/report PDFs."),
        ),
    ]

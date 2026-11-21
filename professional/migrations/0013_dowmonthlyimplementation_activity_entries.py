from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("professional", "0012_dowmonthlyimplementation_end_date_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="dowmonthlyimplementation",
            name="activity_entries",
            field=models.JSONField(default=dict, blank=True),
        ),
    ]

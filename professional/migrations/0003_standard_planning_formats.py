from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("professional", "0002_teacherassistant_planning")]

    operations = [
        migrations.AddField(
            model_name="lessonplan", name="prior_knowledge",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="lessonplan", name="homework",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="lessonplan", name="reflection",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="lessonplan", name="competency",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="dowactivity", name="indicator",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="dowactivity", name="baseline",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="dowactivity", name="target",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="dowactivity", name="means_of_verification",
            field=models.TextField(blank=True),
        ),
    ]

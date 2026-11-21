from django.db import migrations, models
from django.conf import settings


class Migration(migrations.Migration):

    dependencies = [
        ('exams', '0002_assessmenttype_exam_assessment_type'),
    ]

    operations = [
        migrations.AddField(
            model_name='studentanswer',
            name='student',
            field=models.ForeignKey(
                on_delete=models.CASCADE,
                to=settings.AUTH_USER_MODEL,
            ),
        ),

        migrations.AddField(
            model_name='examresult',
            name='submitted_at',
            field=models.DateTimeField(auto_now_add=True),
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('results', '0016_marklist_age_marklist_sex_marklist_student_name_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='studentresult',
            name='mid2',
            field=models.FloatField(default=0),
        ),
    ]

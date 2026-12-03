from django.shortcuts import (
    render,
    redirect,
    get_object_or_404
)

from school.models import (
    Subject,
    Grade,
    ClassRoom,
    SchoolSetting,
    AcademicYear,
)

from results.models import ResultFormula

from .models import (
    AcademicSetting,
)

from .forms import (
    SubjectForm,
    GradeForm,
    ClassRoomForm,
    SchoolSettingForm,
    AcademicSettingForm,
    AcademicYearForm,
    ResultFormulaForm,
)


def settings_home(request):
    """
    Legacy settings endpoint disabled.
    Use school.scoped_settings.simple_school_settings instead.
    """
    from django.http import HttpResponseForbidden

    return HttpResponseForbidden(
        "This legacy settings endpoint is disabled."
    )

from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from accounts.decorators import admin_required
from .models import Subject
from .forms import SubjectForm


@admin_required
def subjects_page(request):
    if request.method == "POST":
        subject_id = request.POST.get("subject_id")

        if subject_id:
            subject = get_object_or_404(Subject, id=subject_id)
            form = SubjectForm(request.POST, instance=subject)
        else:
            form = SubjectForm(request.POST)

        if form.is_valid():
            form.save()

        return redirect("subjects-page")

    form = SubjectForm()
    subjects = Subject.objects.all().order_by("name")

    return render(
        request,
        "school/subjects.html",
        {"form": form, "subjects": subjects},
    )


@admin_required
def subject_edit(request, pk):
    subject = get_object_or_404(Subject, pk=pk)

    if request.method == "POST":
        form = SubjectForm(request.POST, instance=subject)

        if form.is_valid():
            form.save()
            return redirect("subjects-page")
    else:
        form = SubjectForm(instance=subject)

    subjects = Subject.objects.all().order_by("name")

    return render(
        request,
        "school/subjects.html",
        {
            "form": form,
            "subjects": subjects,
            "editing": subject,
        },
    )


@admin_required
@require_POST
def subject_delete(request, pk):
    subject = get_object_or_404(Subject, pk=pk)
    subject.delete()
    return redirect("subjects-page")

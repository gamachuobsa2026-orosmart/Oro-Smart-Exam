from django.shortcuts import (
    render,
    redirect,
    get_object_or_404,
)

from .forms import SelectionForm

from .models import (
    StudentResult,
    MarkList,
    Roster,
    ReportCard,
)

from students.models import StudentProfile

from school.models import (
    ClassRoom,
    Subject,
    School,
)

from math import ceil
from django.http import HttpResponse
from django.template.loader import get_template

from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from django.contrib.auth.decorators import login_required, user_passes_test
from teachers.models import TeacherAssignment
# ==========================
# PERMISSION CHECK
# ==========================

def is_teacher_or_admin(user):

    return (
        user.is_staff
        or user.is_superuser
        or hasattr(user, "teacher_profile")
    )



def is_student(user):

    return hasattr(
        user,
        "student_profile"
    )
# ==========================
# MAIN SELECTION PAGE
# ==========================
def result_selection(request):

    form = SelectionForm(request.POST or None)

    if request.method == "POST":

        if form.is_valid():

            request.session["academic_year"] = form.cleaned_data["academic_year"].id
            request.session["grade"] = form.cleaned_data["grade"].id
            request.session["classroom"] = form.cleaned_data["classroom"].id
            request.session["subject"] = form.cleaned_data["subject"].id
            request.session["semester"] = form.cleaned_data["semester"]
            request.session["assessment"] = form.cleaned_data["assessment"].id

            action = form.cleaned_data["action"]

            if action == "marklist":
                return redirect("marklist")

            elif action == "roster":
                return redirect("roster")

            elif action == "reportcard":
                return redirect("reportcard")

    return render(
        request,
        "results/selection.html",
        {"form": form},
   )
# ==========================
# SEMESTER ROSTER
# ==========================
@login_required
@user_passes_test(is_teacher_or_admin)
def roster(request):

    classroom_id = request.session.get("classroom")
    academic_year_id = request.session.get("academic_year")
    semester = request.session.get("semester")


    classroom = get_object_or_404(
        ClassRoom,
        id=classroom_id
    )


    students = StudentProfile.objects.filter(
        classroom=classroom,
        is_active=True
    )


    subjects = Subject.objects.all()


    roster_data = []



    for student in students:


        results = StudentResult.objects.filter(

            student=student,

            semester=semester,

            subject__in=subjects

        ).select_related(
            "subject"
        )



        subject_marks = {}

        total = 0

        count = 0



        for result in results:


            subject_marks[result.subject.name] = result.total


            total += float(result.total)

            count += 1



        average = 0


        if count > 0:

            average = round(
                total / count,
                2
            )



        status = "PROMOTED"


        if average < 50:

            status = "DETAINED"



        roster_data.append({

            "student": student,

            "subjects": subject_marks,

            "total": round(total,2),

            "average": average,

            "status": status,

        })




    # RANK

    roster_data = sorted(

        roster_data,

        key=lambda x:x["average"],

        reverse=True

    )



    for rank,item in enumerate(
        roster_data,
        start=1
    ):

        item["rank"] = rank




    return render(

        request,

        "results/roster.html",

        {

            "roster": roster_data,

            "classroom": classroom,

            "subjects": subjects,

            "semester": semester,

            "academic_year": "2018 E.C",

        }

    )

# ==========================
# OFFICIAL REPORT CARD
# ==========================
@login_required
def reportcard(request):

    if not (
        request.user.is_staff
        or request.user.is_superuser
    ):

        student = request.user.student_profile

    else:

        student_id = request.GET.get("student")

        student = get_object_or_404(
            StudentProfile,
            id=student_id
        )

    classroom = student.classroom

    subjects = Subject.objects.all()


    report_data = []

    total = 0
    count = 0


    # Subject hunda irratti
    for subject in subjects:

        sem1_result = StudentResult.objects.filter(
            student=student,
            subject=subject,
            semester="I"
        ).first()


        sem2_result = StudentResult.objects.filter(
            student=student,
            subject=subject,
            semester="II"
        ).first()


        sem1 = 0
        sem2 = 0


        if sem1_result:
            sem1 = float(
                sem1_result.total
            )


        if sem2_result:
            sem2 = float(
                sem2_result.total
            )


        average = round(
            (sem1 + sem2) / 2,
            2
        )


        report_data.append({

            "subject": subject,

            "sem1": sem1,

            "sem2": sem2,

            "average": average,

        })


        total += average

        count += 1



    overall_average = 0

    if count:
        overall_average = round(
            total / count,
            2
        )



    # Grade adjustable booda GradeRule irraa fudhachuu ni dandeenya
    if overall_average >= 90:
        grade = "A+"

    elif overall_average >= 80:
        grade = "A"

    elif overall_average >= 70:
        grade = "B"

    elif overall_average >= 60:
        grade = "C"

    elif overall_average >= 50:
        grade = "D"

    else:
        grade = "F"



    status = "PROMOTED"

    if overall_average < 50:
        status = "REPEAT"



    # Recommendation
    def recommendation(mark):

        if mark >= 90:

            return (
                "Barataan bu'aa olaanaa galmeesseera. "
                "Hojii gaarii kana itti fufsiisuu qaba."
            )


        elif mark >= 80:

            return (
                "Barataan hojii baay'ee gaarii hojjechaa jira. "
                "Cimina isaa itti fufsiisuu qaba."
            )


        elif mark >= 70:

            return (
                "Barataan hojii gaarii qaba. "
                "Fooyya'iinsa dabalataa argachuuf haa cimu."
            )


        elif mark >= 50:

            return (
                "Barataan qabxii darbaa argateera. "
                "Dubbisuu fi shaakala isaa haa cimsu."
            )


        else:

            return (
                "Barataan deeggarsa dabalataa barbaada. "
                "Barsiisaa fi maatiin waliin hojjechuu qabu."
            )



    sem1_average = 0
    sem2_average = 0


    if count:

        sem1_average = round(
            sum(
                x["sem1"]
                for x in report_data
            ) / count,
            2
        )


        sem2_average = round(
            sum(
                x["sem2"]
                for x in report_data
            ) / count,
            2
        )



    # RANK
    rank = 0

    students = StudentProfile.objects.filter(
        classroom=classroom,
        is_active=True
    )


    ranking = []


    for s in students:

        marks = []


        for subject in subjects:

            sem1 = StudentResult.objects.filter(
                student=s,
                subject=subject,
                semester="I"
            ).first()


            sem2 = StudentResult.objects.filter(
                student=s,
                subject=subject,
                semester="II"
            ).first()


            m1 = float(sem1.total) if sem1 else 0

            m2 = float(sem2.total) if sem2 else 0


            marks.append(
                (m1 + m2) / 2
            )


        avg = 0

        if marks:
            avg = sum(marks) / len(marks)


        ranking.append({

            "student": s,

            "average": avg

        })



    ranking = sorted(
        ranking,
        key=lambda x:x["average"],
        reverse=True
    )


    for number,item in enumerate(
        ranking,
        start=1
    ):

        if item["student"].id == student.id:

            rank = number

            break



    school = School.objects.first()



    next_class = ""

    if classroom:

        next_class = (
            f"Grade {int(classroom.grade)+1}"
        )



    context = {

        "school": school,

        "student": student,

        "classroom": classroom,

        "results": report_data,

        "total": round(total,2),

        "average": overall_average,

        "grade": grade,

        "status": status,

        "rank": rank,

        "academic_year": "2018 E.C",

        "next_class": next_class,

        "recommendation_sem1":
            recommendation(sem1_average),

        "recommendation_sem2":
            recommendation(sem2_average),

    }


    return render(
        request,
        "results/reportcard.html",
        context
    )


# ==========================
# MARKLIST ENTRY
# ==========================

@login_required
@user_passes_test(is_teacher_or_admin)
def marklist(request):

    academic_year_id = request.session.get("academic_year")
    semester = request.session.get("semester")


    # ==========================
    # TEACHER ASSIGNMENT CHECK
    # ==========================

    teacher_assignment = None

    if hasattr(request.user, "teacher_profile"):

        teacher = request.user.teacher_profile


        teacher_assignment = TeacherAssignment.objects.filter(
            teacher=teacher,
            is_active=True
        ).first()



    # ==========================
    # CLASSROOM AND SUBJECT
    # ==========================

    if teacher_assignment:

        classroom = teacher_assignment.classroom
        subject = teacher_assignment.subject


    else:

        classroom_id = request.session.get(
            "classroom"
        )

        subject_id = request.session.get(
            "subject"
        )


        classroom = get_object_or_404(
            ClassRoom,
            id=classroom_id
        )


        subject = get_object_or_404(
            Subject,
            id=subject_id
        )



    # ==========================
    # STUDENT AUTO LOAD
    # ==========================

    students = StudentProfile.objects.filter(

        classroom=classroom,

        is_active=True

    )



    # ==========================
    # POST ACTION
    # ==========================

    if request.method == "POST":


        action = request.POST.get(
            "action"
        )


        # DELETE

        if action == "delete":


            MarkList.objects.filter(

                classroom=classroom,

                subject=subject,

                academic_year_id=academic_year_id,

                semester=semester

            ).delete()


            return redirect(
                "marklist"
            )



        # SAVE / SUBMIT

        for student in students:


            mark, created = MarkList.objects.update_or_create(


                student=student,

                classroom=classroom,

                subject=subject,

                academic_year_id=academic_year_id,

                semester=semester,


                defaults={


                    "test1": request.POST.get(
                        f"test1_{student.id}",
                        0
                    ),


                    "test2": request.POST.get(
                        f"test2_{student.id}",
                        0
                    ),


                    "quiz": request.POST.get(
                        f"quiz_{student.id}",
                        0
                    ),


                    "assignment1": request.POST.get(
                        f"assignment1_{student.id}",
                        0
                    ),


                    "assignment2": request.POST.get(
                        f"assignment2_{student.id}",
                        0
                    ),


                    "mid": request.POST.get(
                        f"mid_{student.id}",
                        0
                    ),


                    "final": request.POST.get(
                        f"final_{student.id}",
                        0
                    ),

                }

            )



            # ==========================
            # SUBMIT TO RESULT
            # ==========================

            if action == "submit":


                StudentResult.objects.update_or_create(


                    student=student,

                    subject=subject,

                    semester=semester,


                    defaults={


                        "test1": mark.test1,

                        "test2": mark.test2,

                        "quiz": mark.quiz,

                        "assignment1": mark.assignment1,

                        "assignment2": mark.assignment2,

                        "mid1": mark.mid,

                        "final": mark.final,

                        "total": mark.total,

                    }

                )


                mark.submitted = True

                mark.transferred = True

                mark.save()



        return redirect(
            "roster"
        )



    # ==========================
    # EXISTING MARKS
    # ==========================

    marks = MarkList.objects.filter(

        classroom=classroom,

        subject=subject,

        academic_year_id=academic_year_id,

        semester=semester

    )



    return render(
        request,
        "results/marklist.html",
       {
             "students": students,
             "marks": marks,
             "subject": subject,
             "classroom": classroom,
             "semester": semester,
             "school_name": classroom.school.name if classroom.school else "School",
             "academic_year": classroom.academic_year.name if classroom.academic_year else "",
      }
   )

# ==========================
# ANNUAL ROSTER
# ==========================

@login_required
@user_passes_test(is_teacher_or_admin)
def roster_annual(request):

    classroom_id = request.session.get("classroom")

    classroom = get_object_or_404(
        ClassRoom,
        id=classroom_id
    )


    students = StudentProfile.objects.filter(
        classroom=classroom,
        is_active=True
    )


    subjects = Subject.objects.all()


    annual_data = []


    for student in students:

        sem1_marks = []
        sem2_marks = []
        average_marks = []

        total = 0
        count = 0


        for subject in subjects:

            sem1 = StudentResult.objects.filter(
                student=student,
                subject=subject,
                semester="I"
            ).first()


            sem2 = StudentResult.objects.filter(
                student=student,
                subject=subject,
                semester="II"
            ).first()


            mark1 = float(sem1.total) if sem1 else 0

            mark2 = float(sem2.total) if sem2 else 0


            av = round(
                (mark1 + mark2) / 2,
                2
            )


            sem1_marks.append(mark1)

            sem2_marks.append(mark2)

            average_marks.append(av)


            total += av

            count += 1



        average = 0

        if count:
            average = round(
                total / count,
                2
            )


        status = "PROMOTED"

        if average < 50:
            status = "DETAINED"



        annual_data.append({

            "student": student,

            "sem1_marks": sem1_marks,

            "sem2_marks": sem2_marks,

            "average_marks": average_marks,

            "total": round(total,2),

            "average": average,

            "status": status,

        })



    # RANK

    annual_data = sorted(
        annual_data,
        key=lambda x:x["average"],
        reverse=True
    )


    for rank,item in enumerate(
        annual_data,
        start=1
    ):

        item["rank"] = rank



    return render(
        request,
        "results/roster_annual.html",
        {
            "annual_data": annual_data,

            "subjects": subjects,

            "classroom": classroom,

            "academic_year": "2018 E.C",

            "school": School.objects.first(),
        }
    )
# ==========================
#TRANSFER
# ==========================
def transfer_marklist_to_roster(request):

    if request.method == "POST":

        semester = request.POST.get("semester")


        marks = MarkList.objects.filter(
            semester=semester
        )


        for mark in marks:


            StudentResult.objects.update_or_create(

                student=mark.student,

                subject=mark.subject,

                semester=semester,


                defaults={

                    "total": mark.mark

                }

            )


        return redirect(
            "roster"
        )


    return render(
        request,
        "results/transfer.html"
    )
# ==========================
# REPORT CARD PDF DOWNLOAD
# ==========================

def reportcard_pdf(request, student_id):

    student = get_object_or_404(
        StudentProfile,
        id=student_id
    )


    classroom = student.classroom

    subjects = Subject.objects.all()

    results = []

    total = 0

    count = 0



    for subject in subjects:

        sem1 = StudentResult.objects.filter(
            student=student,
            subject=subject,
            semester="I"
        ).first()


        sem2 = StudentResult.objects.filter(
            student=student,
            subject=subject,
            semester="II"
        ).first()



        mark1 = float(sem1.total) if sem1 else 0

        mark2 = float(sem2.total) if sem2 else 0



        average = round(
            (mark1 + mark2)/2,
            2
        )


        results.append({

            "subject":subject,

            "sem1":mark1,

            "sem2":mark2,

            "average":average

        })


        total += average

        count += 1



    average = 0

    if count:

        average = round(
            total/count,
            2
        )


    context = {

        "student":student,

        "classroom":classroom,

        "results":results,

        "total":total,

        "average":average,

        "academic_year":"2018 E.C",

        "school":School.objects.first(),

    }


    template = get_template(
        "results/reportcard.html"
    )


    html = template.render(
        context
    )


    response = HttpResponse(
        content_type="application/pdf"
    )


    response[
        "Content-Disposition"
    ] = (
        f'attachment; filename="'
        f'{student.student_id}_reportcard.pdf"'
    )


    pisa_status = pisa.CreatePDF(
        html,
        dest=response
    )


    if pisa_status.err:

        return HttpResponse(
            "PDF Error"
        )


    return response
# ==========================
# STUDENT OWN RESULT
# ==========================

@login_required
@user_passes_test(is_student)
def my_result(request):

    student = request.user.student_profile


    results = StudentResult.objects.filter(
        student=student
    ).select_related(
        "subject"
    )


    return render(
        request,
        "results/my_result.html",
        {
            "student":student,
            "results":results
        }
    )
@login_required
@user_passes_test(is_student)
def student_dashboard(request):

    student = request.user.student_profile


    return render(
        request,
        "results/student_dashboard.html",
        {
            "student": student
        }
    )
@login_required
@user_passes_test(is_teacher_or_admin)
def teacher_dashboard(request):

    return render(
        request,
        "results/teacher_dashboard.html"
    )
@login_required
@user_passes_test(is_teacher_or_admin)
def download_marklist(request):

    classroom_id = request.session.get("classroom")
    subject_id = request.session.get("subject")

    classroom = get_object_or_404(
        ClassRoom,
        id=classroom_id
    )

    subject = get_object_or_404(
        Subject,
        id=subject_id
    )

    students = StudentProfile.objects.filter(
        classroom=classroom,
        is_active=True
    )


    response = HttpResponse(
        content_type="application/pdf"
    )

    response["Content-Disposition"] = (
        'attachment; filename="marklist.pdf"'
    )


    doc = SimpleDocTemplate(response)

    elements = []

    styles = getSampleStyleSheet()

    elements.append(
        Paragraph(
            "MARK LIST",
            styles["Title"]
        )
    )

    data = [
        [
            "No",
            "Student",
            "Subject"
        ]
    ]


    for i, student in enumerate(students, start=1):

        data.append(
            [
                i,
                student.user.get_full_name(),
                subject.name
            ]
        )


    table = Table(data)

    table.setStyle(
        TableStyle([
            ("GRID",(0,0),(-1,-1),1,None)
        ])
    )


    elements.append(table)

    doc.build(elements)

    return response

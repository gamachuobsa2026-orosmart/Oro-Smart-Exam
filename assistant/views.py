from rest_framework.views import APIView
from rest_framework.response import Response


from .models import AssistantRequest


from .serializers import AssistantRequestSerializer


from rest_framework.permissions import IsAuthenticated

from django.shortcuts import render
from django.contrib.auth.decorators import login_required
import json
import os
import urllib.request
import urllib.error


def _offline_generator(request_type, prompt):
    """Offline-safe teacher assistant generator used when no AI API key is set."""
    prompt = (prompt or "").strip()
    if request_type == "EXAM":
        return (f"EXAM GENERATOR\nTopic: {prompt}\n\n"
                "1. Define the key concept and give an example. (5)\n"
                "2. Explain two important principles. (5)\n"
                "3. Solve an application problem and show your work. (10)\n"
                "4. Compare two related ideas. (5)\n"
                "5. Give one real-life application. (5)\n"
                "Review/edit generated questions before publishing.")
    if request_type == "LESSON":
        return (f"DAILY LESSON PLAN GENERATOR\nTopic: {prompt}\n\n"
                "Objectives: explain, apply, assess.\n"
                "Introduction: connect to prior knowledge.\n"
                "Teacher activity: explain, model, question, feedback.\n"
                "Learner activity: discuss, practice, present.\n"
                "Assessment: oral questions, classwork, exit task.\n"
                "Homework: short practice set.")
    return f"QUESTION GENERATOR\nTopic: {prompt}\nCreate recall, understanding, application and analysis questions; review before use."

def _ai_answer(request_type, prompt):
    key=os.getenv("OPENAI_API_KEY","").strip()
    model=os.getenv("OPENAI_MODEL","gpt-5-mini").strip()
    if not key: return None
    payload={"model":model,"input":f"You are a professional Ethiopian school assistant. Task: {request_type}. Request: {prompt}"}
    req=urllib.request.Request("https://api.openai.com/v1/responses",data=json.dumps(payload).encode(),headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"},method="POST")
    try:
        with urllib.request.urlopen(req,timeout=45) as r: data=json.loads(r.read().decode())
        if data.get("output_text"): return data["output_text"].strip()
        parts=[]
        for item in data.get("output",[]):
            for c in item.get("content",[]):
                if c.get("type") in ("output_text","text") and c.get("text"): parts.append(c["text"])
        return "\n".join(parts).strip() or None
    except (urllib.error.URLError,urllib.error.HTTPError,TimeoutError,json.JSONDecodeError): return None

# =========================
# AI ASSISTANT REQUEST
# =========================

class AssistantView(APIView):

    permission_classes = [

        IsAuthenticated

    ]



    def get(self, request):

        requests = AssistantRequest.objects.filter(

            user=request.user

        )


        serializer = AssistantRequestSerializer(

            requests,

            many=True

        )


        return Response(

            serializer.data

        )




    def post(self, request):


        serializer = AssistantRequestSerializer(

            data=request.data

        )


        if serializer.is_valid():


            assistant_request = serializer.save(

                user=request.user

            )

            ai = _ai_answer(assistant_request.request_type, assistant_request.prompt)
            if ai:
                assistant_request.response = ai
            elif assistant_request.request_type == "QUESTION":
                assistant_request.response = _offline_generator("QUESTION", assistant_request.prompt)
            elif assistant_request.request_type == "LESSON":
                assistant_request.response = _offline_generator("LESSON", assistant_request.prompt)
            else:
                assistant_request.response = _offline_generator("EXAM", assistant_request.prompt)
            assistant_request.save()



            return Response(

                AssistantRequestSerializer(

                    assistant_request

                ).data,

                status=201

            )


        return Response(

            serializer.errors,

            status=400

        )

@login_required
def assistant_page(request):
    return render(request, "assistant/index.html")

@login_required
def assistant_home(request):
    return render(request, "assistant/home.html")

@login_required
def teacher_assistant(request):

    lesson = None

    if request.method == "POST":

        subject = request.POST.get("subject")
        grade = request.POST.get("grade")
        topic = request.POST.get("topic")

        lesson = {
            "subject": subject,
            "grade": grade,
            "topic": topic,

            "objective":
            f"Students will understand {topic} and solve related exercises.",

            "materials":
            "Textbook, Chalk, Whiteboard, Marker",

            "introduction":
            f"Introduce students to {topic} using real-life examples.",

            "activities":
            f"""
Teacher explains {topic}

Students discuss in groups

Students solve exercises

Teacher gives feedback
""",

            "assessment":
            "Question and Answer\nClasswork\nExercise",

            "homework":
            f"Read about {topic} and solve Exercise 1-10.",
        }

    return render(
        request,
        "assistant/index.html",
        {"lesson": lesson},
    )
@login_required
def exam_generator(request):
    """
    Teacher Assistant exam generator page.
    Uses the existing offline/AI generator and connects
    the teacher to the real exam creation workflow.
    """
    generated_exam = None
    prompt = ""

    if request.method == "POST":
        prompt = request.POST.get("prompt", "").strip()

        if prompt:
            generated_exam = _ai_answer("EXAM", prompt)

            if not generated_exam:
                generated_exam = _offline_generator("EXAM", prompt)

    return render(
        request,
        "assistant/exam_generator.html",
        {
            "generated_exam": generated_exam,
            "prompt": prompt,
        },
    )

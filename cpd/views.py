from rest_framework.views import APIView
from rest_framework.response import Response

from accounts.permissions import IsTeacherOrAdmin
from .models import CPDPlan, CPDActivity


class CPDListView(APIView):
    permission_classes = [IsTeacherOrAdmin]

    def get(self, request):
        plans = CPDPlan.objects.all()
        data = []

        for plan in plans:
            data.append({
                "id": plan.id,
                "title": plan.title,
                "description": plan.description,
                "month": plan.month,
                "created_at": plan.created_at,
            })

        return Response(data)


class CPDActivityView(APIView):
    permission_classes = [IsTeacherOrAdmin]

    def get(self, request):
        if request.user.is_superuser or request.user.role == "ADMIN":
            activities = CPDActivity.objects.select_related(
                "plan", "teacher"
            ).all()
        else:
            activities = CPDActivity.objects.select_related(
                "plan", "teacher"
            ).filter(teacher=request.user)

        data = []

        for activity in activities:
            data.append({
                "id": activity.id,
                "plan": activity.plan.title,
                "teacher": activity.teacher.username,
                "activity": activity.activity,
                "date": activity.date,
                "status": activity.status,
            })

        return Response(data)

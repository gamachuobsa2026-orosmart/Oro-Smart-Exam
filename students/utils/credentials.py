import secrets
import string

from openpyxl import Workbook
from django.http import HttpResponse


def generate_student_password(length=16):
    alphabet = string.ascii_letters + string.digits
    return "".join(
        secrets.choice(alphabet)
        for _ in range(length)
    )


def credentials_excel_response(records, filename="student_credentials.xlsx"):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Student Credentials"

    sheet.append([
        "Username",
        "Student ID",
        "Password",
    ])

    for record in records:
        sheet.append([
            record["username"],
            record["student_id"],
            record["password"],
        ])

    sheet.freeze_panes = "A2"
    sheet.column_dimensions["A"].width = 25
    sheet.column_dimensions["B"].width = 20
    sheet.column_dimensions["C"].width = 25

    response = HttpResponse(
        content_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        )
    )
    response["Content-Disposition"] = (
        f'attachment; filename="{filename}"'
    )

    workbook.save(response)
    return response

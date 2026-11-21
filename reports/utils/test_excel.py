import openpyxl


file = "/storage/emulated/0/roster for school system.xlsx"


wb = openpyxl.load_workbook(
    file,
    data_only=True
)


ws = wb.active


for row in ws.iter_rows(
    min_row=4,
    max_row=15,
    values_only=True
):
    print(row[:23])

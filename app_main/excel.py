"""
Excel (.xlsx) fayllarini yaratish uchun umumiy yordamchilar (openpyxl).
"""

from datetime import date, datetime
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

MONEY_FORMAT = '#,##0 "so\'m"'
HEADER_FILL = PatternFill("solid", fgColor="4F46E5")
TOTAL_FILL = PatternFill("solid", fgColor="E0E7FF")
THIN = Side(style="thin", color="CBD5E1")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def add_table(ws, title, headers, rows, money_columns=(), total_columns=(), start_row=1):
    """
    Varaqqa sarlavha, ustun nomlari, qatorlar va (ixtiyoriy) "Jami" qatorini yozadi.

    money_columns — summa ustunlari (0 dan boshlanadigan indekslar), "so'm" formatida chiqadi
    total_columns — "Jami" qatorida yig'indisi hisoblanadigan ustunlar
    Qaytaradi: keyingi bo'sh qator raqami
    """
    row = start_row
    if title:
        ws.cell(row=row, column=1, value=title).font = Font(bold=True, size=14)
        row += 2

    for col, header in enumerate(headers, start=1):
        cell = ws.cell(row=row, column=col, value=header)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    header_row = row
    row += 1

    first_data_row = row
    for values in rows:
        for col, value in enumerate(values, start=1):
            if isinstance(value, Decimal):
                value = float(value)
            elif isinstance(value, datetime) and value.tzinfo is not None:
                # Excel vaqt mintaqasini qo'llab-quvvatlamaydi: mahalliy (Toshkent) vaqtga o'tkaziladi
                value = timezone.localtime(value).replace(tzinfo=None)
            cell = ws.cell(row=row, column=col, value=value)
            cell.border = BORDER
            if col - 1 in money_columns:
                cell.number_format = MONEY_FORMAT
            elif isinstance(value, datetime):
                cell.number_format = "DD.MM.YYYY HH:MM"
            elif isinstance(value, date):
                cell.number_format = "DD.MM.YYYY"
        row += 1

    if total_columns and rows:
        ws.cell(row=row, column=1, value="Jami").font = Font(bold=True)
        for col in range(1, len(headers) + 1):
            cell = ws.cell(row=row, column=col)
            cell.fill = TOTAL_FILL
            cell.border = BORDER
        for index in total_columns:
            letter = get_column_letter(index + 1)
            cell = ws.cell(row=row, column=index + 1, value=f"=SUM({letter}{first_data_row}:{letter}{row - 1})")
            cell.font = Font(bold=True)
            cell.number_format = MONEY_FORMAT
        row += 1

    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    autosize(ws)
    return row + 1


def autosize(ws, min_width=8, max_width=45):
    """Ustun kengligini ichidagi eng uzun qiymatga moslaydi"""
    widths = {}
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is None or (isinstance(cell.value, str) and cell.value.startswith("=")):
                continue
            length = len(f"{cell.value:,.0f}") + 5 if isinstance(cell.value, (int, float)) else len(str(cell.value))
            widths[cell.column_letter] = max(widths.get(cell.column_letter, 0), length)
    for letter, width in widths.items():
        ws.column_dimensions[letter].width = max(min_width, min(width + 2, max_width))


def new_workbook():
    wb = Workbook()
    return wb, wb.active


def xlsx_response(wb, filename):
    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    wb.save(response)
    return response

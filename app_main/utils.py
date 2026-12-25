from decimal import Decimal

from django.core.paginator import Paginator
from django.db.models import Sum
from django.utils.http import url_has_allowed_host_and_scheme


def get_next_url(request, default):
    """
    Amal bajarilgandan keyin qaytiladigan manzil (?next=...).
    Faqat shu saytdagi manzil qabul qilinadi, aks holda default qaytariladi
    (begona saytga yo'naltirib yuborish hujumidan himoya).
    """
    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return next_url
    return default


def paginate_queryset(queryset, page_number, per_page):
    """
    Istalgan turdagi ro'yxatni olib sahifalarga bo'ladi va
    kerakli sahifani olib beradi
    """

    paginator = Paginator(queryset, per_page)
    page_obj = paginator.get_page(page_number)

    return page_obj, paginator


def get_membership_debts(year, month):
    """
    Berilgan oy uchun har bir "talaba - guruh" a'zoligi bo'yicha qarzni hisoblaydi.

    Qaytaradi: {(student_id, group_id): qarz} — barcha a'zoliklar uchun,
    to'liq to'langanlarda qarz 0 bo'ladi.

    Qarz = guruh narxi - shu oy uchun shu guruhga to'langan summa (bo'lib to'lovlar qo'shiladi).
    Ortiqcha to'lov qarzni manfiy qilmaydi va boshqa guruh qarzini yopmaydi.

    Eslatma: talaba guruhga qachon qo'shilgani saqlanmagani uchun faqat bitta oy
    (odatda joriy oy) bo'yicha hisoblash ishonchli.
    """
    from app_main.models import Payment, Student

    paid = {
        (student_id, group_id): total
        for student_id, group_id, total in (
            Payment.objects.filter(year=year, month=month, student__isnull=False, group__isnull=False)
            .values("student", "group")
            .annotate(total=Sum("amount"))
            .values_list("student", "group", "total")
        )
    }

    memberships = Student.groups.through.objects.values_list("student_id", "group_id", "group__price")

    return {
        (student_id, group_id): max(price - paid.get((student_id, group_id), Decimal(0)), Decimal(0))
        for student_id, group_id, price in memberships
    }


def get_month_attendance(year, month, group=None):
    """
    Oy bo'yicha davomat: {(student_id, group_id): {"present": keldi, "total": darslar}}
    "total" — talaba uchun yo'qlama qilingan darslar soni (guruhga keyin qo'shilgan bo'lsa, oldingi darslar sanalmaydi).
    """
    from django.db.models import Count, Q
    from app_main.models import Attendance

    records = Attendance.objects.filter(lesson__date__year=year, lesson__date__month=int(month))
    if group is not None:
        records = records.filter(lesson__group=group)

    rows = (
        records.values("student", "lesson__group")
        .annotate(total=Count("id"), present=Count("id", filter=Q(is_present=True)))
    )
    return {(r["student"], r["lesson__group"]): {"present": r["present"], "total": r["total"]} for r in rows}


def get_consecutive_absentees(groups, count=3):
    """
    Guruhining oxirgi `count` ta darsiga ketma-ket kelmagan talabalar (o'qishni tashlab ketish xavfi).
    Qaytaradi: [{"student", "group", "dates"}], faqat hozir ham shu guruhda o'qiyotganlar.
    """
    from app_main.models import Attendance, Lesson

    result = []
    for group in groups:
        lessons = list(Lesson.objects.filter(group=group).order_by("-date")[:count])
        if len(lessons) < count:
            continue

        members = set(group.student_set.values_list("id", flat=True))
        absent_in = {}
        for record in Attendance.objects.filter(lesson__in=lessons, is_present=False).select_related("student"):
            absent_in.setdefault(record.student_id, {"student": record.student, "count": 0})
            absent_in[record.student_id]["count"] += 1

        for student_id, item in absent_in.items():
            if item["count"] == count and student_id in members:
                result.append({"student": item["student"], "group": group, "dates": [lesson.date for lesson in reversed(lessons)]})

    result.sort(key=lambda r: (r["group"].name, r["student"].last_name))
    return result


def get_student_debts(year, month):
    """
    Berilgan oy uchun faqat qarzi bor talabalar: {student_id: jami qarz (barcha guruhlari bo'yicha)}
    """
    debts = {}
    for (student_id, _), debt in get_membership_debts(year, month).items():
        if debt > 0:
            debts[student_id] = debts.get(student_id, Decimal(0)) + debt
    return debts

from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.utils import timezone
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


def month_start(year, month):
    return date(int(year), int(month), 1)


def month_end(year, month):
    return (month_start(year, month) + timedelta(days=32)).replace(day=1) - timedelta(days=1)


def month_datetime_range(year, month):
    """Oy boshi va keyingi oy boshi (mahalliy vaqtda): created__gte=start, created__lt=end uchun"""
    start = datetime.combine(month_start(year, month), time.min)
    end = datetime.combine(month_end(year, month) + timedelta(days=1), time.min)
    return timezone.make_aware(start), timezone.make_aware(end)


def get_month_cash(year, month):
    """
    Oyning pul natijasi: {"received", "expense", "profit"}. Analitika va Excel hisobot uchun yagona hisob.

    received — shu oyda kelgan hamma to'lov (paid_at bo'yicha, qaysi oy uchun to'langanidan qat'i nazar, bekor qilinganlarsiz),
    expense  — shu oyda chiqqan pul (berilgan maoshlar bilan), profit — ularning farqi.
    """
    from app_main.models import Expense, Payment

    start, end = month_datetime_range(year, month)
    received = (
        Payment.objects.filter(paid_at__gte=month_start(year, month), paid_at__lte=month_end(year, month))
        .aggregate(total=Sum("amount"))["total"] or Decimal(0)
    )
    expense = Expense.objects.filter(created__gte=start, created__lt=end).aggregate(total=Sum("amount"))["total"] or Decimal(0)
    return {"received": received, "expense": expense, "profit": received - expense}


def term_at(terms, start):
    """
    `start` bo'yicha tartiblangan shartlardan berilgan oyda amal qilganini tanlaydi.
    Eng birinchi shartdan oldingi oylar uchun ham birinchi shart olinadi (undan oldingisi noma'lum).
    """
    current = terms[0] if terms else None
    for term in terms:
        if term.start <= start:
            current = term
    return current


def get_group_terms(year, month):
    """{group_id: shu oyda amal qilgan narx va ustoz (GroupTerm)}"""
    from app_main.models import GroupTerm

    by_group = {}
    for term in GroupTerm.objects.order_by("start"):
        by_group.setdefault(term.group_id, []).append(term)
    start = month_start(year, month)
    return {group_id: term_at(terms, start) for group_id, terms in by_group.items()}


def get_group_price(group, year, month):
    """Guruhning shu oydagi narxi"""
    term = term_at(list(group.terms.order_by("start")), month_start(year, month))
    return term.price if term else group.price


def get_membership_prices(year, month):
    """
    {(student_id, group_id): narx} — shu oyda guruhda kamida bir kun o'qigan barcha talabalar.
    Oy o'rtasida qo'shilgan yoki chiqqan talaba uchun ham to'liq oylik narx olinadi.
    """
    from app_main.models import Enrollment

    terms = get_group_terms(year, month)
    enrollments = Enrollment.objects.filter(joined_at__lte=month_end(year, month)).filter(
        Q(left_at__isnull=True) | Q(left_at__gte=month_start(year, month))
    )
    return {
        (student_id, group_id): terms[group_id].price
        for student_id, group_id in enrollments.values_list("student_id", "group_id")
        if group_id in terms
    }


def get_membership_debts(year, month):
    """
    Berilgan oy uchun har bir "talaba - guruh" a'zoligi bo'yicha qarzni hisoblaydi.

    Qaytaradi: {(student_id, group_id): qarz} — shu oyda o'qigan barcha a'zoliklar uchun,
    to'liq to'langanlarda qarz 0 bo'ladi.

    Qarz = guruhning shu oydagi narxi - shu oy uchun shu guruhga to'langan summa (bo'lib to'lovlar qo'shiladi).
    Ortiqcha to'lov qarzni manfiy qilmaydi va boshqa guruh qarzini yopmaydi.
    """
    from app_main.models import Payment

    paid = {
        (student_id, group_id): total
        for student_id, group_id, total in (
            Payment.objects.filter(year=year, month=month, student__isnull=False, group__isnull=False)
            .values("student", "group")
            .annotate(total=Sum("amount"))
            .values_list("student", "group", "total")
        )
    }

    return {
        key: max(price - paid.get(key, Decimal(0)), Decimal(0))
        for key, price in get_membership_prices(year, month).items()
    }


def get_billing_rows(enrollments, payments):
    """
    Berilgan davrlarning o'qilgan har bir oyi (joriy oygacha) bo'yicha hisob:
    [{"student_id", "year", "month", "month_label", "group", "price", "paid", "debt", "is_estimated"}]
    """
    from app_main.enums import MonthChoices

    paid = {
        (student_id, group_id, year, int(month)): total
        for student_id, group_id, year, month, total in (
            payments.filter(student__isnull=False, group__isnull=False)
            .values("student", "group", "year", "month").annotate(total=Sum("amount"))
            .values_list("student", "group", "year", "month", "total")
        )
    }

    today = timezone.localdate()
    rows = {}
    for enrollment in enrollments.select_related("group").prefetch_related("group__terms"):
        terms = sorted(enrollment.group.terms.all(), key=lambda term: term.start)
        current = enrollment.joined_at.replace(day=1)
        last = min(enrollment.left_at or today, today)
        while current <= last:
            key = (enrollment.student_id, enrollment.group_id, current.year, current.month)
            term = term_at(terms, current)
            price = term.price if term else enrollment.group.price
            total = paid.get(key, Decimal(0))
            rows[key] = {
                "student_id": enrollment.student_id,
                "year": current.year,
                "month": current.month,
                "month_label": MonthChoices(str(current.month)).label,
                "group": enrollment.group,
                "price": price,
                "paid": total,
                "debt": max(price - total, Decimal(0)),
                "is_estimated": enrollment.is_estimated,
            }
            current = (current + timedelta(days=32)).replace(day=1)
    return list(rows.values())


def get_student_billing(student):
    """Bitta talabaning oyma-oy hisobi, yangi oydan eskisiga (qatorlar: get_billing_rows)"""
    from app_main.models import Payment

    rows = get_billing_rows(student.enrollments.all(), Payment.objects.filter(student=student))
    return sorted(rows, key=lambda row: (-row["year"], -row["month"], row["group"].name))


def get_old_debts(year, month, group=None):
    """
    Berilgan oydan OLDINGI oylardan qolgan qarz: {(student_id, group_id): jami eski qarz}, faqat qarzi borlar.
    Guruhdan chiqib ketgan talabalar ham kiradi.
    """
    from app_main.models import Enrollment, Payment

    enrollments, payments = Enrollment.objects.all(), Payment.objects.all()
    if group is not None:
        enrollments, payments = enrollments.filter(group=group), payments.filter(group=group)

    debts = {}
    for row in get_billing_rows(enrollments, payments):
        if row["debt"] > 0 and (row["year"], row["month"]) < (int(year), int(month)):
            key = (row["student_id"], row["group"].id)
            debts[key] = debts.get(key, Decimal(0)) + row["debt"]
    return debts


def get_salary_rows(year, month):
    """
    Oylik maosh hisobi: [{"teacher", "rate", "revenue", "salary", "paid", "rest"}]

    revenue — ustozning shu oydagi guruhlariga shu oy uchun to'langan summa (bekor qilinganlarsiz),
    paid    — shu oy maoshi sifatida berilgan chiqimlar. rest manfiy bo'lsa, ortiqcha (avans) berilgan.
    Ustoz va administratorlar, shuningdek maosh sharti yoki shu oyda tushumi/maoshi bor boshqa xodimlar chiqadi.
    """
    from app_main.models import Expense, Payment, SalaryRate
    from app_users.enums import UserRoles
    from app_users.models import User

    terms = get_group_terms(year, month)
    revenue = {}
    group_totals = (
        Payment.objects.filter(year=year, month=month, group__isnull=False)
        .values("group").annotate(total=Sum("amount")).values_list("group", "total")
    )
    for group_id, total in group_totals:
        term = terms.get(group_id)
        if term and term.teacher_id:
            revenue[term.teacher_id] = revenue.get(term.teacher_id, Decimal(0)) + total

    rates = {}
    for rate in SalaryRate.objects.filter(start__lte=month_start(year, month)).order_by("start"):
        rates[rate.teacher_id] = rate

    paid = dict(
        Expense.objects.filter(salary_year=year, salary_month=str(int(month)), user__isnull=False)
        .values("user").annotate(total=Sum("amount")).values_list("user", "total")
    )

    teachers = User.objects.filter(
        Q(role__in=[UserRoles.TEACHER, UserRoles.ADMIN]) | Q(id__in=[*revenue, *rates, *paid])
    ).order_by("last_name", "first_name")

    rows = []
    for teacher in teachers:
        rate = rates.get(teacher.id)
        teacher_revenue = revenue.get(teacher.id, Decimal(0))
        if rate is None:
            salary = Decimal(0)
        elif rate.kind == SalaryRate.Kinds.PERCENT:
            salary = (teacher_revenue * rate.value / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        else:
            salary = rate.value
        teacher_paid = paid.get(teacher.id, Decimal(0))
        rows.append({
            "teacher": teacher, "rate": rate, "revenue": teacher_revenue,
            "salary": salary, "paid": teacher_paid, "rest": salary - teacher_paid,
        })
    return rows


def get_month_attendance(year, month, group=None):
    """
    Oy bo'yicha davomat: {(student_id, group_id): {"present": keldi, "total": darslar}}
    "total" — talaba uchun yo'qlama qilingan darslar soni (guruhga keyin qo'shilgan bo'lsa, oldingi darslar sanalmaydi).
    """
    from django.db.models import Count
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
    Qaytaradi: [{"student", "group", "dates", "contact", "is_contacted"}], faqat hozir ham shu guruhda o'qiyotganlar.

    contact      — oxirgi AbsenceContact yoki None
    is_contacted — bog'lanilganidan keyin yangi dars qoldirilmagan. Bundaylar ro'yxat oxirida turadi.
    """
    from app_main.models import AbsenceContact, Attendance, Lesson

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

    contacts = {}
    for contact in AbsenceContact.objects.filter(student__in=[r["student"].id for r in result]).order_by("created"):
        contacts[(contact.student_id, contact.group_id)] = contact
    for r in result:
        r["contact"] = contacts.get((r["student"].id, r["group"].id))
        r["is_contacted"] = r["contact"] is not None and r["contact"].last_absence >= r["dates"][-1]

    result.sort(key=lambda r: (r["is_contacted"], r["group"].name, r["student"].last_name))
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

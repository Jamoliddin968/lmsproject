from datetime import datetime, timedelta
from uuid import UUID

from django.shortcuts import render, redirect, get_object_or_404

from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Sum, Q, Count, ProtectedError
from django.utils import timezone

from app_main.enums import MonthChoices
from app_main.models import Subject, Group, Payment, Expense, Student, Lesson, Attendance, Enrollment, ChangeLog, SalaryRate
from app_main.forms import (
    GroupForm, PaymentForm, StudentForm, SubjectForm, ExpenseForm, EmployeeForm,
    EnrollmentForm, SalaryRateForm, SalaryPaymentForm, AbsenceContactForm,
)
from app_main.utils import (
    paginate_queryset, get_membership_debts, get_student_debts, get_next_url,
    get_month_attendance, get_consecutive_absentees, get_membership_prices, get_group_price,
    get_student_billing, get_old_debts, get_salary_rows, get_month_cash, month_start, month_end,
)
from app_main.permissions import admin_required, is_admin, is_superadmin, visible_groups, LOGIN_URL, TEACHER_HOME
from app_main import excel

from app_users.models import User
from app_users.enums import UserRoles


@login_required(login_url=LOGIN_URL)
def dashboard(request):
    # Analitikada moliyaviy ma'lumotlar bor: ustoz o'z guruhlari sahifasiga yo'naltiriladi
    if not is_admin(request.user):
        return redirect(TEACHER_HOME)

    # Tanlangan oy (?year=&month=), standart — joriy oy. Kelajakdagi oy so'ralsa, joriy oy ochiladi
    today = timezone.localdate()
    year, month, _ = get_report_period(request)
    month = int(month)
    if (year, month) > (today.year, today.month):
        year, month = today.year, today.month
    is_current = (year, month) == (today.year, today.month)

    # 0. Oy yakuni: shu oyda kassaga tushgan va chiqqan pul (qaysi oy uchun to'langanidan qat'i nazar)
    cash = get_month_cash(year, month)
    category_labels = dict(Expense.Categories.choices)
    expense_categories = [
        {"name": category_labels.get(row["category"], row["category"]), "total": int(row["total"])}
        for row in Expense.objects.filter(paid_at__gte=month_start(year, month), paid_at__lte=month_end(year, month))
        .order_by().values("category").annotate(total=Sum("amount")).order_by("-total")
    ]
    salary_rows = get_salary_rows(year, month)
    received_for_month = int(
        Payment.objects.filter(paid_at__gte=month_start(year, month), paid_at__lte=month_end(year, month), year=year, month=str(month)).aggregate(total=Sum("amount"))["total"] or 0
    )

    # 1. Tanlangan yil oylari: kelgan pul, xarajat va sof foyda (joriy yilda faqat joriy oygacha)
    months = []
    for number, name in MonthChoices.choices[:today.month if year == today.year else 12]:
        month_cash = get_month_cash(year, number)
        total, expense, profit = (int(month_cash[key]) for key in ("received", "expense", "profit"))
        months.append({
            "number": number, "name": name, "total": total, "expense": expense, "profit": profit, "peak": max(total, expense),
            "profit_mln": f"{profit / 1_000_000:+.1f}".replace(".", ",").replace("-", "−"),
            "is_selected": number == str(month),
        })

    # Y o'qining eng yuqori qiymati: eng katta oylik tushum yoki xarajatdan keyingi 20 mln ga karrali son (92 mln -> 100 mln)
    axis_max = (max(m["peak"] for m in months) // 20_000_000 + 1) * 20_000_000
    axis = [axis_max // 1_000_000 * i // 4 for i in (4, 3, 2, 1, 0)]  # masalan: 100, 75, 50, 25, 0 (mln)

    # 2. Joriy oy: kutilgan va to'langan summa
    expected_total = int(sum(get_membership_prices(year, month).values()))

    month_payments = Payment.objects.filter(year=year, month=month)
    paid_total = int(month_payments.aggregate(total=Sum("amount"))["total"] or 0)

    # Qarzdorlik "talaba - guruh" a'zoligi bo'yicha hisoblanadi: bo'lib to'lov bitta deb sanaladi,
    # bir talabaning ortiqcha to'lovi boshqasining qarzini yopmaydi
    membership_debts = get_membership_debts(year, month)
    paid_count = sum(1 for debt in membership_debts.values() if debt == 0)
    unpaid_count = len(membership_debts) - paid_count
    debt_total = int(sum(membership_debts.values()))
    # Kutilgan summaning yopilgan qismi. Hisobda yo'q (o'chirilgan) talabalar to'lovi va ortiqcha to'lov kirmaydi,
    # aks holda qarzdorlar bo'la turib foiz 100 dan oshib ketadi
    covered_total = expected_total - debt_total
    old_debts = get_old_debts(year, month)     # o'tgan oylardan qolgan qarz (chiqib ketganlar bilan)
    old_debtors = {student_id for student_id, _ in old_debts}
    debtors_count = len(old_debtors | {student_id for (student_id, _), debt in membership_debts.items() if debt > 0})

    # Davomat: bugun kelmaganlar va oxirgi 3 darsga ketma-ket kelmaganlar
    # (bugungi ish uchun, shuning uchun faqat joriy oyda ko'rsatiladi)
    absent_today = (
        Attendance.objects.filter(lesson__date=today, is_present=False)
        .select_related("student", "lesson__group").order_by("lesson__group__name", "student__last_name")
    )
    today_lessons = Lesson.objects.filter(date=today).count()
    consecutive_absentees = get_consecutive_absentees(Group.objects.all(), count=3) if is_current else []

    # 3. Fanlar bo'yicha yil davomida kelgan pul (yig'indisi grafikdagi yillik jamiga teng)
    year_payments = Payment.objects.filter(paid_at__gte=month_start(year, 1), paid_at__lte=month_end(year, 12))
    first_payment = Payment.objects.order_by("paid_at").first()
    first_year = min(first_payment.paid_at.year if first_payment else today.year, today.year - 1, year)
    subjects = []
    for subject in Subject.objects.all():
        total = int(year_payments.filter(group__subject=subject).aggregate(total=Sum("amount"))["total"] or 0)
        if total:
            subjects.append({"name": subject.name, "total": total, "mln": round(total / 1_000_000, 1)})
    subjects.sort(key=lambda subject: subject["total"], reverse=True)
    # O'chirilgan guruhlarning fani noma'lum, lekin yig'indi yillik jamiga teng chiqishi uchun ko'rsatiladi
    deleted_total = int(year_payments.filter(group__isnull=True).aggregate(total=Sum("amount"))["total"] or 0)
    if deleted_total:
        subjects.append({"name": "O'chirilgan guruhlar", "total": deleted_total, "mln": round(deleted_total / 1_000_000, 1), "is_deleted": True})

    context = {
        "year": year,
        "month_name": MonthChoices(str(month)).label,
        "months": months,
        "month": month,
        "is_current": is_current,
        "years": range(today.year, first_year - 1, -1),
        "month_end": month_end(year, month),
        "month_start": month_start(year, month),
        "has_missing_expense": any(m["total"] and not m["expense"] for m in months),
        "year_profit_mln": round(sum(m["profit"] for m in months) / 1_000_000, 1),
        **get_month_nav(year, month),
        "year_total_mln": round(sum(m["total"] for m in months) / 1_000_000, 1),
        "axis": axis,
        "axis_max": axis_max,
        "expected_total": expected_total,
        "covered_total": covered_total,
        "extra_paid": paid_total - covered_total,
        "paid_percent": round(covered_total / expected_total * 100) if expected_total else 0,
        "paid_count": paid_count,
        "unpaid_count": unpaid_count,
        "debt": debt_total,
        "debtors_count": debtors_count,
        "old_debt": int(sum(old_debts.values())),
        "old_debtors_count": len(old_debtors),
        "report_months": MonthChoices.choices,
        "report_month": str(month),
        "report_years": range(first_year, today.year + 2),
        "absent_today": absent_today,
        "today_lessons": today_lessons,
        "groups_count": Group.objects.count(),
        "consecutive_absentees": consecutive_absentees,
        "uncontacted_count": sum(not item["is_contacted"] for item in consecutive_absentees),
        "subjects": subjects,
        "subjects_max": max((subject["total"] for subject in subjects), default=0),
        "received_total": int(cash["received"]),
        "received_for_month": received_for_month,
        "received_for_other": int(cash["received"]) - received_for_month,
        "month_expense": int(cash["expense"]),
        "profit": int(cash["profit"]),
        "salary_rest": int(sum(row["rest"] for row in salary_rows if row["rest"] > 0)),
        "salary_without_rate": sum(1 for row in salary_rows if row["rate"] is None),
        "expense_categories": expense_categories,
        "expense_max": expense_categories[0]["total"] if expense_categories else 0,
    }
    return render(request, "dashboard.html", context=context)


@admin_required
def subjects_page(request):
    search = request.GET.get('search', '')
    subjects = Subject.objects.filter(name__icontains=search).annotate(groups_count=Count("group")).order_by("name")

    page_obj, paginator = paginate_queryset(
        queryset=subjects,
        page_number=request.GET.get("page"),
        per_page=10,
    )

    context = {
        "page_obj": page_obj,
        "page_range": paginator.get_elided_page_range(
            page_obj.number,
            on_each_side=1,
            on_ends=1
        ),
        "subjects": subjects,
        "search": search,
    }
    return render(request, "subjects/list.html", context=context)


@admin_required
def add_subject(request):
    form = SubjectForm()

    if request.method == "POST":
        form = SubjectForm(request.POST)

        if form.is_valid():
            form.save()
            messages.success(request, "Fan muvaffaqiyatli yaratildi")
            return redirect("/subjects/")

    context = {
        "title": "Fan qo'shish",
        "form": form,
    }
    return render(request, "create.html", context=context)


@admin_required
def edit_subject(request, subject_id):
    subject = get_object_or_404(Subject, id=subject_id)
    form = SubjectForm(instance=subject)

    if request.method == "POST":
        form = SubjectForm(request.POST, instance=subject)

        if form.is_valid():
            form.save()
            messages.success(request, "Fan ma'lumotlari muvaffaqiyatli o'zgartirildi")
            return redirect("/subjects/")

    context = {
        "title": "Fan ma'lumotlarini tahrirlash",
        "form": form,
    }
    return render(request, "edit.html", context=context)


@admin_required
def delete_subject(request, subject_id):
    subject = get_object_or_404(Subject, id=subject_id)

    if request.method == "POST":
        try:
            subject.delete()
        except ProtectedError:
            # Group.subject = PROTECT: guruhi bor fanni o'chirib bo'lmaydi
            groups = ", ".join(subject.group_set.values_list("name", flat=True))
            messages.error(request, f"Fanni o'chirib bo'lmaydi: unga quyidagi guruhlar biriktirilgan — {groups}. Avval guruhlarning fanini almashtiring.")
            return redirect("/subjects/")
        messages.success(request, "Fan muvaffaqiyatli o'chirildi")
        return redirect("/subjects/")

    context = {
        "object": subject.name,
        "title": "Fanni o'chirish",
        "cancel_url": "/subjects/",
    }
    return render(request, "delete.html", context=context)


@login_required(login_url=LOGIN_URL)
def groups_page(request):
    search = request.GET.get('search', '')
    # Ustoz faqat o'zi dars beradigan guruhlarni ko'radi
    groups = visible_groups(request.user).filter(
        Q(name__icontains=search) |
        Q(teacher__first_name__icontains=search) |
        Q(teacher__last_name__icontains=search) |
        Q(teacher__middle_name__icontains=search)
    )

    page_obj, paginator = paginate_queryset(
        queryset=groups,
        page_number=request.GET.get("page"),
        per_page=10,
    )

    context = {
        "page_obj": page_obj,
        "page_range": paginator.get_elided_page_range(
            page_obj.number,
            on_each_side=1,
            on_ends=1
        ),
        "groups": groups,
        "search": search,
    }
    return render(request, "groups/list.html", context=context)


@admin_required
def add_group(request):
    form = GroupForm()

    if request.method == "POST":
        form = GroupForm(request.POST)

        if form.is_valid():
            form.save()
            messages.success(request, "Guruh muvaffaqiyatli qo'shildi")
            return redirect("/groups/")

    context = {
        "form": form,
        "title": "Guruh qo'shish",
    }
    return render(request, "create.html", context=context)


@admin_required
def edit_group(request, group_id):
    group = get_object_or_404(Group, id=group_id)
    form = GroupForm(instance=group)

    if request.method == "POST":
        form = GroupForm(request.POST, instance=group)  # "group" ning ma'lumotlarini frontend dan kelayotgan "request.POST" bilan almashtirib yangi forma hosiil qilish

        if form.is_valid():
            form.save()
            messages.success(request, "Guruh ma'lumotlari muvaffaqiyatli tahrirlandi")
            return redirect("/groups/")

    context = {
        "title": "Guruh ma'lumotlarini tahrirlash",
        "form": form,
    }
    return render(request, "edit.html", context=context)


@admin_required
def delete_group(request, group_id):
    group = get_object_or_404(Group, id=group_id)

    if request.method == "POST":
        group.delete()
        messages.success(request, "Guruh muvaffaqiyatli o'chirildi")
        return redirect("/groups/")

    context = {
        "object": group.name,
        "title": "Guruhni o'chirish",
        "cancel_url": "/groups/",
    }
    return render(request, "delete.html", context=context)


@login_required(login_url=LOGIN_URL)
def group_detail(request, group_id):
    # Ustoz boshqa ustozning guruhini ocha olmaydi (404)
    group = get_object_or_404(visible_groups(request.user), id=group_id)
    search = request.GET.get("search", "").strip()

    # O'quvchini barcha to'lovlarini olish
    year = datetime.now().year      # Hozirgi yil
    month = datetime.now().month    # Hozirgi(oxirgi oy)

    # Talaba bir oy uchun bir necha marta (bo'lib) to'lashi mumkin, shuning uchun
    # to'lovlar yig'indisi olinadi. Barcha talabalar uchun bitta so'rov yetarli.
    paid_by_student = dict(
        Payment.objects.filter(year=year, month=month, group=group)
        .values("student")
        .annotate(total=Sum("amount"))
        .values_list("student", "total")
    )

    # To'langan summa va qarz har bir talabaga biriktiriladi (shablonda qidirib o'tirmaslik uchun).
    # Qarzdorlar kartasi qidiruvdan qat'i nazar butun guruh bo'yicha hisoblanadi.
    # Joriy oy davomati: {(student_id, group_id): {"present", "total"}}
    attendance = get_month_attendance(year, month, group=group)

    price = get_group_price(group, year, month)     # shu oyda amal qiladigan narx
    students = list(group.student_set.all())
    for student in students:
        student.paid = paid_by_student.get(student.id, 0)
        student.debt = max(price - student.paid, 0)     # ortiqcha to'lov qarzni manfiy qilmaydi
        student.att = attendance.get((student.id, group.id))

    debtors = [student for student in students if student.debt > 0]

    # O'tgan oylardan shu guruhga qolgan qarz
    old_debts = {student_id: debt for (student_id, _), debt in get_old_debts(year, month, group=group).items()}
    for student in students:
        student.old_debt = old_debts.get(student.id, 0)
    old_debtors = [student for student in students if student.old_debt > 0]

    # Guruhdan chiqib ketgan, lekin (shu oy yoki o'tgan oylar uchun) qarzi qolganlar
    member_ids = {student.id for student in students}
    left_debts = {
        student_id: debt for (student_id, debt_group_id), debt in get_membership_debts(year, month).items()
        if debt_group_id == group.id and debt > 0 and student_id not in member_ids
    }
    for student_id, debt in old_debts.items():
        if student_id not in member_ids:
            left_debts[student_id] = left_debts.get(student_id, 0) + debt
    left_debtors = list(Student.objects.filter(id__in=left_debts))
    for student in left_debtors:
        student.debt = left_debts[student.id]

    if search:
        query = search.lower()
        students = [
            student for student in students
            if query in student.full_name.lower() or query in (student.phone_number or "")
        ]

    context = {
        "group": group,
        "price": price,
        "left_debtors": left_debtors,
        "students": students,
        "search": search,
        "year": year,
        "month": month,
        "month_name": MonthChoices(str(month)).label,
        "debtors_count": len(debtors),
        "debt_total": sum(student.debt for student in debtors),
        "old_debtors_count": len(old_debtors),
        "old_debt_total": sum(student.old_debt for student in old_debtors),
        "today_lesson": group.lessons.filter(date=timezone.localdate()).first(),
    }
    return render(request, "groups/detail.html", context=context)


@admin_required
def remove_student_from_group(request, group_id, student_id):
    """
    Talabani faqat shu guruhdan chiqarish: talabaning o'zi, boshqa guruhlari va to'lovlari saqlanib qoladi
    """
    group = get_object_or_404(Group, id=group_id)
    student = get_object_or_404(Student, id=student_id, groups=group)
    group_url = f"/groups/{group.id}/"

    if request.method == "POST":
        student.groups.remove(group)
        messages.success(request, f"{student.full_name.strip()} \"{group.name}\" guruhidan chiqarildi")
        return redirect(group_url)

    context = {
        "title": "Guruhdan chiqarish",
        "question": f"\"{student.full_name.strip()}\" ni \"{group.name}\" guruhidan chiqarishga ishonchingiz komilmi?",
        "note": "Talabaning o'zi, boshqa guruhlari va to'lovlari o'chirilmaydi. Joriy oy to'lov hisobida qoladi; "
                "agar bu oy o'qimagan bo'lsa, keyin talaba sahifasida chiqqan sanani o'tgan oyga to'g'rilang.",
        "confirm_text": "Ha, chiqarish",
        "cancel_url": group_url,
    }
    return render(request, "delete.html", context=context)


@admin_required
def add_students_to_group(request, group_id):
    """
    Mavjud talabalarni guruhga biriktirish (bir nechtasini birdaniga tanlash mumkin)
    """
    group = get_object_or_404(Group, id=group_id)
    group_url = f"/groups/{group.id}/"
    search = request.GET.get("search", "").strip()

    if request.method == "POST":
        selected = Student.objects.filter(id__in=request.POST.getlist("students")).exclude(groups=group)
        count = selected.count()
        group.student_set.add(*selected)

        if count:
            messages.success(request, f"Guruhga {count} ta talaba qo'shildi")
        else:
            messages.error(request, "Hech qanday talaba tanlanmadi")
            return redirect(request.get_full_path())
        return redirect(group_url)

    # Faqat hali bu guruhda bo'lmagan talabalar ko'rsatiladi
    students = Student.objects.exclude(groups=group).prefetch_related("groups")
    if search:
        students = students.filter(
            Q(first_name__icontains=search) |
            Q(last_name__icontains=search) |
            Q(middle_name__icontains=search) |
            Q(phone_number__icontains=search)
        )

    context = {
        "group": group,
        "group_url": group_url,
        "students": students,
        "search": search,
    }
    return render(request, "groups/add_students.html", context=context)


@login_required(login_url=LOGIN_URL)
def group_attendance(request, group_id):
    """
    Yo'qlama: guruh talabalarini tanlangan kun (standart — bugun) uchun "Keldi" / "Kelmadi" deb belgilash.
    Ustoz faqat o'z guruhida, admin istalgan guruhda. Shu kun uchun qayta ochilsa — tahrirlanadi.
    """
    group = get_object_or_404(visible_groups(request.user), id=group_id)
    group_url = f"/groups/{group.id}/"
    today = timezone.localdate()

    try:
        raw_date = request.POST.get("date") or request.GET.get("date")
        lesson_date = datetime.strptime(raw_date, "%Y-%m-%d").date() if raw_date else today
    except ValueError:
        lesson_date = today

    if lesson_date > today:
        messages.error(request, "Kelajakdagi kun uchun yo'qlama qilib bo'lmaydi")
        return redirect(f"{group_url}attendance/")

    students = list(group.student_set.order_by("last_name", "first_name"))
    lesson = Lesson.objects.filter(group=group, date=lesson_date).first()

    if request.method == "POST":
        lesson, _ = Lesson.objects.get_or_create(group=group, date=lesson_date, defaults={"teacher": request.user})
        present = absent = 0
        for student in students:
            is_present = request.POST.get(f"student_{student.id}", "1") != "0"
            Attendance.objects.update_or_create(lesson=lesson, student=student, defaults={"is_present": is_present})
            present, absent = (present + 1, absent) if is_present else (present, absent + 1)

        messages.success(request, f"{lesson_date:%d.%m.%Y} uchun yo'qlama saqlandi: {present} ta keldi, {absent} ta kelmadi")
        return redirect(group_url)

    # Saqlangan holat ko'rsatiladi; yo'qlamasi yo'q (yoki keyin qo'shilgan) talabalar uchun standart — "Keldi"
    saved = dict(lesson.attendances.values_list("student_id", "is_present")) if lesson else {}
    for student in students:
        student.is_present = saved.get(student.id, True)
        student.is_unsaved = lesson is not None and student.id not in saved

    # Oxirgi darslar (tezkor o'tish va tahrirlash uchun)
    recent_lessons = (
        group.lessons.annotate(absent_count=Count("attendances", filter=Q(attendances__is_present=False)))
        .order_by("-date")[:8]
    )

    context = {
        "group": group,
        "group_url": group_url,
        "students": students,
        "lesson": lesson,
        "lesson_date": lesson_date,
        "today": today,
        "recent_lessons": recent_lessons,
    }
    return render(request, "groups/attendance.html", context=context)


@login_required(login_url=LOGIN_URL)
def group_journal(request, group_id):
    """Oylik davomat jurnali: qatorlarda talabalar, ustunlarda dars kunlari"""
    group = get_object_or_404(visible_groups(request.user), id=group_id)
    year, month, month_label = get_report_period(request)

    lessons = list(group.lessons.filter(date__year=year, date__month=int(month)).order_by("date"))
    for lesson in lessons:
        lesson.weekday = ("Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya")[lesson.date.weekday()]
    records = {
        (lesson_id, student_id): is_present
        for lesson_id, student_id, is_present in Attendance.objects.filter(lesson__in=lessons).values_list("lesson_id", "student_id", "is_present")
    }

    students = list(group.student_set.order_by("last_name", "first_name"))
    for student in students:
        student.cells = [records.get((lesson.id, student.id)) for lesson in lessons]
        student.present = sum(1 for cell in student.cells if cell is True)
        student.total = sum(1 for cell in student.cells if cell is not None)
        student.percent = round(student.present / student.total * 100) if student.total else None

    context = {
        "group": group,
        "lessons": lessons,
        "students": students,
        "month_label": month_label,
        "year": year,
        **get_month_nav(year, month),
    }
    return render(request, "groups/journal.html", context=context)


def filter_payments(request):
    """
    To'lovlar sahifasi va Excel eksporti uchun umumiy filtr.
    Qaytaradi: (to'lovlar queryset, shablon uchun filtr qiymatlari)
    """
    search    = request.GET.get("search", "").strip()
    date_from = request.GET.get("date_from", "")
    date_to   = request.GET.get("date_to", "")
    group_id  = request.GET.get("group", "")
    show_cancelled = request.GET.get("status") == "cancelled"

    # O'quvchi va guruh asosiy so'rovning o'zida JOIN orqali olinadi,
    # aks holda shablon har bir qator uchun 2 ta qo'shimcha so'rov yuboradi.
    # Odatda faqat faol to'lovlar, "Bekor qilinganlar" tanlansa — faqat bekor qilinganlar.
    if show_cancelled:
        payments = Payment.all_objects.filter(is_cancelled=True).select_related("student", "group")
    else:
        payments = Payment.objects.select_related("student", "group")

    # Guruh bo'yicha filtr: faqat mavjud guruh tanlangan bo'lsa qo'llanadi,
    # noto'g'ri yoki eskirgan id kelsa e'tiborsiz qoldiriladi
    groups = Group.objects.only("id", "name")
    selected_group = None
    if group_id:
        try:
            selected_group = groups.filter(id=UUID(group_id)).first()
        except ValueError:
            selected_group = None
        if selected_group:
            payments = payments.filter(group=selected_group)

    # Oy bo'yicha filtr: "1".."12" dan boshqa qiymat kelsa e'tiborsiz qoldiriladi
    month = request.GET.get("month", "")
    if month not in MonthChoices.values:
        month = ""
    if month:
        payments = payments.filter(month=month)

    if search:
        payments = payments.filter(
            Q(group__name__icontains=search) |
            Q(student__first_name__icontains=search) |
            Q(student__last_name__icontains=search) |
            Q(student__middle_name__icontains=search) |
            # O'chirilgan talaba/guruh to'lovlari ham qidiruvda topilsin
            Q(_student__icontains=search) |
            Q(_group__icontains=search)
        )

    # To'langan sana oralig'i, ikkala chegara ham kiradi
    try:
        if date_from:
            payments = payments.filter(paid_at__gte=datetime.strptime(date_from, "%Y-%m-%d").date())
        if date_to:
            payments = payments.filter(paid_at__lte=datetime.strptime(date_to, "%Y-%m-%d").date())
    except ValueError:
        pass  # noto'g'ri formatdagi sana e'tiborga olinmaydi

    filters = {
        "search": search,
        "date_from": date_from,
        "date_to": date_to,
        "groups": groups,
        "selected_group": selected_group,
        "months": MonthChoices.choices,
        "selected_month": month,
        "selected_month_label": MonthChoices(month).label if month else "",
        "show_cancelled": show_cancelled,
    }
    return payments, filters


@admin_required
def payments_page(request):
    payments, filters = filter_payments(request)

    page_obj, paginator = paginate_queryset(
        queryset=payments,
        page_number=request.GET.get("page"),
        per_page=10,
    )

    context = {
        "page_obj": page_obj,
        "page_range": paginator.get_elided_page_range(
            page_obj.number,
            on_each_side=1,
            on_ends=1,
        ),
        "total": payments.aggregate(total=Sum("amount"))["total"] or 0,
        "cancelled_count": Payment.all_objects.filter(is_cancelled=True).count(),
        **filters,
    }
    return render(request, "payments/list.html", context=context)


@admin_required
def export_payments(request):
    """To'lovlar sahifasidagi joriy filtrlar bo'yicha Excel fayl"""
    payments, filters = filter_payments(request)

    rows = [
        (
            index,
            payment.get_student or "-",
            payment.get_group or "-",
            payment.get_month_display(),
            payment.year,
            payment.amount,
            payment.paid_at,
            payment.created_by or "-",
        )
        for index, payment in enumerate(payments, start=1)
    ]

    wb, ws = excel.new_workbook()
    ws.title = "To'lovlar"
    title = "Bekor qilingan to'lovlar" if filters["show_cancelled"] else "To'lovlar"
    excel.add_table(
        ws,
        title=f"{title} ({timezone.localtime():%d.%m.%Y %H:%M} holatiga)",
        headers=["№", "F.I.Sh", "Guruh", "Oy", "Yil", "Summa", "To'langan sana", "Kiritgan"],
        rows=rows,
        money_columns=(5,),
        total_columns=(5,),
    )
    return excel.xlsx_response(wb, f"tolovlar_{timezone.localtime():%Y-%m-%d}.xlsx")


@admin_required
def add_payment(request):
    # Guruh sahifasidan kelinganda forma oldindan to'ldiriladi: ?student=...&group=...&year=...&month=...&amount=...
    initial = {field: request.GET[field] for field in ("student", "group", "year", "month", "amount") if request.GET.get(field)}
    form = PaymentForm(initial=initial)

    if request.method == "POST":
        form = PaymentForm(request.POST)

        # Summa (0 dan katta, oylik jami guruh narxidan oshmasligi), yil va guruh a'zoligi
        # PaymentForm.clean() da tekshiriladi, xato bo'lsa forma maydon ostida xabar bilan qaytadi
        if form.is_valid():
            new_payment = form.save(commit=False)
            new_payment.created_by = request.user.full_name.strip()
            new_payment.save()

            messages.success(request, "To'lov muvaffaqiyatli qo'shildi")
            return redirect(get_next_url(request, "/payments/"))

    context = {
        "form": form,
        "title": "To'lov qo'shish",
    }
    return render(request, "create.html", context=context)


@admin_required
def edit_payment(request, payment_id):
    payment = get_object_or_404(Payment, id=payment_id)
    form = PaymentForm(instance=payment)

    if request.method == "POST":
        form = PaymentForm(request.POST, instance=payment)

        # Avval mavjud bo'lmagan "edit_payment.html" chaqirilardi (500 xato).
        # Endi barcha tekshiruvlar formada: xato bo'lsa shu sahifa xabar bilan qayta ochiladi
        if form.is_valid():
            form.save()
            messages.success(request, "To'lov ma'lumotlari muvaffaqiyatli tahrirlandi")
            return redirect("/payments/")

    context = {
        "title": "To'lov ma'lumotlarini tahrirlash",
        "form": form,
    }
    return render(request, "edit.html", context=context)


@admin_required
def delete_payment(request, payment_id):
    """To'lov o'chirilmaydi, bekor qilingan deb belgilanadi: hisobotlardan chiqadi, lekin tarix saqlanadi"""
    payment = get_object_or_404(Payment, id=payment_id)

    if request.method == "POST":
        payment.is_cancelled = True
        payment.cancelled_at = timezone.now()
        payment.cancelled_by = request.user.full_name.strip()
        payment.save(update_fields=["is_cancelled", "cancelled_at", "cancelled_by", "updated"])
        messages.success(request, "To'lov bekor qilindi")
        return redirect("/payments/")

    context = {
        "title": "To'lovni bekor qilish",
        "question": f"\"{payment.get_student}\" ning {payment.get_month_display()} {payment.year} uchun {int(payment.amount):,} so'mlik to'lovini bekor qilishga ishonchingiz komilmi?".replace(",", " "),
        "note": "To'lov o'chirilmaydi: u tushum va qarzdorlik hisoblaridan chiqariladi, lekin \"Bekor qilinganlar\" ro'yxatida saqlanib qoladi.",
        "confirm_text": "Ha, bekor qilish",
        "cancel_url": "/payments/",
    }
    return render(request, "delete.html", context=context)


def get_month_nav(year, month):
    """Oldingi/keyingi oy havolalari uchun"""
    first = month_start(year, month)
    prev_month = first - timedelta(days=1)
    next_month = month_end(year, month) + timedelta(days=1)
    return {
        "prev": {"year": prev_month.year, "month": prev_month.month},
        "next": {"year": next_month.year, "month": next_month.month},
    }


def expenses_url(day):
    """Chiqimlar sahifasi shu kun turgan oyda ochiladi: eski sanali chiqim saqlangach ko'zdan yo'qolmasin"""
    return f"/expenses/?year={day.year}&month={day.month}"


@admin_required
def expenses_page(request):
    """Tanlangan oyda (standart — joriy oy) chiqqan pul"""
    year, month, month_label = get_report_period(request)
    search = request.GET.get("search", "").strip()
    category = request.GET.get("category", "")
    if category not in Expense.Categories.values:
        category = ""

    expenses = Expense.objects.filter(paid_at__gte=month_start(year, month), paid_at__lte=month_end(year, month)).select_related("user")
    if search:
        expenses = expenses.filter(
            Q(user__first_name__icontains=search) |
            Q(user__last_name__icontains=search) |
            Q(user__middle_name__icontains=search) |
            Q(_user__icontains=search) |
            Q(description__icontains=search)
        )
    if category:
        expenses = expenses.filter(category=category)

    page_obj, paginator = paginate_queryset(
        queryset=expenses,
        page_number=request.GET.get("page"),
        per_page=10,
    )

    context = {
        "page_obj": page_obj,
        "page_range": paginator.get_elided_page_range(
            page_obj.number,
            on_each_side=1,
            on_ends=1
        ),
        "search": search,
        "categories": Expense.Categories.choices,
        "selected_category": category,
        "year": year,
        "month": month,
        "month_label": month_label,
        "total": expenses.aggregate(total=Sum("amount"))["total"] or 0,
        **get_month_nav(year, month),
    }
    return render(request, "expenses/list.html", context=context)


@admin_required
def add_expense(request):
    form = ExpenseForm()

    if request.method == "POST":
        form = ExpenseForm(request.POST)

        if form.is_valid():
            expense = form.save(commit=False)
            expense.created_by = request.user.full_name
            expense.save()

            messages.success(request, "Chiqim muvaffaqiyatli qo'shildi")
            return redirect(expenses_url(expense.paid_at))

    context = {
        "form": form,
        "title": "Chiqim qo'shish",
    }
    return render(request, "create.html", context=context)


@admin_required
def expense_detail(request, expense_id):
    expense = get_object_or_404(Expense, id=expense_id)

    context = {
        "expense": expense,
    }
    return render(request, "expenses/detail.html", context)


@admin_required
def edit_expense(request, expense_id):
    expense = get_object_or_404(Expense, id=expense_id)
    form = ExpenseForm(instance=expense)

    if request.method == "POST":
        form = ExpenseForm(request.POST, instance=expense)

        if form.is_valid():
            form.save()
            messages.success(request, "Chiqim ma'lumotlari muvaffaqiyatli tahrirlandi")
            return redirect(expenses_url(expense.paid_at))

    context = {
        "title": "Chiqim ma'lumotlarini tahrirlash",
        "form": form,
    }
    return render(request, "edit.html", context=context)


@admin_required
def delete_expense(request, expense_id):
    expense = get_object_or_404(Expense, id=expense_id)

    if request.method == "POST":
        expense.delete()
        messages.success(request, "Chiqim muvaffaqiyatli o'chirildi")
        return redirect("/expenses/")

    context = {
        "object": str(expense),
        "title": "Chiqimni o'chirish",
        "cancel_url": "/expenses/",
    }
    return render(request, "delete.html", context=context)




@admin_required
def students_page(request):
    search = request.GET.get('search', '')

    only_debtors = request.GET.get("debt") == "1"

    # Guruhlar har bir qator uchun alohida so'ralmasligi uchun oldindan yuklanadi
    students = Student.objects.prefetch_related("groups").filter(
            Q(first_name__icontains=search) |
            Q(last_name__icontains=search) |
            Q(middle_name__icontains=search) |
            Q(email__icontains=search) |
            Q(phone_number__icontains=search)
        )

    # Joriy oy bo'yicha qarzdorlik: {student_id: qarz}, faqat qarzi borlar
    now = datetime.now()
    debts = get_student_debts(now.year, now.month)
    # O'tgan oylardan qolgan qarz: {student_id: barcha guruhlari bo'yicha jami}
    old_debts = {}
    for (student_id, _), debt in get_old_debts(now.year, now.month).items():
        old_debts[student_id] = old_debts.get(student_id, 0) + debt
    debtor_ids = debts.keys() | old_debts.keys()

    if only_debtors:
        students = students.filter(id__in=debtor_ids)

    page_obj, paginator = paginate_queryset(
        queryset=students,
        page_number=request.GET.get("page"),
        per_page=10,
    )

    # Shablonda lug'atdan kalit bo'yicha o'qib bo'lmagani uchun qarz har bir talabaga biriktiriladi
    page_obj.object_list = list(page_obj.object_list)
    for student in page_obj.object_list:
        student.debt = debts.get(student.id, 0)
        student.old_debt = old_debts.get(student.id, 0)

    context = {
        "page_obj": page_obj,
        "page_range": paginator.get_elided_page_range(
            page_obj.number,
            on_each_side=1,
            on_ends=1
        ),
        "search": search,
        "only_debtors": only_debtors,
        "debtors_count": len(debtor_ids),
        "month_name": MonthChoices(str(now.month)).label,
    }
    return render(request, "students/list.html", context=context)


@admin_required
def add_student(request):
    # Guruh sahifasidan kelinganda shu guruh oldindan tanlangan bo'ladi: ?group=...
    initial = {"groups": [request.GET["group"]]} if request.GET.get("group") else {}
    form = StudentForm(initial=initial)

    if request.method == "POST":
        form = StudentForm(request.POST)

        if form.is_valid():
            new_student = form.save(commit=False)
            new_student.save()
            form.save_m2m()

            messages.success(request, "Talaba muvaffaqiyatli qo'shildi")
            return redirect(get_next_url(request, "/students/"))

    context = {
        "form": form,
        "title": "Talaba qo'shish",
    }
    return render(request, "create.html", context=context)


@admin_required
def edit_student(request, student_id):
    student = get_object_or_404(Student, id=student_id)
    form = StudentForm(instance=student)

    if request.method == "POST":
        form = StudentForm(request.POST, instance=student)

        if form.is_valid():
            form.save()
            messages.success(request, "Talaba ma'lumotlari muvaffaqiyatli o'zgartirildi")
            return redirect(get_next_url(request, "/students/"))

    context = {
        "title": "Talaba ma'lumotlarini tahrirlash",
        "form": form,
    }
    return render(request, "edit.html", context=context)


@admin_required
def delete_student(request, student_id):
    student = get_object_or_404(Student, id=student_id)

    if request.method == "POST":
        student.delete()
        messages.success(request, "Talaba muvaffaqiyatli o'chirildi")
        return redirect("/students/")

    context = {
        "object": student.first_name + " " + student.last_name,
        "title": "Talabani o'chirish",
        "cancel_url": "/students/",
    }
    return render(request, "delete.html", context=context)


@admin_required
def employees_page(request):
    search = request.GET.get('search', '')

    employees = User.objects.filter(
            Q(first_name__icontains=search) |
            Q(last_name__icontains=search) |
            Q(middle_name__icontains=search) |
            Q(phone_number__icontains=search)
        )

    page_obj, paginator = paginate_queryset(
        queryset=employees,
        page_number=request.GET.get("page"),
        per_page=10,
    )

    context = {
        "page_obj": page_obj,
        "page_range": paginator.get_elided_page_range(
            page_obj.number,
            on_each_side=1,
            on_ends=1
        ),
        "search": search,
    }
    return render(request, "employees/list.html", context=context)


@admin_required
def employee_detail(request, employee_id):
    employee = get_object_or_404(User, id=employee_id)

    # Xodimga (ustoz sifatida) biriktirilgan guruhlar va har biridagi o'quvchilar soni
    groups = employee.group_set.select_related("subject").annotate(students_count=Count("student"))

    context = {
        "employee": employee,
        "groups": groups,
    }
    return render(request, "employees/detail.html", context=context)


@admin_required
def add_employee(request):
    # Parol (ikki marta, tasdiqlash bilan) formada majburiy; rol ro'yxati joriy foydalanuvchiga qarab cheklanadi
    form = EmployeeForm(request_user=request.user)

    if request.method == "POST":
        form = EmployeeForm(request.POST, request.FILES, request_user=request.user)

        if form.is_valid():
            form.save()     # parol set_password() orqali xeshlangan holda saqlanadi

            messages.success(request, "Xodim muvaffaqiyatli qo'shildi")
            return redirect("/employees/")

    context = {
        "form": form,
        "title": "Xodim qo'shish",
    }
    return render(request, "create.html", context=context)


def can_manage_employee(request, employee):
    """Administrator superadminni boshqara olmaydi; superadmin hammani boshqaradi"""
    return is_superadmin(request.user) or not is_superadmin(employee)


@admin_required
def edit_employee(request, employee_id):
    employee = get_object_or_404(User, id=employee_id)
    if not can_manage_employee(request, employee):
        messages.error(request, "Superadmin ma'lumotlarini faqat superadmin o'zgartira oladi")
        return redirect("/employees/")

    form = EmployeeForm(instance=employee, request_user=request.user)

    if request.method == "POST":
        form = EmployeeForm(request.POST, request.FILES, instance=employee, request_user=request.user)

        if form.is_valid():
            form.save()     # yangi parol kiritilgan bo'lsa almashtiriladi, bo'sh bo'lsa eskisi qoladi
            messages.success(request, "Xodim ma'lumotlari muvaffaqiyatli o'zgartirildi")
            return redirect("/employees/")

    context = {
        "title": "Xodim ma'lumotlarini tahrirlash",
        "form": form,
    }
    return render(request, "edit.html", context=context)


@admin_required
def delete_employee(request, employee_id):
    employee = get_object_or_404(User, id=employee_id)

    if employee.pk == request.user.pk:
        messages.error(request, "O'zingizni o'chira olmaysiz")
        return redirect("/employees/")
    if not can_manage_employee(request, employee):
        messages.error(request, "Superadminni faqat superadmin o'chira oladi")
        return redirect("/employees/")

    if request.method == "POST":
        try:
            employee.delete()
        except ProtectedError:
            # Group.teacher = PROTECT: guruhi bor ustozni o'chirib bo'lmaydi (avval 500 xato berardi)
            groups = ", ".join(employee.group_set.values_list("name", flat=True))
            messages.error(request, f"Xodimni o'chirib bo'lmaydi: u quyidagi guruhlarga ustoz — {groups}. Avval guruhlarga boshqa ustoz biriktiring.")
            return redirect("/employees/")
        messages.success(request, "Xodim muvaffaqiyatli o'chirildi")
        return redirect("/employees/")

    context = {
        "object": employee.first_name + " " + employee.last_name,
        "title": "Xodimni o'chirish",
        "cancel_url": "/employees/",
    }
    return render(request, "delete.html", context=context)


# ---------------------------------------------------------------------------
# Excel hisobotlari
# ---------------------------------------------------------------------------

def get_report_period(request):
    """?year=2026&month=12 — noto'g'ri yoki berilmagan bo'lsa joriy oy olinadi"""
    now = datetime.now()
    try:
        year = int(request.GET.get("year", now.year))
    except ValueError:
        year = now.year
    if not 2000 <= year <= 2100:
        year = now.year
    month = request.GET.get("month", "")
    if month not in MonthChoices.values:
        month = str(now.month)
    return year, month, MonthChoices(month).label


def get_membership_rows(year, month):
    """Har bir "talaba - guruh" a'zoligi uchun: talaba, guruh, narx, to'langan, qarz"""
    debts = get_membership_debts(year, month)
    prices = get_membership_prices(year, month)
    paid = {
        (student_id, group_id): total
        for student_id, group_id, total in (
            Payment.objects.filter(year=year, month=month, student__isnull=False, group__isnull=False)
            .values("student", "group").annotate(total=Sum("amount"))
            .values_list("student", "group", "total")
        )
    }
    students = Student.objects.in_bulk([student_id for student_id, _ in debts])
    groups = Group.objects.select_related("subject", "teacher").in_bulk([group_id for _, group_id in debts])

    rows = []
    for (student_id, group_id), debt in debts.items():
        student, group = students[student_id], groups[group_id]
        rows.append({
            "student": student,
            "group": group,
            "price": prices[(student_id, group_id)],
            "paid": paid.get((student_id, group_id), 0),
            "debt": debt,
        })
    rows.sort(key=lambda r: (r["student"].last_name, r["student"].first_name, r["group"].name))
    return rows


@admin_required
def export_debtors(request):
    """Qarzdorlar ro'yxati (talaba - guruh kesimida) Excel faylda: tanlangan oy qarzi va undan oldingi oylar qarzi"""
    year, month, month_label = get_report_period(request)
    old_debts = get_old_debts(year, month)

    rows = []
    for r in get_membership_rows(year, month):
        r["old_debt"] = old_debts.pop((r["student"].id, r["group"].id), 0)
        if r["debt"] > 0 or r["old_debt"] > 0:
            rows.append(r)

    # Qolganlari shu oyda guruhda o'qimagan (chiqib ketgan), lekin eski qarzi bor
    students = Student.objects.in_bulk([student_id for student_id, _ in old_debts])
    groups = Group.objects.select_related("teacher").in_bulk([group_id for _, group_id in old_debts])
    for (student_id, group_id), debt in old_debts.items():
        rows.append({"student": students[student_id], "group": groups[group_id], "price": "-", "paid": 0, "debt": 0, "old_debt": debt})
    rows.sort(key=lambda r: (r["student"].last_name, r["student"].first_name, r["group"].name))

    wb, ws = excel.new_workbook()
    ws.title = "Qarzdorlar"
    excel.add_table(
        ws,
        title=f"Qarzdorlar ro'yxati — {month_label} {year}",
        headers=["№", "F.I.Sh", "Telefon", "Guruh", "Ustoz", "Guruh narxi", "To'langan", f"Qarz ({month_label})", "Eski qarz", "Jami qarz"],
        rows=[
            (
                index,
                r["student"].full_name.strip(),
                r["student"].phone_number or "-",
                r["group"].name,
                r["group"].teacher.full_name.strip() if r["group"].teacher else "-",
                r["price"],
                r["paid"],
                r["debt"],
                r["old_debt"],
                r["debt"] + r["old_debt"],
            )
            for index, r in enumerate(rows, start=1)
        ],
        money_columns=(5, 6, 7, 8, 9),
        total_columns=(6, 7, 8, 9),
    )
    return excel.xlsx_response(wb, f"qarzdorlar_{year}-{int(month):02d}.xlsx")


@admin_required
def export_monthly_report(request):
    """
    Oylik hisobot (4 varaq): umumiy ko'rsatkichlar, guruhlar kesimi, oyning barcha to'lovlari, davomat.
    Kutilgan summa shu oyda o'qigan talabalar va shu oydagi narxlar bo'yicha hisoblanadi (qarang: get_membership_prices).
    """
    year, month, month_label = get_report_period(request)
    membership_rows = get_membership_rows(year, month)
    payments = Payment.objects.filter(year=year, month=month).select_related("student", "group")
    cash = get_month_cash(year, month)

    paid_total = payments.aggregate(total=Sum("amount"))["total"] or 0
    expected_total = sum(r["price"] for r in membership_rows)
    debt_total = sum(r["debt"] for r in membership_rows)
    debtors = {r["student"].id for r in membership_rows if r["debt"] > 0}

    wb, ws = excel.new_workbook()

    # 1-varaq: umumiy ko'rsatkichlar
    ws.title = "Umumiy"
    excel.add_table(
        ws,
        title=f"Oylik hisobot — {month_label} {year}",
        headers=["Ko'rsatkich", "Qiymat"],
        rows=[
            ("Kutilgan tushum (guruh narxlari bo'yicha)", expected_total),
            (f"{month_label} uchun to'langan", paid_total),
            ("Qarzdorlik", debt_total),
            (f"{month_label}da tushgan pul (boshqa oylar uchun to'lovlar ham)", cash["received"]),
            (f"{month_label}da chiqqan xarajat (maosh bilan)", cash["expense"]),
            ("Sof foyda (tushgan pul − xarajat)", cash["profit"]),
        ],
        money_columns=(1,),
    )
    next_row = ws.max_row + 2
    for label, value in (
        ("To'lovlar soni", payments.count()),
        ("Qarzdor talabalar soni", len(debtors)),
        ("To'lov foizi", f"{round((expected_total - debt_total) / expected_total * 100) if expected_total else 0}%"),
    ):
        ws.cell(row=next_row, column=1, value=label)
        ws.cell(row=next_row, column=2, value=value)
        next_row += 1
    ws.cell(row=next_row + 1, column=1, value="Eslatma: kutilgan summa shu oyda o'qigan talabalar va shu oydagi narxlar bo'yicha hisoblangan. 25.12.2026 gacha qo'shilgan talabalarning sanasi taxminiy.").font = excel.Font(italic=True, color="64748B")
    excel.autosize(ws)

    # 2-varaq: guruhlar kesimi
    by_group = {}
    for r in membership_rows:
        item = by_group.setdefault(r["group"].id, {"group": r["group"], "price": r["price"], "count": 0, "paid": 0, "debt": 0, "debtors": 0})
        item["count"] += 1
        item["paid"] += r["paid"]
        item["debt"] += r["debt"]
        item["debtors"] += 1 if r["debt"] > 0 else 0

    ws2 = wb.create_sheet("Guruhlar")
    excel.add_table(
        ws2,
        title=f"Guruhlar kesimi — {month_label} {year}",
        headers=["№", "Guruh", "Fan", "Ustoz", "Talabalar", "Narx", "Kutilgan", "To'langan", "Qarz", "Qarzdorlar"],
        rows=[
            (
                index,
                item["group"].name,
                item["group"].subject.name,
                item["group"].teacher.full_name.strip() if item["group"].teacher else "-",
                item["count"],
                item["price"],
                item["price"] * item["count"],
                item["paid"],
                item["debt"],
                item["debtors"],
            )
            for index, item in enumerate(sorted(by_group.values(), key=lambda i: i["group"].name), start=1)
        ],
        money_columns=(5, 6, 7, 8),
        total_columns=(6, 7, 8),
    )

    # 3-varaq: oyning barcha to'lovlari
    ws3 = wb.create_sheet("To'lovlar")
    excel.add_table(
        ws3,
        title=f"{month_label} {year} uchun to'lovlar",
        headers=["№", "F.I.Sh", "Guruh", "Summa", "To'langan sana", "Kiritgan"],
        rows=[
            (index, p.get_student or "-", p.get_group or "-", p.amount, p.paid_at, p.created_by or "-")
            for index, p in enumerate(payments, start=1)
        ],
        money_columns=(3,),
        total_columns=(3,),
    )

    # 4-varaq: davomat (talaba - guruh kesimida, yo'qlama qilingan darslar bo'yicha)
    attendance = get_month_attendance(year, month)
    att_students = Student.objects.in_bulk([student_id for student_id, _ in attendance])
    att_groups = Group.objects.in_bulk([group_id for _, group_id in attendance])
    att_rows = sorted(
        (
            (att_groups[group_id].name, att_students[student_id].full_name.strip(), item["total"], item["present"],
             item["total"] - item["present"], round(item["present"] / item["total"] * 100) if item["total"] else 0)
            for (student_id, group_id), item in attendance.items()
        ),
        key=lambda row: (row[0], row[1]),
    )
    ws4 = wb.create_sheet("Davomat")
    excel.add_table(
        ws4,
        title=f"Davomat — {month_label} {year}",
        headers=["№", "Guruh", "F.I.Sh", "Darslar", "Keldi", "Kelmadi", "Davomat, %"],
        rows=[(index, *row) for index, row in enumerate(att_rows, start=1)],
    )

    return excel.xlsx_response(wb, f"oylik_hisobot_{year}-{int(month):02d}.xlsx")


# ---------------------------------------------------------------------------
# Talaba sahifasi
# ---------------------------------------------------------------------------

@admin_required
def student_detail(request, student_id):
    """Talabaning guruhlari, oyma-oy qarzi, to'lovlari va davomati"""
    student = get_object_or_404(Student, id=student_id)
    billing = get_student_billing(student)

    attendance = student.attendances.select_related("lesson__group").order_by("-lesson__date")
    totals = attendance.aggregate(total=Count("id"), present=Count("id", filter=Q(is_present=True)))

    context = {
        "student": student,
        "enrollments": student.enrollments.select_related("group__subject", "group__teacher"),
        "billing": billing,
        "debt_total": sum(row["debt"] for row in billing),
        "has_estimated": any(row["is_estimated"] for row in billing),
        "payments": Payment.all_objects.filter(student=student).select_related("group"),
        "paid_total": Payment.objects.filter(student=student).aggregate(total=Sum("amount"))["total"] or 0,
        "attendance": attendance[:20],
        "attendance_total": totals["total"],
        "attendance_present": totals["present"],
        "attendance_percent": round(totals["present"] / totals["total"] * 100) if totals["total"] else None,
    }
    return render(request, "students/detail.html", context=context)


@admin_required
def edit_enrollment(request, enrollment_id):
    """Guruhga qo'shilgan/chiqqan sanani tuzatish"""
    enrollment = get_object_or_404(Enrollment.objects.select_related("student", "group"), id=enrollment_id)
    form = EnrollmentForm(instance=enrollment)

    if request.method == "POST":
        form = EnrollmentForm(request.POST, instance=enrollment)

        if form.is_valid():
            form.save()
            messages.success(request, "Sana saqlandi")
            return redirect(f"/students/{enrollment.student_id}/")

    context = {
        "title": f"{enrollment.student.full_name.strip()} — {enrollment.group.name}: o'qigan davri",
        "back_url": f"/students/{enrollment.student_id}/",
        "form": form,
    }
    return render(request, "edit.html", context=context)


# ---------------------------------------------------------------------------
# Xodimlar maoshi
# ---------------------------------------------------------------------------

@admin_required
def salaries_page(request):
    year, month, month_label = get_report_period(request)
    rows = get_salary_rows(year, month)

    context = {
        "rows": rows,
        "year": year,
        "month": month,
        "month_label": month_label,
        "salary_total": sum(row["salary"] for row in rows),
        "paid_total": sum(row["paid"] for row in rows),
        "rest_total": sum(row["rest"] for row in rows if row["rest"] > 0),
        **get_month_nav(year, month),
    }
    return render(request, "salaries/list.html", context=context)


@admin_required
def set_salary_rate(request, teacher_id):
    teacher = get_object_or_404(User, id=teacher_id)
    year, month, _ = get_report_period(request)
    rate = SalaryRate.objects.filter(teacher=teacher, start__lte=month_start(year, month)).order_by("-start").first()

    initial = {"year": year, "month": month}
    if teacher.role != UserRoles.TEACHER:
        initial["kind"] = SalaryRate.Kinds.FIXED
    if rate:
        initial.update(kind=rate.kind, value=rate.value)
    form = SalaryRateForm(initial=initial)

    if request.method == "POST":
        form = SalaryRateForm(request.POST)

        if form.is_valid():
            form.save(teacher)
            messages.success(request, f"{teacher.full_name.strip()} uchun maosh sharti saqlandi")
            return redirect(f"/salaries/?year={year}&month={month}")

    context = {
        "title": f"{teacher.full_name.strip()}: maosh sharti",
        "back_url": f"/salaries/?year={year}&month={month}",
        "form": form,
    }
    return render(request, "edit.html", context=context)


@admin_required
def pay_salary(request, teacher_id):
    """Maosh berish: shu oyga bog'langan chiqim yaratiladi"""
    teacher = get_object_or_404(User, id=teacher_id)
    year, month, month_label = get_report_period(request)
    row = next((row for row in get_salary_rows(year, month) if row["teacher"].id == teacher.id), None)
    if row is None or row["rate"] is None:
        messages.error(request, "Avval maosh shartini belgilang")
        return redirect(f"/salaries/?year={year}&month={month}")

    form = SalaryPaymentForm(initial={
        "amount": row["rest"] if row["rest"] > 0 else None,
        "description": f"{month_label} {year} uchun maosh",
    })

    if request.method == "POST":
        form = SalaryPaymentForm(request.POST)

        if form.is_valid():
            expense = form.save(commit=False)
            expense.category = Expense.Categories.SALARY
            expense.user = teacher
            expense.salary_year = year
            expense.salary_month = month
            expense.created_by = request.user.full_name.strip()
            expense.save()
            messages.success(request, f"{teacher.full_name.strip()}: {month_label} {year} maoshi chiqimlarga yozildi")
            return redirect(f"/salaries/?year={year}&month={month}")

    context = {
        "title": f"{teacher.full_name.strip()}: {month_label} {year} maoshi",
        "back_url": f"/salaries/?year={year}&month={month}",
        "form": form,
    }
    return render(request, "create.html", context=context)


# ---------------------------------------------------------------------------
# O'zgarishlar tarixi
# ---------------------------------------------------------------------------

@admin_required
def history_page(request):
    search = request.GET.get("search", "").strip()
    object_type = request.GET.get("type", "")
    action = request.GET.get("action", "")

    logs = ChangeLog.objects.all()
    if search:
        logs = logs.filter(Q(object_name__icontains=search) | Q(user_name__icontains=search))
    if object_type in ChangeLog.Types.values:
        logs = logs.filter(object_type=object_type)
    if action in ChangeLog.Actions.values:
        logs = logs.filter(action=action)

    page_obj, paginator = paginate_queryset(
        queryset=logs,
        page_number=request.GET.get("page"),
        per_page=20,
    )

    context = {
        "page_obj": page_obj,
        "page_range": paginator.get_elided_page_range(
            page_obj.number,
            on_each_side=1,
            on_ends=1
        ),
        "search": search,
        "types": ChangeLog.Types.choices,
        "actions": ChangeLog.Actions.choices,
        "selected_type": object_type,
        "selected_action": action,
    }
    return render(request, "history/list.html", context=context)


# ---------------------------------------------------------------------------
# Ketma-ket kelmaganlar bilan aloqa
# ---------------------------------------------------------------------------

@admin_required
def add_absence_contact(request, group_id, student_id):
    """Ketma-ket kelmagan talaba bilan bog'lanilganini izohi bilan belgilash"""
    group = get_object_or_404(Group, id=group_id)
    student = get_object_or_404(Student, id=student_id)
    item = next((item for item in get_consecutive_absentees([group]) if item["student"].id == student.id), None)
    if item is None:
        return redirect("/")    # talaba endi ro'yxatda yo'q

    form = AbsenceContactForm()

    if request.method == "POST":
        form = AbsenceContactForm(request.POST)

        if form.is_valid():
            contact = form.save(commit=False)
            contact.student = student
            contact.group = group
            contact.last_absence = item["dates"][-1]
            contact.created_by = request.user.full_name.strip()
            contact.save()
            return redirect("/")

    context = {
        "title": f"{student.full_name.strip()} bilan bog'landim",
        "back_url": "/",
        "submit_text": "Saqlash",
        "form": form,
    }
    return render(request, "create.html", context=context)

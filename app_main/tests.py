from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.test import TestCase
from django.utils import timezone
from openpyxl import load_workbook

from app_main.models import Attendance, ChangeLog, Enrollment, Expense, Group, GroupTerm, Lesson, Payment, SalaryRate, Student, Subject
from app_main.utils import get_group_price, get_membership_debts, get_old_debts, get_salary_rows, get_student_billing
from app_users.enums import UserRoles
from app_users.models import User


class BaseCase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("Admin", "Bir", "+998901110001", role=UserRoles.ADMIN)
        self.teacher = User.objects.create_user("Ustoz", "Bir", "+998901110002")
        self.teacher2 = User.objects.create_user("Ustoz", "Ikki", "+998901110003")
        self.subject = Subject.objects.create(name="Fan")
        self.group = Group.objects.create(name="G1", subject=self.subject, teacher=self.teacher, price=Decimal(300))
        self.student = Student.objects.create(first_name="Ali", last_name="Valiyev")
        self.key = (self.student.id, self.group.id)
        self.client.force_login(self.admin)

        self.today = timezone.localdate()
        self.this = self.today.replace(day=1)
        self.prev = (self.this - timedelta(days=1)).replace(day=1)
        self.prev2 = (self.prev - timedelta(days=1)).replace(day=1)
        self.next = (self.this + timedelta(days=32)).replace(day=1)

    def debts(self, month):
        return get_membership_debts(month.year, str(month.month))

    def enroll(self, joined_at, left_at=None):
        self.student.groups.add(self.group)
        enrollment = self.student.enrollments.get(left_at=None)
        enrollment.joined_at = joined_at
        enrollment.save()
        if left_at:
            self.student.groups.remove(self.group)
            Enrollment.objects.filter(pk=enrollment.pk).update(left_at=left_at)
        return enrollment

    def pay(self, month, amount, **kwargs):
        return Payment.objects.create(student=self.student, group=self.group, year=month.year, month=str(month.month), amount=amount, **kwargs)


class EnrollmentTests(BaseCase):
    def test_every_way_of_changing_membership_is_tracked(self):
        self.client.post(f"/groups/{self.group.id}/add-students/", {"students": [self.student.id]})
        self.assertEqual(self.student.enrollments.get().joined_at, self.today)
        Enrollment.objects.update(joined_at=self.prev)

        self.client.post(f"/groups/{self.group.id}/remove-student/{self.student.id}/")
        self.assertEqual(self.student.enrollments.get().left_at, self.today)

        # shu kuni qaytarilsa, eski davr davom etadi
        data = {"first_name": "Ali", "last_name": "Valiyev", "groups": [self.group.id]}
        self.client.post(f"/edit-student/{self.student.id}/", data)
        self.assertIsNone(self.student.enrollments.get().left_at)
        self.client.post(f"/edit-student/{self.student.id}/", data)
        self.assertEqual(self.student.enrollments.count(), 1)

        self.student.groups.clear()
        self.assertEqual(self.student.enrollments.get().left_at, self.today)

    def test_same_day_mistake_leaves_no_debt(self):
        self.student.groups.add(self.group)
        self.student.groups.remove(self.group)
        self.assertFalse(Enrollment.objects.exists())

    def test_debt_only_for_studied_months(self):
        self.enroll(self.prev + timedelta(days=9), left_at=self.prev + timedelta(days=20))
        self.assertNotIn(self.key, self.debts(self.prev2))
        self.assertEqual(self.debts(self.prev)[self.key], 300)
        self.assertNotIn(self.key, self.debts(self.this))

    def test_former_student_can_pay_old_debt(self):
        self.enroll(self.prev, left_at=self.prev + timedelta(days=20))
        data = {"student": self.student.id, "group": self.group.id, "paid_at": self.today, "year": self.prev.year, "month": self.prev.month, "amount": 300}
        self.assertEqual(self.client.post("/add-payment/", data).status_code, 302)
        self.assertEqual(self.debts(self.prev)[self.key], 0)

    def test_stranger_cannot_pay(self):
        data = {"student": self.student.id, "group": self.group.id, "paid_at": self.today, "year": self.this.year, "month": self.this.month, "amount": 300}
        self.assertIn("group", self.client.post("/add-payment/", data).context["form"].errors)

    def test_edit_dates(self):
        enrollment = self.enroll(self.prev)
        Enrollment.objects.update(is_estimated=True)
        url = f"/edit-enrollment/{enrollment.id}/"
        self.assertEqual(self.client.post(url, {"joined_at": self.today + timedelta(days=1)}).status_code, 200)
        self.assertEqual(self.client.post(url, {"joined_at": self.prev2}).status_code, 302)
        enrollment.refresh_from_db()
        self.assertEqual((enrollment.joined_at, enrollment.is_estimated), (self.prev2, False))


class OldDebtTests(BaseCase):
    def old(self):
        return get_old_debts(self.this.year, self.this.month)

    def excel_rows(self):
        sheet = load_workbook(BytesIO(self.client.get("/students/debtors/export/").content)).active
        return [row for row in sheet.iter_rows(min_row=4, values_only=True) if isinstance(row[0], int)]

    def test_shown_everywhere_when_current_month_is_paid(self):
        self.enroll(self.prev2)
        self.pay(self.prev2, 300)
        self.pay(self.prev, 100)
        self.pay(self.this, 300)
        self.assertEqual(self.old(), {self.key: 200})

        page = self.client.get("/students/?debt=1")
        self.assertEqual((page.context["debtors_count"], len(page.context["page_obj"])), (1, 1))
        self.assertContains(page, "Eski qarz: 200")
        self.assertContains(self.client.get(f"/groups/{self.group.id}/"), "Eski qarz: 200")
        dashboard = self.client.get("/").context
        self.assertEqual((dashboard["debt"], dashboard["old_debt"], dashboard["debtors_count"]), (0, 200, 1))
        self.assertEqual(self.excel_rows()[0][7:], (0, 200, 200))

        self.pay(self.prev, 200)
        self.assertEqual(self.old(), {})
        self.assertEqual(self.client.get("/students/?debt=1").context["debtors_count"], 0)
        self.assertEqual(self.excel_rows(), [])

    def test_current_month_is_not_old_and_cancelled_payment_does_not_count(self):
        self.enroll(self.prev)
        self.pay(self.prev, 300, is_cancelled=True)
        self.assertEqual(self.old(), {self.key: 300})
        self.assertEqual(self.debts(self.this)[self.key], 300)
        self.assertEqual(self.excel_rows()[0][7:], (300, 300, 600))

    def test_former_student_stays_in_debtors(self):
        self.enroll(self.prev, left_at=self.prev + timedelta(days=20))
        self.assertEqual(self.client.get("/students/?debt=1").context["debtors_count"], 1)
        self.assertEqual(self.client.get(f"/groups/{self.group.id}/").context["left_debtors"][0].debt, 300)
        self.assertEqual(self.excel_rows()[0][7:], (0, 300, 300))


class GroupTermTests(BaseCase):
    def edit_group(self, **kwargs):
        data = {"name": "G1", "subject": self.subject.id, "teacher": self.teacher.id, "opened_at": self.prev2, "price": 300, "term_from": "current", **kwargs}
        self.assertEqual(self.client.post(f"/edit-group/{self.group.id}/", data).status_code, 302)
        self.group.refresh_from_db()

    def price(self, month):
        return get_group_price(self.group, month.year, month.month)

    def test_new_price_does_not_touch_past(self):
        GroupTerm.objects.update(start=self.prev)
        self.enroll(self.prev)
        self.edit_group(price=500)
        self.assertEqual([self.price(m) for m in (self.prev2, self.prev, self.this)], [300, 300, 500])
        self.assertEqual([row["debt"] for row in get_student_billing(self.student)], [500, 300])

    def test_price_from_next_month_and_cancelling_it(self):
        self.edit_group(price=500, term_from="next")
        self.assertEqual([self.price(m) for m in (self.this, self.next)], [300, 500])
        self.edit_group(price=400)
        self.assertEqual([self.price(m) for m in (self.this, self.next)], [400, 400])

    def test_payment_limit_uses_price_of_paid_month(self):
        GroupTerm.objects.update(start=self.prev)
        self.enroll(self.prev)
        self.edit_group(price=500)
        data = {"student": self.student.id, "group": self.group.id, "paid_at": self.today, "year": self.prev.year, "month": self.prev.month, "amount": 400}
        self.assertIn("amount", self.client.post("/add-payment/", data).context["form"].errors)
        data.update(year=self.this.year, month=self.this.month)
        self.assertEqual(self.client.post("/add-payment/", data).status_code, 302)


class ExpenseTests(BaseCase):
    def test_add_with_category_and_without_employee(self):
        form = self.client.get("/add-expense/").context["form"]
        self.assertNotIn("user", form.fields)
        self.assertIsNone(form["category"].value())
        self.assertNotIn("salary", dict(form.fields["category"].choices))
        self.assertRedirects(self.client.post("/add-expense/", {"category": "rent", "amount": 500, "paid_at": self.today}), f"/expenses/?year={self.today.year}&month={self.today.month}")
        expense = Expense.objects.get()
        self.assertEqual((expense.category, expense.user), ("rent", None))
        for url in ("/expenses/", f"/expenses/{expense.id}/", f"/delete-expense/{expense.id}/"):
            page = self.client.get(url)
            self.assertContains(page, "Ijara")
            self.assertNotContains(page, "None")

    def test_salary_or_missing_category_is_rejected(self):
        for data in ({"category": "salary", "amount": 500}, {"amount": 500}):
            self.assertIn("category", self.client.post("/add-expense/", data).context["form"].errors)

    def test_filter_by_category(self):
        Expense.objects.create(category="rent", amount=500)
        Expense.objects.create(category="advertising", amount=70)
        self.assertEqual(self.client.get("/expenses/?category=rent").context["total"], 500)
        self.assertEqual(self.client.get("/expenses/?category=xato").context["total"], 570)

    def test_admin_salary_is_shown_and_stays_salary_after_edit(self):
        SalaryRate.objects.create(teacher=self.admin, kind="fixed", value=1000, start=self.this)
        query = f"?year={self.this.year}&month={self.this.month}"
        self.assertContains(self.client.get(f"/salaries/{query}"), "Administrator")
        self.client.post(f"/salaries/{self.admin.id}/pay/{query}", {"amount": 1000, "paid_at": self.today})
        expense = Expense.objects.get()
        self.assertEqual((expense.category, expense.user), ("salary", self.admin))
        self.assertEqual(self.client.get("/expenses/").context["total"], 1000)

        self.client.post(f"/edit-expense/{expense.id}/", {"category": "rent", "amount": 900, "paid_at": self.today})
        expense.refresh_from_db()
        self.assertEqual((expense.category, expense.amount, expense.user), ("salary", 900, self.admin))


class SalaryTests(BaseCase):
    def row(self, month, teacher):
        return next(r for r in get_salary_rows(month.year, str(month.month)) if r["teacher"] == teacher)

    def test_percent_uses_active_payments_and_teacher_of_that_month(self):
        GroupTerm.objects.update(start=self.prev)
        self.group.teacher = self.teacher2
        self.group.save()
        for teacher in (self.teacher, self.teacher2):
            SalaryRate.objects.create(teacher=teacher, kind="percent", value=40, start=self.prev)
        self.pay(self.prev, 200)
        self.pay(self.prev, 100, is_cancelled=True)
        self.pay(self.this, 300)
        self.assertEqual(self.row(self.prev, self.teacher)["salary"], 80)
        self.assertEqual(self.row(self.prev, self.teacher2)["salary"], 0)
        self.assertEqual(self.row(self.this, self.teacher2)["salary"], 120)

    def test_rate_change_and_payment(self):
        query = f"?year={self.this.year}&month={self.this.month}"
        SalaryRate.objects.create(teacher=self.teacher, kind="fixed", value=1000, start=self.prev)
        self.client.post(f"/salaries/{self.teacher.id}/rate/{query}", {"kind": "fixed", "value": 2000, "year": self.this.year, "month": self.this.month})
        self.assertEqual(self.row(self.prev, self.teacher)["salary"], 1000)
        self.assertEqual(self.row(self.this, self.teacher)["salary"], 2000)

        response = self.client.post(f"/salaries/{self.teacher.id}/pay/{query}", {"amount": 1500, "description": "", "paid_at": self.today})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.row(self.this, self.teacher)["rest"], 500)
        self.assertEqual(self.row(self.prev, self.teacher)["paid"], 0)
        self.assertEqual(Expense.objects.get().user, self.teacher)

    def test_back_link_returns_to_same_month(self):
        SalaryRate.objects.create(teacher=self.teacher, kind="fixed", value=1000, start=self.prev)
        query = f"?year={self.prev.year}&month={self.prev.month}"
        for page in ("rate", "pay"):
            url = f"/salaries/{self.teacher.id}/{page}/{query}"
            back = f'href="/salaries/?year={self.prev.year}&amp;month={self.prev.month}"'
            self.assertContains(self.client.get(url), back)
            self.assertContains(self.client.post(url, {}), back)     # forma xato bilan qaytganda ham
        self.assertContains(self.client.get("/add-student/", HTTP_REFERER="http://testserver/students/"), 'href="http://testserver/students/"')

    def test_percent_over_100_rejected(self):
        response = self.client.post(f"/salaries/{self.teacher.id}/rate/", {"kind": "percent", "value": 101, "year": self.this.year, "month": 1})
        self.assertIn("value", response.context["form"].errors)


class ChangeLogTests(BaseCase):
    def test_payment_edit_and_cancel(self):
        self.enroll(self.this)
        payment = self.pay(self.this, 300)
        ChangeLog.objects.all().delete()
        data = {"student": self.student.id, "group": self.group.id, "paid_at": self.today, "year": self.this.year, "month": self.this.month, "amount": 250}
        self.client.post(f"/edit-payment/{payment.id}/", data)
        log = ChangeLog.objects.get()
        self.assertEqual((log.action, log.user_name, log.changes), ("update", "Bir Admin", [{"field": "Summa", "old": "300", "new": "250"}]))
        self.client.post(f"/edit-payment/{payment.id}/", data)
        self.assertEqual(ChangeLog.objects.count(), 1)      # o'zgarish bo'lmasa yozilmaydi
        self.client.post(f"/delete-payment/{payment.id}/")
        self.assertTrue(ChangeLog.objects.filter(action="cancel", object_id=payment.id).exists())

    def test_deleted_expense_is_kept_in_history(self):
        expense = Expense.objects.create(user=self.teacher, amount=700, description="Ijara")
        self.client.post(f"/delete-expense/{expense.id}/")
        log = ChangeLog.objects.get(action="delete")
        self.assertIn({"field": "Summa", "old": "700", "new": ""}, log.changes)

    def test_password_hash_is_never_logged(self):
        self.teacher.set_password("Yangi-parol-77")
        self.teacher.save()
        log = ChangeLog.objects.get(object_id=self.teacher.id, action="update")
        self.assertEqual(log.changes, [{"field": "Parol", "old": "", "new": "almashtirildi"}])

    def test_deleting_student_keeps_payments_and_logs_once(self):
        self.enroll(self.prev)
        payment = self.pay(self.prev, 300)
        ChangeLog.objects.all().delete()
        self.client.post(f"/delete-student/{self.student.id}/")
        self.assertEqual(ChangeLog.objects.get().object_type, "student")
        payment.refresh_from_db()
        self.assertIn("Ali", payment.get_student)


class DashboardTests(BaseCase):
    def test_month_result_counts_cash_of_this_month(self):
        self.enroll(self.prev)
        self.pay(self.prev, 100)        # eski oy uchun, lekin pul bu oy keldi
        self.pay(self.this, 300)
        self.pay(self.this, 50, is_cancelled=True)
        Expense.objects.create(category="rent", amount=450)
        SalaryRate.objects.create(teacher=self.teacher, kind="percent", value=50, start=self.this)
        context = self.client.get("/").context
        self.assertEqual([context[key] for key in ("received_total", "month_expense", "profit", "salary_rest")], [400, 450, -50, 150])
        # Excel hisobotdagi sof foyda ham xuddi shu son bo'lishi kerak
        sheet = load_workbook(BytesIO(self.client.get("/reports/monthly/export/").content))["Umumiy"]
        profit = [row[1] for row in sheet.iter_rows(values_only=True) if str(row[0]).startswith("Sof foyda")]
        self.assertEqual(profit, [-50])
        self.assertEqual(context["expense_categories"], [{"name": "Ijara", "total": 450}])
        self.assertEqual((context["months"][-1]["total"], context["months"][-1]["expense"], context["months"][-1]["profit"]), (400, 450, -50))
        self.assertEqual((context["received_for_month"], context["received_for_other"]), (300, 100))
        # Kartochka havolasi ochadigan to'lovlar ro'yxatining jamisi ham shu son
        dates = f"date_from={context['month_start']}&date_to={context['month_end']}"
        self.assertEqual(self.client.get(f"/payments/?{dates}").context["total"], 400)

    def test_past_month_and_year(self):
        payment = self.pay(self.prev, 700)
        old = timezone.now().replace(year=self.today.year - 1, month=3, day=10)
        Payment.objects.filter(pk=payment.pk).update(paid_at=old.date())
        page = self.client.get(f"/?year={old.year}&month=3")
        self.assertEqual((page.context["received_total"], page.context["profit"], len(page.context["months"])), (700, 700, 12))
        self.assertEqual(page.context["subjects"][0]["total"], 700)
        self.assertIn(old.year, page.context["years"])
        self.assertNotContains(page, "Bugun kelmaganlar")
        self.assertContains(page, "Xarajat kiritilmagan")

    def test_future_or_invalid_month_opens_current(self):
        for query in (f"year={self.next.year}&month={self.next.month}", "year=x&month=99"):
            context = self.client.get(f"/?{query}").context
            self.assertEqual((context["year"], context["month"], context["is_current"]), (self.today.year, self.today.month, True))

    def test_deleted_group_revenue_is_shown_and_empty_subject_hidden(self):
        Subject.objects.create(name="Bo'sh fan")
        self.pay(self.this, 300)
        self.assertEqual([s["name"] for s in self.client.get("/").context["subjects"]], ["Fan"])
        self.group.delete()
        subjects = self.client.get("/").context["subjects"]
        self.assertEqual([(s["name"], s["total"]) for s in subjects], [("O'chirilgan guruhlar", 300)])

    def test_deleted_student_payment_does_not_inflate_percent(self):
        self.enroll(self.this)
        self.pay(self.this, 150)
        Payment.objects.create(group=self.group, _student="O'chirilgan", year=self.this.year, month=str(self.this.month), amount=900)
        context = self.client.get("/").context
        self.assertEqual((context["paid_percent"], context["covered_total"], context["extra_paid"]), (50, 150, 900))

    def test_empty_database(self):
        self.assertEqual(self.client.get("/").status_code, 200)


class PaidAtTests(BaseCase):
    def data(self, **kwargs):
        return {"student": self.student.id, "group": self.group.id, "year": self.prev.year, "month": self.prev.month, "amount": 300, **kwargs}

    def test_late_entry_goes_to_month_when_money_arrived(self):
        self.enroll(self.prev)
        day = self.prev + timedelta(days=4)
        self.assertEqual(self.client.post("/add-payment/", self.data(paid_at=day)).status_code, 302)
        self.assertEqual(self.client.get("/").context["received_total"], 0)
        self.assertEqual(self.client.get(f"/?year={day.year}&month={day.month}").context["received_total"], 300)
        self.assertEqual(self.client.get(f"/payments/?date_from={day}&date_to={day}").context["total"], 300)

    def test_default_is_today_and_future_or_empty_is_rejected(self):
        self.enroll(self.prev)
        self.assertEqual(self.client.get("/add-payment/").context["form"]["paid_at"].value(), self.today)
        for value in (self.today + timedelta(days=1), ""):
            self.assertIn("paid_at", self.client.post("/add-payment/", self.data(paid_at=value)).context["form"].errors)


class ExpenseDateTests(BaseCase):
    def test_forgotten_expense_goes_to_its_own_month(self):
        data = {"category": "rent", "amount": 500, "paid_at": self.prev}
        prev = f"year={self.prev.year}&month={self.prev.month}"
        self.assertRedirects(self.client.post("/add-expense/", data), f"/expenses/?{prev}")
        self.assertEqual(self.client.get("/").context["month_expense"], 0)
        context = self.client.get(f"/?{prev}").context
        self.assertEqual((context["month_expense"], context["profit"]), (500, -500))
        self.assertEqual(self.client.get(f"/expenses/?{prev}").context["total"], 500)

        # sanasi tahrirlansa, xarajat o'sha oyga o'tadi
        self.client.post(f"/edit-expense/{Expense.objects.get().id}/", {**data, "paid_at": self.today})
        self.assertEqual(self.client.get("/").context["month_expense"], 500)

    def test_default_is_today_and_future_or_empty_is_rejected(self):
        self.assertEqual(self.client.get("/add-expense/").context["form"]["paid_at"].value(), self.today)
        for value in (self.today + timedelta(days=1), ""):
            data = {"category": "rent", "amount": 500, "paid_at": value}
            self.assertIn("paid_at", self.client.post("/add-expense/", data).context["form"].errors)

    def test_salary_period_and_date_are_separate(self):
        SalaryRate.objects.create(teacher=self.teacher, kind="fixed", value=1000, start=self.prev2)
        url = f"/salaries/{self.teacher.id}/pay/?year={self.prev2.year}&month={self.prev2.month}"
        self.client.post(url, {"amount": 1000, "paid_at": self.prev})
        row = next(r for r in get_salary_rows(self.prev2.year, str(self.prev2.month)) if r["teacher"] == self.teacher)
        self.assertEqual(row["rest"], 0)
        self.assertEqual(self.client.get(f"/?year={self.prev.year}&month={self.prev.month}").context["month_expense"], 1000)


class GroupOpenedAtTests(BaseCase):
    def test_opened_at_is_editable_and_shown(self):
        form = self.client.get("/add-group/").context["form"]
        self.assertEqual(form["opened_at"].value(), self.today)

        data = {"name": "G2", "subject": self.subject.id, "teacher": self.teacher.id, "price": 300, "opened_at": self.prev}
        self.assertEqual(self.client.post("/add-group/", data).status_code, 302)
        group = Group.objects.get(name="G2")
        self.assertContains(self.client.get(f"/groups/{group.id}/"), f"Ochilgan: {self.prev:%d.%m.%Y}")

        self.client.post(f"/edit-group/{group.id}/", {**data, "opened_at": self.prev2})
        group.refresh_from_db()
        self.assertEqual(group.opened_at, self.prev2)
        self.assertIn("opened_at", self.client.post("/add-group/", {**data, "name": "G3", "opened_at": "0202-01-01"}).context["form"].errors)


class AbsenceContactTests(BaseCase):
    def lesson(self, days_ago, present=False):
        lesson = Lesson.objects.create(group=self.group, date=self.today - timedelta(days=days_ago))
        Attendance.objects.create(lesson=lesson, student=self.student, is_present=present)

    def test_contact_lasts_until_next_absence(self):
        self.enroll(self.prev)
        url = f"/groups/{self.group.id}/absence-contact/{self.student.id}/"
        self.assertRedirects(self.client.get(url), "/")     # hali ro'yxatda emas
        for days in (5, 4, 3):
            self.lesson(days)
        self.assertEqual(self.client.get("/").context["uncontacted_count"], 1)

        self.assertRedirects(self.client.post(url, {"note": "kasal ekan"}), "/")
        response = self.client.get("/")
        self.assertEqual(response.context["uncontacted_count"], 0)
        self.assertContains(response, "kasal ekan")

        self.lesson(2)      # yana kelmadi: qaytadan bog'lanish kerak
        self.assertEqual(self.client.get("/").context["uncontacted_count"], 1)
        self.lesson(1, present=True)
        self.assertEqual(self.client.get("/").context["consecutive_absentees"], [])

    def test_contacted_go_last_and_teacher_has_no_access(self):
        self.enroll(self.prev)
        other = Student.objects.create(first_name="Vali", last_name="Yusupov")
        other.groups.add(self.group)
        for days in (3, 2, 1):
            self.lesson(days)
            Attendance.objects.create(lesson=Lesson.objects.get(date=self.today - timedelta(days=days)), student=other, is_present=False)
        url = f"/groups/{self.group.id}/absence-contact/{self.student.id}/"
        self.client.post(url, {"note": ""})
        self.assertEqual([i["student"] for i in self.client.get("/").context["consecutive_absentees"]], [other, self.student])

        self.client.force_login(self.teacher)
        self.client.post(url, {"note": "x"})
        self.assertEqual(self.student.absence_contacts.count(), 1)


class PageTests(BaseCase):
    def test_subjects_show_group_count(self):
        Group.objects.create(name="G2", subject=self.subject, teacher=self.teacher2)
        Subject.objects.create(name="Bo'sh fan")
        counts = {subject.name: subject.groups_count for subject in self.client.get("/subjects/").context["page_obj"]}
        self.assertEqual(counts, {"Fan": 2, "Bo'sh fan": 0})

    def test_expenses_by_month(self):
        old = Expense.objects.create(user=self.teacher, amount=111)
        Expense.objects.filter(pk=old.pk).update(paid_at=self.prev)
        Expense.objects.create(user=self.teacher, amount=222)
        self.assertEqual(self.client.get("/expenses/").context["total"], 222)
        month = self.prev
        self.assertEqual(self.client.get(f"/expenses/?year={month.year}&month={month.month}").context["total"], 111)
        self.assertEqual(self.client.get("/expenses/?year=99999&month=77").status_code, 200)

    def test_teacher_cannot_open_admin_pages(self):
        enrollment = self.enroll(self.prev)
        self.client.force_login(self.teacher)
        for url in (f"/students/{self.student.id}/", f"/edit-enrollment/{enrollment.id}/", "/salaries/", "/history/",
                    f"/salaries/{self.teacher.id}/rate/", f"/salaries/{self.teacher.id}/pay/"):
            self.assertRedirects(self.client.get(url), "/groups/", fetch_redirect_response=False)

from datetime import date, datetime, timedelta

from django import forms
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Q, Sum
from django.forms import ModelForm
from django.utils import timezone

from app_main.enums import MonthChoices
from app_main.models import AbsenceContact, Enrollment, Group, Payment, Subject, Expense, SalaryRate, Student, User
from app_main.permissions import is_superadmin
from app_main.utils import get_group_price
from app_users.enums import UserRoles


class StyledFormMixin:
    """Barcha maydonlarga umumiy Tailwind ko'rinishini beradi"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for _, field in self.fields.items():
            field.widget.attrs.update({"class": "w-full bg-slate-950 text-white placeholder:text-slate-500 border border-slate-700 rounded-lg py-2.5 px-4 focus:outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 transition"})


class BaseForm(StyledFormMixin, ModelForm):
    pass


class GroupForm(BaseForm):
    term_from = forms.ChoiceField(
        label="Yangi narx/ustoz qaysi oydan",
        choices=[("current", "Joriy oydan"), ("next", "Keyingi oydan")],
        required=False,
        help_text="Faqat narx yoki ustoz o'zgarsa ahamiyatga ega: oldingi oylar qarzi va maoshi eski shartda qoladi",
    )

    class Meta:
        model = Group
        fields = ["name", "subject", "teacher", "price", "opened_at"]
        labels = {"opened_at": "Ochilgan sana"}
        help_texts = {"opened_at": "Guruh o'qishni boshlagan kun. Qarz hisobiga ta'sir qilmaydi"}
        widgets = {"opened_at": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["opened_at"].widget.attrs["class"] += " [color-scheme:dark]"
        if self.instance._state.adding:
            del self.fields["term_from"]

    def clean_price(self):
        price = self.cleaned_data["price"]
        if price < 0:
            raise ValidationError("Narx manfiy bo'lishi mumkin emas")
        return price

    def clean_opened_at(self):
        # Kelajakdagi sana mumkin: guruh oldindan kiritib qo'yilishi mumkin
        opened_at = self.cleaned_data["opened_at"]
        if not 2000 <= opened_at.year <= timezone.localdate().year + 1:
            raise ValidationError("Yil noto'g'ri")
        return opened_at

    def save(self, commit=True):
        # track_group_terms signali shu sanadan boshlab yangi shart yozadi
        start = timezone.localdate().replace(day=1)
        if self.cleaned_data.get("term_from") == "next":
            start = (start + timedelta(days=32)).replace(day=1)
        self.instance._term_start = start
        return super().save(commit)


class AbsenceContactForm(BaseForm):
    class Meta:
        model = AbsenceContact
        fields = ["note"]
        labels = {"note": "Izoh"}
        widgets = {"note": forms.TextInput(attrs={"placeholder": "Masalan: kasal ekan, dushanba keladi"})}


def format_sum(value):
    return f"{int(value):,}".replace(",", " ")


class PaidAtMixin:
    """`paid_at` maydoni: pul kelgan yoki chiqqan kun. Standart — bugun, kelajakdagi sana qabul qilinmaydi"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["paid_at"].widget.attrs["class"] += " [color-scheme:dark]"
        self.fields["paid_at"].widget.attrs["max"] = timezone.localdate().isoformat()

    def clean_paid_at(self):
        paid_at = self.cleaned_data["paid_at"]
        if paid_at > timezone.localdate():
            raise ValidationError("Sana kelajakda bo'lishi mumkin emas")
        if paid_at.year < 2000:
            raise ValidationError("Yil noto'g'ri")
        return paid_at


class PaymentForm(PaidAtMixin, BaseForm):
    # Yil tanlanadigan bo'ldi: dekabrda yanvar uchun oldindan to'lov kelasi yilga yoziladi
    year = forms.TypedChoiceField(label="Yil", coerce=int)

    class Meta:
        model = Payment
        fields = ["student", "group", "year", "month", "amount", "paid_at"]
        labels = {"paid_at": "To'langan sana"}
        help_texts = {"paid_at": "Pul qo'lingizga kelgan kun. Oy tushumi va sof foyda shu sana bo'yicha hisoblanadi"}
        widgets = {"paid_at": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Diqqat: id UUID va default=uuid4 bo'lgani uchun yangi (saqlanmagan) to'lovda ham pk bor,
        # shuning uchun "yangimi?" degan savol _state.adding orqali tekshiriladi
        self.is_new = self.instance._state.adding

        current = datetime.now().year
        years = {current - 1, current, current + 1}
        if not self.is_new and self.instance.year:
            years.add(self.instance.year)   # eski to'lovning yili ro'yxatda bo'lmasa ham tahrirlash mumkin bo'lsin
        self.fields["year"].choices = [(y, y) for y in sorted(years)]
        # Yangi to'lovda standart — joriy yil. (field.initial yetarli emas: ModelForm bo'sh
        # obyektdan year=None ni self.initial ga yozadi va u maydon sozlamasidan ustun turadi)
        if self.is_new and not self.initial.get("year"):
            self.initial["year"] = current

        self.fields["amount"].widget.attrs["min"] = "1"

    def clean(self):
        cleaned = super().clean()
        student = cleaned.get("student")
        group = cleaned.get("group")
        year = cleaned.get("year")
        month = cleaned.get("month")
        amount = cleaned.get("amount")

        if amount is not None and amount <= 0:
            self.add_error("amount", "To'lov summasi 0 dan katta bo'lishi kerak")
            return cleaned

        if not (student and group and year and month and amount):
            return cleaned

        # Yangi to'lovda (yoki talaba/guruh almashtirilganda) talaba shu guruhda o'qiyotgan yoki o'qigan bo'lishi shart
        # (guruhdan chiqqan talaba ham eski qarzini to'lay oladi)
        if (self.is_new or {"student", "group"} & set(self.changed_data)) and not student.enrollments.filter(group=group).exists():
            self.add_error("group", f"{student.full_name.strip()} \"{group.name}\" guruhida o'qimagan")
            return cleaned

        # Oylik jami to'lov guruh narxidan oshmasligi kerak (bo'lib to'lovlar hisobga olinadi,
        # tahrirlanayotgan to'lovning eski summasi hisobga kirmaydi)
        already = (
            Payment.objects.filter(student=student, group=group, year=year, month=month)
            .exclude(pk=self.instance.pk)
            .aggregate(total=Sum("amount"))["total"] or 0
        )
        price = get_group_price(group, year, month)     # to'lov qilinayotgan oydagi narx
        rest = price - already
        if amount > rest:
            month_label = dict(self.fields["month"].choices).get(month, month)
            if rest <= 0:
                message = f"{month_label} {year} uchun to'lov allaqachon to'liq qilingan ({format_sum(already)} so'm)."
            else:
                message = (
                    f"Ortiqcha to'lov: {month_label} {year} uchun allaqachon {format_sum(already)} so'm to'langan, "
                    f"qolgan summa {format_sum(rest)} so'm (guruh narxi {format_sum(price)} so'm)."
                )
            self.add_error("amount", message)

        return cleaned


class SubjectForm(BaseForm):
    class Meta:
        model = Subject
        fields = ["name"]


class ExpenseForm(PaidAtMixin, BaseForm):
    class Meta:
        model = Expense
        fields = ["category", "amount", "paid_at", "description"]
        labels = {"category": "Turi", "amount": "Summa (so'm)", "paid_at": "Xarajat sanasi", "description": "Izoh"}
        help_texts = {"paid_at": "Pul chiqqan kun. Oy xarajati va sof foyda shu sana bo'yicha hisoblanadi"}
        widgets = {
            "paid_at": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "category" not in self.fields:
            return
        if not self.instance._state.adding and self.instance.category == Expense.Categories.SALARY:
            del self.fields["category"]     # maosh boshqa turga aylanmasin: Maoshlar hisobi buziladi
        else:
            self.fields["category"].choices = [c for c in Expense.Categories.choices if c[0] != Expense.Categories.SALARY]
            if self.instance._state.adding:
                self.initial.pop("category", None)
                self.fields["category"].initial = None
                self.fields["category"].choices = [("", "Tanlang"), *self.fields["category"].choices]

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise ValidationError("Chiqim qiymati 0 dan katta bo'lishi kerak")
        return amount


class StudentForm(BaseForm):
    class Meta:
        model = Student
        fields = ["first_name", "last_name", "middle_name", "email", "phone_number", "address", "groups"]


class EmployeeForm(BaseForm):
    """
    Xodim qo'shish va tahrirlash.
    Qo'shishda parol majburiy; tahrirlashda bo'sh qoldirilsa eski parol saqlanadi.
    """

    password1 = forms.CharField(label="Parol", strip=False, required=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="Parolni tasdiqlang", strip=False, required=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    class Meta:
        model = User
        fields = ["first_name", "last_name", "middle_name", "email", "phone_number", "profile_image", "role"]

    def __init__(self, *args, request_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.is_create = self.instance._state.adding

        if self.is_create:
            self.fields["password1"].required = True
            self.fields["password2"].required = True
        else:
            self.fields["password1"].label = "Yangi parol"
            self.fields["password1"].help_text = "O'zgartirmasangiz bo'sh qoldiring"
            self.fields["password2"].label = "Yangi parolni tasdiqlang"

        if request_user is not None:
            # Superadmin rolini faqat superadmin bera oladi
            if not is_superadmin(request_user):
                self.fields["role"].choices = [c for c in self.fields["role"].choices if c[0] != UserRoles.SUPERUSER]
            # O'z rolini o'zgartirib, tasodifan kirish huquqidan mahrum bo'lib qolmaslik uchun
            if not self.is_create and self.instance.pk == request_user.pk:
                self.fields["role"].disabled = True
                self.fields["role"].help_text = "O'z rolingizni o'zgartira olmaysiz"

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")

        if password1 or password2:
            if password1 != password2:
                self.add_error("password2", "Parollar bir-biriga mos emas")
            else:
                try:
                    validate_password(password1, self.instance)
                except ValidationError as error:
                    self.add_error("password1", error)
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)

        password = self.cleaned_data.get("password1")
        if password:
            user.set_password(password)

        # Tizim bayroqlari rol bilan bir xil bo'lsin (rol pasaytirilsa, superadmin huquqi ham olinadi)
        user.is_superuser = user.role == UserRoles.SUPERUSER
        user.is_staff = user.role in (UserRoles.SUPERUSER, UserRoles.ADMIN)

        if commit:
            user.save()
        return user


class EnrollmentForm(BaseForm):
    """Guruhga qo'shilgan/chiqqan sanani tuzatish. Hozir o'qiyotgan talabada chiqqan sana kiritilmaydi."""

    class Meta:
        model = Enrollment
        fields = ["joined_at", "left_at"]
        labels = {"joined_at": "Qo'shilgan sana", "left_at": "Guruhdagi oxirgi kuni"}
        widgets = {
            "joined_at": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "left_at": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] += " [color-scheme:dark]"
        if self.instance.left_at is None:
            del self.fields["left_at"]
        else:
            self.fields["left_at"].required = True
            self.fields["left_at"].help_text = "Shu oy ham to'lov hisobiga kiradi"

    def clean(self):
        cleaned = super().clean()
        joined_at = cleaned.get("joined_at")
        left_at = cleaned.get("left_at")
        today = timezone.localdate()

        if joined_at and joined_at > today:
            self.add_error("joined_at", "Sana kelajakda bo'lishi mumkin emas")
        if joined_at and joined_at.year < 2000:
            self.add_error("joined_at", "Yil noto'g'ri")
        if left_at and left_at > today:
            self.add_error("left_at", "Sana kelajakda bo'lishi mumkin emas")
        if joined_at and left_at and left_at < joined_at:
            self.add_error("left_at", "Chiqqan sana qo'shilgan sanadan oldin bo'lishi mumkin emas")

        if not self.errors:
            overlaps = Enrollment.objects.filter(student=self.instance.student, group=self.instance.group).exclude(pk=self.instance.pk)
            overlaps = overlaps.filter(Q(left_at__isnull=True) | Q(left_at__gte=joined_at))
            if left_at:
                overlaps = overlaps.filter(joined_at__lte=left_at)
            if overlaps.exists():
                self.add_error("joined_at", "Bu davr talabaning shu guruhdagi boshqa davri bilan ustma-ust tushadi")
        return cleaned

    def save(self, commit=True):
        self.instance.is_estimated = False
        return super().save(commit)


class SalaryRateForm(StyledFormMixin, forms.Form):
    kind = forms.ChoiceField(label="Maosh turi", choices=SalaryRate.Kinds.choices)
    value = forms.DecimalField(label="Foiz yoki summa (so'm)", min_value=0, max_digits=12, decimal_places=2)
    month = forms.ChoiceField(label="Qaysi oydan", choices=MonthChoices.choices)
    year = forms.TypedChoiceField(label="Yil", coerce=int)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = timezone.localdate().year
        self.fields["year"].choices = [(y, y) for y in (current - 1, current, current + 1)]

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("kind") == SalaryRate.Kinds.PERCENT and (cleaned.get("value") or 0) > 100:
            self.add_error("value", "Foiz 100 dan oshmasligi kerak")
        return cleaned

    def save(self, teacher):
        data = self.cleaned_data
        rate, _ = SalaryRate.objects.update_or_create(
            teacher=teacher, start=date(data["year"], int(data["month"]), 1),
            defaults={"kind": data["kind"], "value": data["value"]},
        )
        return rate


class SalaryPaymentForm(ExpenseForm):
    class Meta(ExpenseForm.Meta):
        fields = ["amount", "paid_at", "description"]
        labels = {"amount": "Beriladigan summa", "paid_at": "Berilgan sana", "description": "Izoh"}
        help_texts = {"paid_at": "Maosh qo'lga berilgan kun. Pul shu oyning xarajatiga yoziladi"}


class OwnPasswordForm(StyledFormMixin, PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["old_password"].label = "Hozirgi parol"
        self.fields["new_password1"].label = "Yangi parol"
        self.fields["new_password1"].help_text = "Kamida 8 ta belgi, faqat raqamlardan iborat bo'lmasin"
        self.fields["new_password2"].label = "Yangi parolni tasdiqlang"
        self.fields["new_password2"].help_text = ""
        self.error_messages = {
            **self.error_messages,
            "password_incorrect": "Hozirgi parol noto'g'ri",
            "password_mismatch": "Parollar bir-biriga mos emas",
        }

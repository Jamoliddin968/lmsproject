from datetime import datetime

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.forms import ModelForm

from app_main.models import Group, Payment, Subject, Expense, Student, User
from app_main.permissions import is_superadmin
from app_users.enums import UserRoles


class BaseForm(ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for _, field in self.fields.items():
            field.widget.attrs.update({"class": "w-full bg-slate-950 text-white placeholder:text-slate-500 border border-slate-700 rounded-lg py-2.5 px-4 focus:outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 transition"})


class GroupForm(BaseForm):
    class Meta:
        model = Group
        fields = ["name", "subject", "teacher", "price"]


def format_sum(value):
    return f"{int(value):,}".replace(",", " ")


class PaymentForm(BaseForm):
    # Yil tanlanadigan bo'ldi: dekabrda yanvar uchun oldindan to'lov kelasi yilga yoziladi
    year = forms.TypedChoiceField(label="Yil", coerce=int)

    class Meta:
        model = Payment
        fields = ["student", "group", "year", "month", "amount"]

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

        # Yangi to'lovda (yoki talaba/guruh almashtirilganda) talaba shu guruhda o'qishi shart
        if (self.is_new or {"student", "group"} & set(self.changed_data)) and not student.groups.filter(id=group.id).exists():
            self.add_error("group", f"{student.full_name.strip()} \"{group.name}\" guruhida o'qimaydi")
            return cleaned

        # Oylik jami to'lov guruh narxidan oshmasligi kerak (bo'lib to'lovlar hisobga olinadi,
        # tahrirlanayotgan to'lovning eski summasi hisobga kirmaydi)
        already = (
            Payment.objects.filter(student=student, group=group, year=year, month=month)
            .exclude(pk=self.instance.pk)
            .aggregate(total=Sum("amount"))["total"] or 0
        )
        rest = group.price - already
        if amount > rest:
            month_label = dict(self.fields["month"].choices).get(month, month)
            if rest <= 0:
                message = f"{month_label} {year} uchun to'lov allaqachon to'liq qilingan ({format_sum(already)} so'm)."
            else:
                message = (
                    f"Ortiqcha to'lov: {month_label} {year} uchun allaqachon {format_sum(already)} so'm to'langan, "
                    f"qolgan summa {format_sum(rest)} so'm (guruh narxi {format_sum(group.price)} so'm)."
                )
            self.add_error("amount", message)

        return cleaned


class SubjectForm(BaseForm):
    class Meta:
        model = Subject
        fields = ["name"]


class ExpenseForm(BaseForm):
    class Meta:
        model = Expense
        fields = ["user", "amount", "description"]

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

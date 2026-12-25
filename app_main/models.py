from uuid import uuid4
from datetime import datetime

from django.db import models
from django.utils import timezone
from django.core.validators import MinValueValidator

from app_users.models import User
from app_main.enums import MonthChoices


class Subject(models.Model):
    id = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    name = models.CharField(max_length=50, unique=True)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["name"]
        verbose_name = "Fan"
        verbose_name_plural = "Fanlar"


class Student(models.Model):
    id              = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created         = models.DateTimeField(auto_now_add=True)
    updated         = models.DateTimeField(auto_now=True)

    first_name      = models.CharField(max_length=50)
    last_name       = models.CharField(max_length=50)
    middle_name     = models.CharField(max_length=50, null=True, blank=True)
    email           = models.EmailField(null=True, blank=True, unique=True)
    # Bo'sh telefon NULL sifatida saqlanadi: bir nechta NULL unikallikka zid emas,
    # bir nechta "" esa zid edi (telefonsiz ikkinchi talabani qo'shib bo'lmasdi)
    phone_number    = models.CharField(max_length=13, null=True, blank=True, unique=True)
    address         = models.CharField(max_length=100, null=True, blank=True)
    profile_image   = models.ImageField(upload_to="students/", blank=True, default="students/user-default.png")
    groups          = models.ManyToManyField(to="Group")

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name} {self.middle_name or ''}"

    def __str__(self):
        return f"{self.first_name} {self.last_name} {self.middle_name or ''}"

    class Meta:
        ordering = ["-created"]
        verbose_name = "Talaba"
        verbose_name_plural = "Talabalar"


class Group(models.Model):
    id      = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    name    = models.CharField(max_length=50, unique=True)
    subject = models.ForeignKey(to=Subject, on_delete=models.PROTECT)
    teacher = models.ForeignKey(to=User, on_delete=models.PROTECT, null=True)
    price   = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # Guruh haqiqatan ochilgan kun, faqat ma'lumot uchun: qarz hisobi Enrollment.joined_at bo'yicha
    opened_at = models.DateField(default=timezone.localdate)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["name"]
        verbose_name = "Guruh"
        verbose_name_plural = "Guruhlar"


class ActivePaymentManager(models.Manager):
    """Faqat bekor qilinmagan to'lovlar: tushum, qarzdorlik va ro'yxatlar shu orqali hisoblanadi"""

    def get_queryset(self):
        return super().get_queryset().filter(is_cancelled=False)


class Payment(models.Model):
    id          = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created     = models.DateTimeField(auto_now_add=True)
    updated     = models.DateTimeField(auto_now=True)

    student     = models.ForeignKey(to=Student, on_delete=models.SET_NULL, null=True)
    _student    = models.CharField(max_length=100, null=True, blank=True)

    group       = models.ForeignKey(to=Group, on_delete=models.SET_NULL, null=True)
    _group      = models.CharField(max_length=100, null=True, blank=True)

    year        = models.IntegerField()
    month       = models.CharField(max_length=2, choices=MonthChoices.choices)
    amount      = models.DecimalField(max_digits=12, decimal_places=2)
    # Pul kelgan kun: oy tushumi va sof foyda shu bo'yicha hisoblanadi (created — tizimga kiritilgan vaqt)
    paid_at     = models.DateField(default=timezone.localdate, db_index=True)
    created_by  = models.CharField(max_length=100, null=True, blank=True)

    # Moliyaviy yozuv o'chirilmaydi, faqat bekor qilingan deb belgilanadi (tarix saqlanadi)
    is_cancelled = models.BooleanField(default=False)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.CharField(max_length=100, null=True, blank=True)

    objects     = ActivePaymentManager()    # standart: faqat faol to'lovlar
    all_objects = models.Manager()          # bekor qilinganlar bilan birga

    @property
    def get_student(self):
        # Talaba o'chirilgan bo'lsa, signal orqali saqlab qolingan F.I.Sh qaytariladi
        if self.student:
            return self.student.full_name
        return self._student

    @property
    def get_group(self):
        # Guruh o'chirilgan bo'lsa, signal orqali saqlab qolingan guruh nomi qaytariladi
        if self.group:
            return self.group.name
        return self._group

    def __str__(self):
        return f"{self.get_student} - {self.month}.{self.year} - {self.amount}"

    class Meta:
        ordering = ["-created"]
        verbose_name = "To'lov"
        verbose_name_plural = "To'lovlar"


class Lesson(models.Model):
    """Guruhning bitta darsi (yo'qlama qilingan kun). Bir guruhda bir kunga bitta dars."""

    id          = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created     = models.DateTimeField(auto_now_add=True)
    updated     = models.DateTimeField(auto_now=True)

    group       = models.ForeignKey(to=Group, on_delete=models.CASCADE, related_name="lessons")
    date        = models.DateField()
    teacher     = models.ForeignKey(to=User, on_delete=models.SET_NULL, null=True, blank=True)   # yo'qlamani kim qilgani

    def __str__(self):
        return f"{self.group.name} — {self.date:%d.%m.%Y}"

    class Meta:
        ordering = ["-date"]
        verbose_name = "Dars"
        verbose_name_plural = "Darslar"
        constraints = [
            models.UniqueConstraint(fields=["group", "date"], name="unique_lesson_per_group_per_day"),
        ]


class Attendance(models.Model):
    """Talabaning darsdagi davomati: keldi yoki kelmadi"""

    id          = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created     = models.DateTimeField(auto_now_add=True)
    updated     = models.DateTimeField(auto_now=True)

    lesson      = models.ForeignKey(to=Lesson, on_delete=models.CASCADE, related_name="attendances")
    student     = models.ForeignKey(to=Student, on_delete=models.CASCADE, related_name="attendances")
    is_present  = models.BooleanField(default=True)     # True — keldi, False — kelmadi

    def __str__(self):
        return f"{self.student} — {self.lesson.date:%d.%m.%Y} — {'keldi' if self.is_present else 'kelmadi'}"

    class Meta:
        verbose_name = "Davomat"
        verbose_name_plural = "Davomat"
        constraints = [
            models.UniqueConstraint(fields=["lesson", "student"], name="unique_attendance_per_lesson_student"),
        ]


class AbsenceContact(models.Model):
    """Ketma-ket kelmagan talaba bilan bog'lanilgani. Talaba yana dars qoldirsa, yozuv eskiradi (last_absence bo'yicha)."""

    id           = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created      = models.DateTimeField(auto_now_add=True)

    student      = models.ForeignKey(to=Student, on_delete=models.CASCADE, related_name="absence_contacts")
    group        = models.ForeignKey(to=Group, on_delete=models.CASCADE, related_name="absence_contacts")
    last_absence = models.DateField()       # bog'lanilgan paytdagi oxirgi qoldirilgan dars
    note         = models.CharField(max_length=200, blank=True)
    created_by   = models.CharField(max_length=100, null=True, blank=True)

    def __str__(self):
        return f"{self.student} — {self.group.name}"

    class Meta:
        ordering = ["-created"]
        verbose_name = "Kelmagan talaba bilan aloqa"
        verbose_name_plural = "Kelmagan talabalar bilan aloqa"


class Expense(models.Model):
    class Categories(models.TextChoices):
        RENT = "rent", "Ijara"
        UTILITIES = "utilities", "Kommunal va internet"
        ADVERTISING = "advertising", "Reklama"
        EQUIPMENT = "equipment", "Jihoz va o'quv qurollari"
        OTHER = "other", "Boshqa"
        SALARY = "salary", "Maosh"      # faqat Maoshlar sahifasidan yoziladi, formada tanlanmaydi

    id          = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created     = models.DateTimeField(auto_now_add=True)
    updated     = models.DateTimeField(auto_now=True)

    category    = models.CharField(max_length=20, choices=Categories.choices, default=Categories.OTHER)
    # Kimga berilgani: maoshda to'ldiriladi (eski chiqimlarda ham bo'lishi mumkin)
    user        = models.ForeignKey(to=User, on_delete=models.SET_NULL, null=True, blank=True)
    _user       = models.CharField(max_length=100, null=True, blank=True)
    amount      = models.DecimalField(max_digits=12, decimal_places=2)
    description = models.TextField(null=True, blank=True)
    # Pul chiqqan kun: oy xarajati va sof foyda shu bo'yicha hisoblanadi (created — tizimga kiritilgan vaqt)
    paid_at     = models.DateField(default=timezone.localdate, db_index=True)
    created_by  = models.CharField(max_length=100, null=True, blank=True)

    # Faqat maosh uchun: maosh qaysi oy uchun berilgani (paid_at — qachon berilgani)
    salary_year  = models.IntegerField(null=True, blank=True)
    salary_month = models.CharField(max_length=2, choices=MonthChoices.choices, null=True, blank=True)

    @property
    def get_user(self):
        if self.user:
            return self.user.full_name
        else:
            return self._user

    def __str__(self):
        name = f"{self.get_category_display()} — {self.amount}"
        return f"{name} — {self.get_user.strip()}" if self.get_user else name

    class Meta:
        ordering = ["-paid_at", "-created"]
        verbose_name = "Chiqim"
        verbose_name_plural = "Chiqimlar"


class Enrollment(models.Model):
    """
    Talabaning guruhda o'qigan davri. Student.groups faqat hozirgi tarkibni bildiradi,
    bu jadval esa tarixni: signallar (signals.py) guruh tarkibi o'zgarganda uni o'zi yangilaydi.
    """

    id           = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created      = models.DateTimeField(auto_now_add=True)
    updated      = models.DateTimeField(auto_now=True)

    student      = models.ForeignKey(to=Student, on_delete=models.CASCADE, related_name="enrollments")
    group        = models.ForeignKey(to=Group, on_delete=models.CASCADE, related_name="enrollments")
    joined_at    = models.DateField()
    left_at      = models.DateField(null=True, blank=True)     # guruhdagi oxirgi kuni; NULL — hozir ham o'qiydi
    is_estimated = models.BooleanField(default=False)           # tarix yuritilmagan davrdan: sana taxminiy

    def __str__(self):
        return f"{self.student.full_name.strip()} — {self.group.name}"

    class Meta:
        ordering = ["-joined_at"]
        verbose_name = "Guruhdagi davr"
        verbose_name_plural = "Guruhdagi davrlar"


class GroupTerm(models.Model):
    """
    Guruhning oylik narxi va ustozi qaysi oydan amal qilishi. O'tgan oylar qarzi va maoshi shu bo'yicha hisoblanadi.
    Group saqlanganda signal orqali o'zi yoziladi.
    """

    id      = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    group   = models.ForeignKey(to=Group, on_delete=models.CASCADE, related_name="terms")
    start   = models.DateField()    # oyning birinchi kuni
    price   = models.DecimalField(max_digits=12, decimal_places=2)
    teacher = models.ForeignKey(to=User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    def __str__(self):
        return f"{self.group.name} — {self.start:%m.%Y} — {self.price}"

    class Meta:
        ordering = ["start"]
        verbose_name = "Guruh sharti"
        verbose_name_plural = "Guruh shartlari"
        constraints = [
            models.UniqueConstraint(fields=["group", "start"], name="unique_group_term_per_month"),
        ]


class SalaryRate(models.Model):
    """Xodim maoshining turi va miqdori, qaysi oydan amal qilishi bilan"""

    class Kinds(models.TextChoices):
        PERCENT = "percent", "Guruh tushumidan foiz"
        FIXED = "fixed", "Belgilangan oylik summa"

    id      = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    teacher = models.ForeignKey(to=User, on_delete=models.CASCADE, related_name="salary_rates")
    kind    = models.CharField(max_length=10, choices=Kinds.choices)
    value   = models.DecimalField(max_digits=12, decimal_places=2)
    start   = models.DateField()    # oyning birinchi kuni

    def __str__(self):
        return f"{self.teacher.full_name.strip()} — {self.start:%m.%Y}"

    class Meta:
        ordering = ["start"]
        verbose_name = "Maosh sharti"
        verbose_name_plural = "Maosh shartlari"
        constraints = [
            models.UniqueConstraint(fields=["teacher", "start"], name="unique_salary_rate_per_month"),
        ]


class ChangeLog(models.Model):
    """O'zgarishlar tarixi. Obyekt yoki xodim o'chirilsa ham saqlanib qolishi uchun ForeignKey ishlatilmaydi."""

    class Actions(models.TextChoices):
        CREATE = "create", "Yaratildi"
        UPDATE = "update", "Tahrirlandi"
        CANCEL = "cancel", "Bekor qilindi"
        DELETE = "delete", "O'chirildi"

    class Types(models.TextChoices):
        PAYMENT = "payment", "To'lov"
        EXPENSE = "expense", "Chiqim"
        GROUP = "group", "Guruh"
        STUDENT = "student", "Talaba"
        SUBJECT = "subject", "Fan"
        USER = "user", "Xodim"
        ENROLLMENT = "enrollment", "Guruh a'zoligi"
        SALARYRATE = "salaryrate", "Maosh sharti"

    id          = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created     = models.DateTimeField(auto_now_add=True, db_index=True)

    user_id     = models.UUIDField(null=True, blank=True)
    user_name   = models.CharField(max_length=160)
    action      = models.CharField(max_length=10, choices=Actions.choices)
    object_type = models.CharField(max_length=20, choices=Types.choices)
    object_id   = models.UUIDField(db_index=True)
    object_name = models.CharField(max_length=255)
    changes     = models.JSONField(default=list)    # [{"field", "old", "new"}]

    def __str__(self):
        return f"{self.get_object_type_display()} — {self.object_name} — {self.get_action_display()}"

    class Meta:
        ordering = ["-created"]
        verbose_name = "O'zgarish"
        verbose_name_plural = "O'zgarishlar tarixi"

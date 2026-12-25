from uuid import uuid4
from datetime import datetime

from django.db import models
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


class Expense(models.Model):
    id          = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created     = models.DateTimeField(auto_now_add=True)
    updated     = models.DateTimeField(auto_now=True)

    user        = models.ForeignKey(to=User, on_delete=models.SET_NULL, null=True)
    _user       = models.CharField(max_length=100, null=True, blank=True)
    amount      = models.DecimalField(max_digits=12, decimal_places=2)
    description = models.TextField(null=True, blank=True)
    created_by  = models.CharField(max_length=100, null=True, blank=True)

    @property
    def get_user(self):
        if self.user:
            return self.user.full_name
        else:
            return self._user

    def __str__(self):
        return f"{self.amount} - {self.user.full_name if self.user else self._user}"

    class Meta:
        ordering = ["-created"]
        verbose_name = "Chiqim"
        verbose_name_plural = "Chiqimlar"

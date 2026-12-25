"""
O'zgarishlar tarixi: muhim obyektlar yaratilganda, tahrirlanganda va o'chirilganda ChangeLog yozuvi qoldiriladi.

Kuzatuv signallar orqali ishlaydi, shuning uchun sahifalar ham, Django admin ham qamrab olinadi.
Diqqat: queryset.update() va bulk_create() signal chaqirmaydi, demak tarixga ham tushmaydi.
"""

from contextvars import ContextVar
from decimal import Decimal

from django.db.models import Model
from django.db.models.signals import post_delete, post_save, pre_save

from app_main.models import ChangeLog, Enrollment, Expense, Group, Payment, SalaryRate, Student, Subject
from app_users.models import User

AUDITED_MODELS = (Payment, Expense, Group, Student, Subject, User, Enrollment, SalaryRate)
IGNORED_FIELDS = {"id", "created", "updated", "last_login", "_student", "_group", "_user", "cancelled_at", "cancelled_by", "created_by"}
FIELD_LABELS = {
    "student": "Talaba", "group": "Guruh", "year": "Yil", "month": "Oy", "amount": "Summa", "paid_at": "Pul sanasi", "is_cancelled": "Bekor qilingan",
    "user": "Xodim", "category": "Turi", "description": "Ta'rif", "salary_year": "Maosh yili", "salary_month": "Maosh oyi",
    "name": "Nomi", "subject": "Fan", "teacher": "Ustoz", "price": "Narx", "opened_at": "Ochilgan sana",
    "first_name": "Ism", "last_name": "Familiya", "middle_name": "Otasining ismi", "email": "Email", "phone_number": "Telefon",
    "address": "Manzil", "profile_image": "Rasm", "role": "Rol", "is_active": "Faol", "is_staff": "Admin panelga kirish",
    "is_superuser": "Superadmin huquqi", "password": "Parol", "joined_at": "Qo'shilgan sana", "left_at": "Chiqqan sana",
    "is_estimated": "Taxminiy sana", "kind": "Maosh turi", "value": "Maosh qiymati", "start": "Amal qilish oyi",
}

_current_request = ContextVar("audit_request", default=None)


class AuditMiddleware:
    """Signallar o'zgarishni kim qilganini bilishi uchun joriy so'rovni eslab turadi"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _current_request.set(request)
        try:
            return self.get_response(request)
        finally:
            _current_request.reset(token)


def current_user():
    request = _current_request.get()
    user = getattr(request, "user", None)
    return user if user is not None and user.is_authenticated else None


def display(instance, field):
    value = getattr(instance, field.name)
    if value is None or value == "":
        return ""
    if field.choices:
        return str(getattr(instance, f"get_{field.name}_display")())
    if isinstance(value, bool):
        return "ha" if value else "yo'q"
    if field.get_internal_type() == "DecimalField":
        text = f"{Decimal(str(value)):,.2f}".replace(",", " ")
        return text.removesuffix(".00")
    if hasattr(value, "strftime"):
        return value.strftime("%d.%m.%Y")
    return " ".join(str(value).split())


def audited_fields(model):
    return [field for field in model._meta.concrete_fields if field.name not in IGNORED_FIELDS]


def write_log(instance, action, changes):
    user = current_user()
    ChangeLog.objects.create(
        user_id=user.pk if user else None,
        user_name=user.full_name.strip() if user else "Tizim",
        action=action,
        object_type=instance._meta.model_name,
        object_id=instance.pk,
        object_name=" ".join(str(instance).split())[:255],
        changes=changes,
    )


def remember_old(sender, instance, raw=False, **kwargs):
    instance._audit_old = None if raw or instance._state.adding else sender._base_manager.filter(pk=instance.pk).first()


def log_save(sender, instance, created, raw=False, update_fields=None, **kwargs):
    if raw:
        return
    old = None if created else getattr(instance, "_audit_old", None)
    if not created and old is None:
        return

    changes = []
    for field in audited_fields(sender):
        if update_fields is not None and field.name not in update_fields and field.attname not in update_fields:
            continue
        if field.name == "password":
            # Parolning o'zi (xeshi ham) tarixga yozilmaydi
            if old and old.password != instance.password:
                changes.append({"field": FIELD_LABELS["password"], "old": "", "new": "almashtirildi"})
            continue
        new_value = display(instance, field)
        old_value = display(old, field) if old else ""
        if new_value != old_value:
            changes.append({"field": FIELD_LABELS.get(field.name, field.name), "old": old_value, "new": new_value})

    if not changes:
        return
    action = ChangeLog.Actions.CREATE if created else ChangeLog.Actions.UPDATE
    if old and sender is Payment and instance.is_cancelled and not old.is_cancelled:
        action = ChangeLog.Actions.CANCEL
    write_log(instance, action, changes)


def log_delete(sender, instance, origin=None, **kwargs):
    # Boshqa obyekt bilan birga (kaskad) o'chgan yozuvlar alohida yozilmaydi
    if isinstance(origin, Model) and origin is not instance:
        return
    changes = [
        {"field": FIELD_LABELS.get(field.name, field.name), "old": value, "new": ""}
        for field in audited_fields(sender)
        if field.name != "password" and (value := display(instance, field))
    ]
    write_log(instance, ChangeLog.Actions.DELETE, changes)


def connect():
    for model in AUDITED_MODELS:
        uid = f"audit_{model._meta.label_lower}"
        pre_save.connect(remember_old, sender=model, dispatch_uid=uid)
        post_save.connect(log_save, sender=model, dispatch_uid=uid)
        post_delete.connect(log_delete, sender=model, dispatch_uid=uid)

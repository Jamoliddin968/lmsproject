"""
Rollar bo'yicha ruxsatlar.

- Superadmin (role=superuser yoki is_superuser) — hamma narsa, boshqa superadminlarni boshqarish ham.
- Administrator (role=admin)                     — hamma bo'limlar (superadminlarni tahrirlash/o'chirishdan tashqari).
- Ustoz (role=teacher)                            — faqat o'z guruhlarini ko'radi, hech narsani o'zgartira olmaydi.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect

from app_users.enums import UserRoles

LOGIN_URL = "/users/login/"
TEACHER_HOME = "/groups/"


def is_superadmin(user):
    return user.is_authenticated and (user.is_superuser or user.role == UserRoles.SUPERUSER)


def is_admin(user):
    return user.is_authenticated and (is_superadmin(user) or user.role == UserRoles.ADMIN)


def admin_required(view_func):
    """Faqat administrator va superadmin uchun. Ustoz o'z guruhlari sahifasiga qaytariladi."""

    @wraps(view_func)
    @login_required(login_url=LOGIN_URL)
    def wrapper(request, *args, **kwargs):
        if not is_admin(request.user):
            messages.error(request, "Bu amal faqat administratorlar uchun")
            return redirect(TEACHER_HOME)
        return view_func(request, *args, **kwargs)

    return wrapper


def visible_groups(user):
    """Foydalanuvchi ko'ra oladigan guruhlar: admin — hammasi, ustoz — faqat o'zi dars beradiganlari"""
    from app_main.models import Group

    groups = Group.objects.select_related("subject", "teacher")
    return groups if is_admin(user) else groups.filter(teacher=user)

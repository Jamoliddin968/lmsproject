"""
Parolni ko'p marta noto'g'ri kiritganni vaqtincha bloklash.

Tekshiruv autentifikatsiya backendida turadi, shuning uchun /users/login/ ham, /admin/login/ ham himoyalangan.
"""

import re
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.core.exceptions import PermissionDenied
from django.dispatch import receiver
from django.utils import timezone

from app_users.models import LoginAttempt

MAX_FAILURES = 5            # bitta telefon raqam uchun (bitta IP dan)
MAX_FAILURES_PER_IP = 20    # bitta IP dan turli raqamlar bilan
PERIOD = timedelta(minutes=15)


def normalize(phone_number):
    return re.sub(r"\D", "", str(phone_number or ""))[:32]


def client_ip(request):
    if settings.BEHIND_PROXY:
        # Oxirgi manzilni o'zimizning proksi qo'shadi, oldingilarini mijoz soxtalashtirishi mumkin
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1].strip()
        if forwarded:
            return forwarded[:45]
    return request.META.get("REMOTE_ADDR", "")[:45]


def _locked_until(attempts, limit):
    times = list(attempts.order_by("-created").values_list("created", flat=True)[:limit])
    if len(times) < limit or times[0] - times[-1] > PERIOD:
        return None
    until = times[0] + PERIOD
    return until if until > timezone.now() else None


def locked_minutes(request, phone_number):
    """Necha daqiqadan keyin urinish mumkin; bloklanmagan bo'lsa 0"""
    ip = client_ip(request)
    attempts = LoginAttempt.objects.filter(ip=ip)
    locks = [
        _locked_until(attempts.filter(phone_number=normalize(phone_number)), MAX_FAILURES),
        _locked_until(attempts, MAX_FAILURES_PER_IP),
    ]
    locks = [until for until in locks if until]
    if not locks:
        return 0
    return int((max(locks) - timezone.now()).total_seconds() // 60) + 1


class LockoutBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        phone_number = username if username is not None else kwargs.get("phone_number")
        if request is not None and locked_minutes(request, phone_number):
            raise PermissionDenied
        return super().authenticate(request, username=username, password=password, **kwargs)


@receiver(user_login_failed)
def remember_failure(sender, credentials, request=None, **kwargs):
    if request is None:
        return
    phone_number = credentials.get("username") or credentials.get("phone_number")
    if locked_minutes(request, phone_number):
        return      # blok vaqtidagi urinishlar blokni uzaytirmaydi
    LoginAttempt.objects.filter(created__lt=timezone.now() - timedelta(days=1)).delete()
    LoginAttempt.objects.create(phone_number=normalize(phone_number), ip=client_ip(request))


@receiver(user_logged_in)
def forget_failures(sender, request, user, **kwargs):
    if request is not None:
        LoginAttempt.objects.filter(phone_number=normalize(user.phone_number), ip=client_ip(request)).delete()

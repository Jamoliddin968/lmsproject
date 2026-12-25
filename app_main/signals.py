from django.dispatch import receiver
from django.db.models.signals import m2m_changed, post_save, pre_delete
from django.utils import timezone

from app_users.models import User
from app_main.models import Enrollment, Expense, Group, GroupTerm, Payment, Student



@receiver(signal=pre_delete, sender=User)
def set_user_details_to_user_expenses_on_user_delete(sender, instance, **kwargs):
    """
    Xodim o'chganida unga bog'liq barcha chiqimlarda xodimni ma'lumotlarini saqlab qolish
    """

    Expense.objects.filter(user=instance).update(_user=instance.full_name)


@receiver(signal=pre_delete, sender=Student)
def set_student_details_to_student_payments_on_student_delete(sender, instance, **kwargs):
    """
    O'quvchi o'chganida unga bog'liq barcha to'lovlarda o'quvchini ma'lumotlarini saqlab qolish
    """

    Payment.all_objects.filter(student=instance).update(_student=instance.full_name)


@receiver(signal=pre_delete, sender=Group)
def set_group_details_to_group_payments_on_group_delete(sender, instance, **kwargs):
    """
    Guruh o'chganida unga bog'liq barcha to'lovlarda guruh ma'lumotlarini saqlab qolish
    """

    Payment.all_objects.filter(group=instance).update(_group=instance.name)


# ---------------------------------------------------------------------------
# Guruhdagi davrlar (Enrollment) va guruh shartlari (GroupTerm)
# ---------------------------------------------------------------------------

def open_enrollments(pairs):
    """Talabalar guruhga qo'shildi. Shu kuni chiqarilgan bo'lsa (xato bosilgan), eski davr davom ettiriladi."""
    today = timezone.localdate()
    for student_id, group_id in pairs:
        periods = Enrollment.objects.filter(student_id=student_id, group_id=group_id)
        if periods.filter(left_at__isnull=True).exists():
            continue
        closed_today = periods.filter(left_at=today).first()
        if closed_today:
            closed_today.left_at = None
            closed_today.save()
        else:
            Enrollment.objects.create(student_id=student_id, group_id=group_id, joined_at=today)


def close_enrollments(enrollments):
    """Talabalar guruhdan chiqdi. Bugun qo'shilib, to'lovsiz bugun chiqarilgani xato deb olinadi va izsiz o'chadi."""
    today = timezone.localdate()
    for enrollment in enrollments.filter(left_at__isnull=True).select_related("student", "group"):
        has_payments = Payment.objects.filter(student=enrollment.student, group=enrollment.group).exists()
        if enrollment.joined_at >= today and not has_payments:
            enrollment.delete()
        else:
            enrollment.left_at = today
            enrollment.save()


@receiver(signal=m2m_changed, sender=Student.groups.through)
def track_membership(sender, instance, action, reverse, pk_set, **kwargs):
    """student.groups va group.student_set orqali qilingan har qanday o'zgarish"""
    if action == "post_add":
        open_enrollments([(pk, instance.pk) if reverse else (instance.pk, pk) for pk in pk_set])
    elif action == "post_remove":
        if reverse:
            close_enrollments(Enrollment.objects.filter(group=instance, student__in=pk_set))
        else:
            close_enrollments(Enrollment.objects.filter(student=instance, group__in=pk_set))
    elif action == "pre_clear":
        close_enrollments(Enrollment.objects.filter(group=instance) if reverse else Enrollment.objects.filter(student=instance))


@receiver(signal=post_save, sender=Group)
def track_group_terms(sender, instance, raw=False, **kwargs):
    """
    Narx yoki ustoz o'zgarsa, yangi shart joriy oydan (yoki GroupForm tanlagan oydan) boshlab yoziladi.
    """
    if raw:
        return
    latest = instance.terms.order_by("-start").first()
    if latest and latest.price == instance.price and latest.teacher_id == instance.teacher_id:
        return
    start = getattr(instance, "_term_start", None) or timezone.localdate().replace(day=1)
    instance.terms.filter(start__gt=start).delete()     # rejalashtirilgan eski o'zgarish bekor bo'ladi
    GroupTerm.objects.update_or_create(group=instance, start=start, defaults={"price": instance.price, "teacher_id": instance.teacher_id})

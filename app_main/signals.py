from django.dispatch import receiver
from django.db.models.signals import pre_delete

from app_users.models import User
from app_main.models import Expense, Student, Payment, Group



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
    

from datetime import date

from django.db import migrations
from django.utils import timezone


def fill(apps, schema_editor):
    """
    Tarix yuritilmagan davr uchun boshlang'ich yozuvlar.

    Hozirgi a'zoliklar: qo'shilgan sana taxminiy — tizimga kiritilgan kun (talaba yoki guruh, qaysi biri keyin bo'lsa),
    undan oldingi oy uchun to'lov yoki davomat bo'lsa, o'sha sana. Guruhlar: hozirgi narx va ustoz.
    """
    Student = apps.get_model("app_main", "Student")
    Group = apps.get_model("app_main", "Group")
    Payment = apps.get_model("app_main", "Payment")
    Attendance = apps.get_model("app_main", "Attendance")
    Enrollment = apps.get_model("app_main", "Enrollment")
    GroupTerm = apps.get_model("app_main", "GroupTerm")

    for group in Group.objects.all():
        GroupTerm.objects.get_or_create(
            group=group,
            start=timezone.localtime(group.created).date().replace(day=1),
            defaults={"price": group.price, "teacher_id": group.teacher_id},
        )

    first_dates = {}
    payments = Payment.objects.filter(is_cancelled=False, student__isnull=False, group__isnull=False)
    for student_id, group_id, year, month in payments.values_list("student_id", "group_id", "year", "month"):
        first_dates.setdefault((student_id, group_id), []).append(date(year, int(month), 1))
    for student_id, group_id, day in Attendance.objects.values_list("student_id", "lesson__group_id", "lesson__date"):
        first_dates.setdefault((student_id, group_id), []).append(day)

    created = {}
    for model in (Student, Group):
        for pk, moment in model.objects.values_list("id", "created"):
            created[pk] = timezone.localtime(moment).date()

    for student_id, group_id in Student.groups.through.objects.values_list("student_id", "group_id"):
        entered = max(created[student_id], created[group_id])
        Enrollment.objects.get_or_create(
            student_id=student_id, group_id=group_id, left_at=None,
            defaults={"joined_at": min([entered, *first_dates.get((student_id, group_id), [])]), "is_estimated": True},
        )


class Migration(migrations.Migration):

    dependencies = [
        ("app_main", "0011_history_salary_changelog"),
    ]

    operations = [
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]

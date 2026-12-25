from django.db import models 


class UserRoles(models.TextChoices):
    SUPERUSER = "superuser", "Superadmin"
    ADMIN = "admin", "Administrator"
    TEACHER = "teacher", "Ustoz"

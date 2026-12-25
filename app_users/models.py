from uuid import uuid4

from django.db import models
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin

from phonenumber_field.modelfields import PhoneNumberField

from app_users.managers import UserManager
from app_users.enums import UserRoles


class User(AbstractBaseUser, PermissionsMixin):
    id              = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created         = models.DateTimeField(auto_now_add=True)
    updated         = models.DateTimeField(auto_now=True)

    first_name      = models.CharField(max_length=50)
    last_name       = models.CharField(max_length=50)
    middle_name     = models.CharField(max_length=50, null=True, blank=True)
    phone_number    = PhoneNumberField(unique=True)
    email           = models.EmailField(null=True, blank=True)
    profile_image   = models.ImageField(upload_to="staffs/", null=True, blank=True)
    role            = models.CharField(max_length=50, choices=UserRoles.choices, default=UserRoles.TEACHER)

    is_superuser    = models.BooleanField(default=False)
    is_staff        = models.BooleanField(default=False)
    is_active       = models.BooleanField(default=True)

    objects         = UserManager()

    USERNAME_FIELD = "phone_number"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    @property
    def full_name(self):
        return f"{self.last_name} {self.first_name} {self.middle_name or ''}"

    def __str__(self):
        return f"{self.first_name} {self.last_name} {self.middle_name or ''}"

    class Meta:
        ordering = ["-created"]
        verbose_name = "Xodim"
        verbose_name_plural = "Xodimlar"


class LoginAttempt(models.Model):
    """Muvaffaqiyatsiz kirish urinishi (vaqtincha bloklash uchun, qarang: lockout.py)"""

    phone_number = models.CharField(max_length=32, blank=True)
    ip           = models.CharField(max_length=45, db_index=True)
    created      = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Kirish urinishi"
        verbose_name_plural = "Kirish urinishlari"

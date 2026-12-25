from django.contrib.auth.models import BaseUserManager
from django.core.exceptions import ValidationError

from app_users.enums import UserRoles


class UserManager(BaseUserManager):
    def create_user(
            self, 
            first_name: str, 
            last_name: str, 
            phone_number: str, 
            password: str | None = None,
            **kwargs,
        ):
        if not first_name:
            raise ValidationError("Ism - majburiy !")
        if not last_name:
            raise ValidationError("Familiya - majburiy !")
        if not phone_number:
            raise ValidationError("Telefon raqam - majburiy !")
        
        email = kwargs.pop("email", None)
        email = self.normalize_email(email=email)

        user = self.model(
            first_name=first_name,
            last_name=last_name,
            phone_number=phone_number,
            email=email,
            **kwargs,
        )

        if password:
            user.set_password(raw_password=password)
        user.save()
        
        return user


    def create_superuser(
            self,
            first_name: str,
            last_name: str,
            phone_number: str,
            password: str,
            **kwargs,
        ):

        user = self.create_user(
            first_name, 
            last_name, 
            phone_number, 
            password, 
            **kwargs
        )
        user.is_staff = True
        user.is_superuser = True
        user.role = UserRoles.SUPERUSER
        user.save()
        
        return user

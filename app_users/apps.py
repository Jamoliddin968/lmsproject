from django.apps import AppConfig


class AppUsersConfig(AppConfig):
    name = 'app_users'
    verbose_name = 'Avtorizatsiya & Autentifikatsiya'

    def ready(self):
        from . import lockout   # kirish urinishlari signallarini ulash
        return super().ready()

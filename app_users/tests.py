from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from app_users.models import LoginAttempt, User

PHONE = "+998901110001"
PASSWORD = "Togri-parol-77"


# Tez xeshlash faqat testlarni tezlashtirish uchun
@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class LoginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("Ustoz", "Bir", PHONE, PASSWORD)

    def login(self, password, phone=PHONE, url="/users/login/", **extra):
        self.client.logout()
        name = "username" if "admin" in url else "phone_number"
        self.client.post(url, {name: phone, "password": password}, **extra)
        return "_auth_user_id" in self.client.session

    def test_lock_after_five_failures_and_unlock(self):
        for _ in range(5):
            self.assertFalse(self.login("xato"))
        self.assertFalse(self.login(PASSWORD))
        self.assertEqual(LoginAttempt.objects.count(), 5)
        self.assertContains(self.client.get("/users/login/"), "daqiqadan keyin")
        self.assertTrue(self.login(PASSWORD, REMOTE_ADDR="10.0.0.9"))      # boshqa joydan kirish mumkin
        LoginAttempt.objects.update(created=timezone.now() - timedelta(minutes=16))
        self.assertTrue(self.login(PASSWORD))

    def test_success_resets_counter(self):
        for _ in range(4):
            self.login("xato")
        self.assertTrue(self.login(PASSWORD))
        self.assertFalse(LoginAttempt.objects.exists())

    def test_django_admin_is_protected_too(self):
        User.objects.update(is_staff=True, is_superuser=True)
        for _ in range(5):
            self.login("xato", url="/admin/login/")
        self.assertFalse(self.login(PASSWORD, url="/admin/login/"))

    def test_many_phones_from_one_ip(self):
        for i in range(20):
            self.login("xato", phone=f"+99890222{i:04d}")
        self.assertFalse(self.login(PASSWORD))

    def test_forged_forwarded_header_is_ignored(self):
        for i in range(5):
            self.login("xato", HTTP_X_FORWARDED_FOR=f"1.1.1.{i}")
        self.assertFalse(self.login(PASSWORD, HTTP_X_FORWARDED_FOR="2.2.2.2"))

    def test_change_own_password(self):
        self.client.force_login(self.user)
        data = {"old_password": "xato", "new_password1": "Yangi-parol-88", "new_password2": "Yangi-parol-88"}
        self.assertEqual(self.client.post("/users/password/", data).status_code, 200)
        data["old_password"] = PASSWORD
        self.assertRedirects(self.client.post("/users/password/", data), "/groups/")
        self.assertEqual(self.client.get("/groups/").status_code, 200)     # sessiya saqlanadi
        self.assertTrue(self.login("Yangi-parol-88"))

from uuid import uuid4

from django.db import models


class Subject(models.Model):
    id = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    name = models.CharField(max_length=50, unique=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    def  __str__(self):
        return self.name

    class Meta:
        verbose_name = "Fan"
        verbose_name_plural = "Fanlar"


class Student(models.Model):
    id = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    first_name = models.CharField(max_length=50)
    last_name = models.CharField(max_length=50)
    middle_name = models.CharField(max_length=50, null=True, blank=True)
    email = models.EmailField(max_length=50, null=True, blank=True, unique=True)
    phone_number = models.EmailField(max_length=13, blank=True, null=True)
    adress = models.CharField(max_length=100, blank=True, null=True)
    profile_image = models.ImageField(upload_to="students/", blank=True, default="students/user-default.png")
from uuid import uuid4

from django.db import models


class Subject(models.Model):
    id          = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    name        = models.CharField(max_length=50, unique=True)
    created     = models.DateTimeField(auto_now_add=True)
    updated     = models.DateTimeField(auto_now=True)

    def  __str__(self):
        return self.name

    class Meta:
        verbose_name = "Fan"
        verbose_name_plural = "Fanlar"


class Student(models.Model):
    id              = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created         = models.DateTimeField(auto_now_add=True)
    updated         = models.DateTimeField(auto_now=True)
    first_name      = models.CharField(max_length=50)
    last_name       = models.CharField(max_length=50)
    middle_name     = models.CharField(max_length=50, null=True, blank=True)
    email           = models.EmailField(max_length=50, null=True, blank=True, unique=True)
    phone_number    = models.EmailField(max_length=13, blank=True, null=True)
    adress          = models.CharField(max_length=100, blank=True, null=True)
    profile_image   = models.ImageField(upload_to="students/", blank=True, default="students/user-default.png")
    groups          = models.ManyToManyField(to="Group")

    def  __str__(self):
        return f"{self.first_name} {self.last_name} {self.middle_name or ''}"
    
    class Meta:
        verbose_name            = "Talaba"
        verbose_name_plural     = "Talabalar"

class Group(models.Model):
    id          = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created     = models.DateTimeField(auto_now_add=True)
    updated     = models.DateTimeField(auto_now=True)
    name        = models.CharField(max_length=25, unique=True)
    subject     = models.ForeignKey(to=Subject, on_delete=models.PROTECT)
    # TODO: teacher

    def  __str__(self):
        return self.name
    
    class Meta:
        verbose_name = "Gurux"
        verbose_name_plural = "Guruxlar"

class Payment(models.Model):
    id          = models.UUIDField(primary_key=True, unique=True, default=uuid4, editable=False)
    created     = models.DateTimeField(auto_now_add=True)
    updated     = models.DateTimeField(auto_now=True)
    
    student     = models.ForeignKey(to=Student, on_delete=models.SET_NULL, null=True)
    _student    = models.CharField(max_length=100, null=True, blank=True)

    group       = models.ForeignKey(to=Group, on_delete=models.SET_NULL, null=True)
    _group      = models.CharField(max_length=100, null=True, blank=True)

    year        = models.IntegerField()
    month       = models.IntegerField()
    amount      = models.DecimalField(max_digits=12, decimal_places=2)
    # TODO: created_by = ...

    def __str__(self):
        return f"{self.student} - {self.month}.{self.year} - {self.amount}"
    
    class Meta:
        verbose_name            = "To'lov"
        verbose_name_plural     = "To'lovlar"
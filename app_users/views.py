from django.shortcuts import render, redirect

from django.contrib.auth import authenticate, login, logout
from django.contrib import messages


def login_user(request):
    if request.method == "POST":
        phone_number = request.POST.get("phone_number")
        password = request.POST.get("password")

        user = authenticate(request, username=phone_number, password=password)

        if user:
            login(request, user)
            return redirect("/")

        messages.error(request, "Tel. raqam yoki Parol xato")
        return redirect("/users/login/")

    return render(request, "login.html")


def logout_user(request):
    logout(request)
    return redirect("/users/login/")

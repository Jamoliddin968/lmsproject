from django.shortcuts import render, redirect

from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib import messages

from app_users.lockout import locked_minutes


def login_user(request):
    if request.method == "POST":
        phone_number = request.POST.get("phone_number")
        password = request.POST.get("password")

        user = authenticate(request, username=phone_number, password=password)

        if user:
            login(request, user)
            return redirect("/")

        minutes = locked_minutes(request, phone_number)
        if minutes:
            messages.error(request, f"Parol ko'p marta noto'g'ri kiritildi. {minutes} daqiqadan keyin qayta urinib ko'ring")
        else:
            messages.error(request, "Tel. raqam yoki Parol xato")
        return redirect("/users/login/")

    return render(request, "login.html")


def logout_user(request):
    logout(request)
    return redirect("/users/login/")


@login_required(login_url="/users/login/")
def change_password(request):
    """Xodim (istalgan rol) o'z parolini almashtiradi"""
    from app_main.forms import OwnPasswordForm

    form = OwnPasswordForm(request.user)

    if request.method == "POST":
        form = OwnPasswordForm(request.user, request.POST)

        if form.is_valid():
            form.save()
            update_session_auth_hash(request, form.user)    # shu qurilmada tizimdan chiqib ketmasin
            messages.success(request, "Parol almashtirildi")
            return redirect("/groups/")

    return render(request, "edit.html", context={"title": "Parolni almashtirish", "form": form})

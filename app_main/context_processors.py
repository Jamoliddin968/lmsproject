from app_main.permissions import is_admin, is_superadmin


def roles(request):
    """Shablonlarda menyu va tugmalarni rolga qarab ko'rsatish uchun: {% if is_admin %} ..."""
    return {
        "is_admin": is_admin(request.user),
        "is_superadmin": is_superadmin(request.user),
    }

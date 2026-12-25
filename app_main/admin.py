from django.contrib import admin

from . import models


admin.site.register(models.Subject)
admin.site.register(models.Group)
admin.site.register(models.Student)
admin.site.register(models.Payment)
admin.site.register(models.Expense)
admin.site.register(models.Lesson)
admin.site.register(models.Attendance)


@admin.register(models.ChangeLog)
class ChangeLogAdmin(admin.ModelAdmin):
    """Tarix faqat o'qish uchun"""
    list_display = ("created", "user_name", "object_type", "object_name", "action")
    list_filter = ("object_type", "action")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

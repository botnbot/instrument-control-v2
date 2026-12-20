from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'first_name', 'last_name', 'position', 'rfid_card', 'is_active')
    list_filter = ('is_active', 'is_staff', 'groups')
    search_fields = ('username', 'first_name', 'last_name', 'position', 'rfid_card')

    fieldsets = UserAdmin.fieldsets + (
        ('Дополнительная информация', {'fields': ('position', 'rfid_card')}),
    )

    add_fieldsets = UserAdmin.add_fieldsets + (
        ('Дополнительная информация', {'fields': ('position', 'rfid_card')}),
    )


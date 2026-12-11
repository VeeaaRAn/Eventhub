from django.contrib import admin

from .models import Registration


@admin.register(Registration)
class RegistrationAdmin(admin.ModelAdmin):
    list_display = ["registration_id", "full_name", "email", "event", "ticket_category", "created_at"]
    list_filter = ["event__organization", "created_at"]
    search_fields = ["registration_id", "full_name", "email", "phone"]
    readonly_fields = ["registration_id", "answers", "created_at"]

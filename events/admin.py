from django.contrib import admin

from .models import Event, FormField, LandingPage, TicketCategory


class TicketCategoryInline(admin.TabularInline):
    model = TicketCategory
    extra = 0


class FormFieldInline(admin.TabularInline):
    model = FormField
    extra = 0
    fields = ["order", "label", "key", "field_type", "required"]


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ["name", "organization", "date", "status", "is_taken_down", "total_registrations"]
    list_filter = ["status", "is_taken_down", "category", "mode"]
    search_fields = ["name", "slug", "organization__name"]
    readonly_fields = ["slug", "created_at", "updated_at"]
    inlines = [TicketCategoryInline, FormFieldInline]
    actions = ["take_down", "restore"]

    @admin.action(description="Take down selected events")
    def take_down(self, request, queryset):
        queryset.update(is_taken_down=True)

    @admin.action(description="Restore selected events")
    def restore(self, request, queryset):
        queryset.update(is_taken_down=False)


admin.site.register(LandingPage)


from django.contrib import admin

from .models import Booking


class BookingStatusFilter(admin.SimpleListFilter):
    title = "Статус"
    parameter_name = "status"

    def lookups(self, request, model_admin):
        return Booking.Status.choices

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(status=self.value())
        return queryset


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "guest",
        "property_title",
        "rental_unit_title",
        "check_in_display",
        "check_out_display",
        "guests_display",
        "total_price_display",
        "status_display",
        "created_at_display",
    )

    list_display_links = ("id", "guest")

    list_filter = (
        BookingStatusFilter,
        ("check_in", admin.DateFieldListFilter),
        ("check_out", admin.DateFieldListFilter),
        ("created_at", admin.DateFieldListFilter),
    )

    search_fields = (
        "user__username",
        "user__first_name",
        "user__last_name",
        "user__email",
        "rental_unit__title",
        "rental_unit__property__title",
        "contact_name",
        "contact_email",
        "contact_phone",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    autocomplete_fields = (
        "user",
        "rental_unit",
    )

    list_select_related = (
        "user",
        "rental_unit",
        "rental_unit__property",
    )

    date_hierarchy = "check_in"

    ordering = ("-created_at",)

    list_per_page = 25

    fieldsets = (
        (
            "Основна інформація",
            {
                "fields": ("user", "rental_unit", "status")
            },
        ),
        (
            "Дати та кількість гостей",
            {
                "fields": ("check_in", "check_out", "guests")
            },
        ),
        (
            "Контактна інформація",
            {
                "fields": (
                    "contact_name",
                    "contact_phone",
                    "contact_email",
                    "special_requests",
                )
            },
        ),
        (
            "Вартість",
            {
                "fields": ("price_per_night", "total_price")
            },
        ),
        (
            "Системна інформація",
            {
                "fields": ("created_at", "updated_at"),
                "classes": ("collapse",),
            },
        ),
    )

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        labels = {
            "user": "Гість",
            "rental_unit": "Одиниця розміщення",
            "status": "Статус",
            "check_in": "Дата заїзду",
            "check_out": "Дата виїзду",
            "guests": "Кількість гостей",
            "contact_name": "Контактна особа",
            "contact_phone": "Контактний телефон",
            "contact_email": "Контактна пошта",
            "special_requests": "Особливі побажання",
            "price_per_night": "Ціна за ніч",
            "total_price": "Загальна вартість",
        }

        formfield = super().formfield_for_dbfield(
            db_field, request, **kwargs
        )

        if formfield and db_field.name in labels:
            formfield.label = labels[db_field.name]

        return formfield

    @admin.display(description="Гість", ordering="user__username")
    def guest(self, obj):
        full_name = obj.user.get_full_name()
        return full_name or obj.user.username

    @admin.display(
        description="Об'єкт розміщення",
        ordering="rental_unit__property__title",
    )
    def property_title(self, obj):
        return obj.rental_unit.property.title

    @admin.display(description="Одиниця розміщення")
    def rental_unit_title(self, obj):
        return obj.rental_unit.title

    @admin.display(description="Дата заїзду", ordering="check_in")
    def check_in_display(self, obj):
        return obj.check_in

    @admin.display(description="Дата виїзду", ordering="check_out")
    def check_out_display(self, obj):
        return obj.check_out

    @admin.display(description="Кількість гостей", ordering="guests")
    def guests_display(self, obj):
        return obj.guests

    @admin.display(description="Загальна вартість", ordering="total_price")
    def total_price_display(self, obj):
        return obj.total_price

    @admin.display(description="Статус", ordering="status")
    def status_display(self, obj):
        return obj.get_status_display()

    @admin.display(description="Дата створення", ordering="created_at")
    def created_at_display(self, obj):
        return obj.created_at

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Бронювання"

        return super().changelist_view(
            request,
            extra_context=extra_context,
        )
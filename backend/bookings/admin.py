
from django.contrib import admin
from django import forms
from django.utils import timezone
from types import SimpleNamespace

from properties.models import Property, RentalUnit

from .capacity import (
    active_booking_capacity,
    lock_property_booking_capacity,
    maximum_active_booking_occupancy,
)
from .models import Booking
from .expiration import active_booking_condition, is_booking_active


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

    class BookingAdminForm(forms.ModelForm):
        class Meta:
            model = Booking
            fields = "__all__"

        def clean(self):
            cleaned_data = super().clean()
            if not cleaned_data:
                return cleaned_data

            capacity_fields = ("check_in", "check_out", "guests")
            if any(
                field not in cleaned_data or cleaned_data[field] is None
                for field in capacity_fields
            ):
                return cleaned_data

            new_status = cleaned_data.get("status")
            new_rental_unit = cleaned_data.get("rental_unit")
            if new_status is None or new_rental_unit is None:
                return cleaned_data

            now = timezone.now()

            old_booking = None
            if self.instance.pk:
                old_booking = (
                    Booking.objects
                    .filter(pk=self.instance.pk)
                    .values(
                        "rental_unit_id",
                        "status",
                        "check_in",
                        "check_out",
                        "guests",
                        "created_at",
                    )
                    .first()
                )
                if old_booking is None:
                    self.add_error(
                        None,
                        "This booking no longer exists. Reload the page.",
                    )
                    return cleaned_data

            if old_booking is None:
                allowed_initial_status = Booking.Status.PENDING
                status_change_allowed = new_status == allowed_initial_status
            else:
                old_status = old_booking["status"]
                status_change_allowed = (
                    new_status == old_status
                    or (
                        old_status == Booking.Status.PENDING
                        and new_status == Booking.Status.REJECTED
                    )
                )

            if not status_change_allowed:
                self.add_error(
                    "status",
                    "This status change is not allowed through Django Admin. "
                    "Use the owner booking API to process the transition.",
                )
                return cleaned_data

            old_rental_unit_id = (
                old_booking["rental_unit_id"] if old_booking else None
            )
            old_status = old_booking["status"] if old_booking else None
            old_created_at = (
                old_booking["created_at"] if old_booking else None
            )
            old_is_active = is_booking_active(
                old_status,
                old_created_at,
                now=now,
            )
            new_is_active = is_booking_active(
                new_status,
                old_created_at or now,
                now=now,
            )
            occupancy_changed = (
                old_booking is None
                or old_rental_unit_id != new_rental_unit.pk
                or old_booking["check_in"] != cleaned_data.get("check_in")
                or old_booking["check_out"] != cleaned_data.get("check_out")
                or old_booking["guests"] != cleaned_data.get("guests")
            )

            if not old_is_active and not new_is_active:
                return cleaned_data
            if (
                old_is_active
                and new_is_active
                and old_status == new_status
                and not occupancy_changed
            ):
                return cleaned_data

            unit_ids = {new_rental_unit.pk}
            if old_rental_unit_id is not None:
                unit_ids.add(old_rental_unit_id)

            # Keep the shared RentalUnit -> Booking lock order. Sorting also
            # makes admin moves between rental units deterministic.
            locked_units = {
                rental_unit.pk: rental_unit
                for rental_unit in (
                    RentalUnit.objects
                    .select_for_update()
                    .filter(pk__in=sorted(unit_ids))
                    .order_by("pk")
                )
            }
            locked_unit = locked_units.get(new_rental_unit.pk)
            if locked_unit is None:
                self.add_error("rental_unit", "Rental unit no longer exists.")
                return cleaned_data

            property_ids = sorted({
                locked_unit.property_id,
                *(
                    [locked_units[old_rental_unit_id].property_id]
                    if old_rental_unit_id in locked_units
                    else []
                ),
            })
            for property_id in property_ids:
                lock_property_booking_capacity(property_id)

            current_booking = None
            if self.instance.pk:
                current_booking = (
                    Booking.objects
                    .select_for_update()
                    .filter(pk=self.instance.pk)
                    .first()
                )
                if (
                    current_booking is None
                    or current_booking.rental_unit_id != old_rental_unit_id
                    or current_booking.status != old_booking["status"]
                    or current_booking.check_in != old_booking["check_in"]
                    or current_booking.check_out != old_booking["check_out"]
                    or current_booking.guests != old_booking["guests"]
                    or current_booking.created_at != old_booking["created_at"]
                ):
                    self.add_error(
                        None,
                        "This booking changed concurrently. Reload the page.",
                    )
                    return cleaned_data

                now = timezone.now()
                old_is_active = is_booking_active(
                    current_booking.status,
                    current_booking.created_at,
                    now=now,
                )
                new_is_active = is_booking_active(
                    new_status,
                    current_booking.created_at,
                    now=now,
                )
            else:
                now = timezone.now()
                old_is_active = False
                new_is_active = is_booking_active(
                    new_status,
                    now,
                    now=now,
                )

            if not new_is_active or (old_is_active and not occupancy_changed):
                return cleaned_data

            if locked_unit.property.property_type in (
                Property.PropertyType.APARTMENT,
                Property.PropertyType.HOUSE,
            ):
                overlapping_property_bookings = Booking.objects.filter(
                    rental_unit__property_id=locked_unit.property_id,
                    check_in__lt=cleaned_data["check_out"],
                    check_out__gt=cleaned_data["check_in"],
                ).filter(active_booking_condition(now=now))
                if self.instance.pk:
                    overlapping_property_bookings = (
                        overlapping_property_bookings.exclude(
                            pk=self.instance.pk
                        )
                    )
                if overlapping_property_bookings.exists():
                    self.add_error(
                        "check_in",
                        "This property already has an active booking for "
                        "overlapping dates.",
                    )
                    return cleaned_data

            proposed_booking = SimpleNamespace(
                check_in=cleaned_data["check_in"],
                check_out=cleaned_data["check_out"],
                guests=cleaned_data["guests"],
            )
            peak_occupancy = maximum_active_booking_occupancy(
                locked_unit,
                exclude_booking_id=self.instance.pk,
                additional_booking=proposed_booking,
                now=now,
            )
            if peak_occupancy > active_booking_capacity(locked_unit):
                self.add_error(
                    "status",
                    "This change would exceed the rental unit capacity "
                    "for active bookings.",
                )

            return cleaned_data

    form = BookingAdminForm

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

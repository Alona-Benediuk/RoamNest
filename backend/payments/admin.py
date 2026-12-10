
from datetime import timedelta

from django.contrib import admin, messages
from django.db import transaction
from django.utils import timezone

from .models import Payment, Payout, PaymentMethod


# =====================================================
# ДОПОМІЖНІ ФУНКЦІЇ
# =====================================================

STATUS_LABELS = {
    "PENDING": "Очікує підтвердження",
    "EXPECTED": "Очікується",
    "PAID": "Сплачено",
    "CANCELLED": "Скасовано",
    "REFUNDED": "Повернено",
    "FAILED": "Неуспішний",
    "SUCCEEDED": "Успішний",
    "PROCESSING": "В обробці",
    "VERIFIED": "Підтверджено",
    "UNVERIFIED": "Не підтверджено",
}


def get_ukrainian_status(obj):
    value = obj.status
    return STATUS_LABELS.get(
        value,
        obj.get_status_display() if hasattr(obj, "get_status_display") else value,
    )


# =====================================================
# УНІВЕРСАЛЬНИЙ ФІЛЬТР ЗА ЗНАЧЕННЯМ
# =====================================================

class UkrainianValueFilter(admin.SimpleListFilter):
    field_name = None
    title = "Фільтр"

    def lookups(self, request, model_admin):
        field = model_admin.model._meta.get_field(self.field_name)

        if field.choices:
            return [
                (value, STATUS_LABELS.get(value, label))
                for value, label in field.choices
            ]

        values = (
            model_admin.model.objects
            .order_by()
            .values_list(self.field_name, flat=True)
            .distinct()
        )

        return [
            (value, str(value))
            for value in values
            if value not in (None, "")
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(
                **{self.field_name: self.value()}
            )
        return queryset


class PaymentStatusFilter(UkrainianValueFilter):
    title = "Статус платежу"
    parameter_name = "status"
    field_name = "status"


class PaymentProviderFilter(UkrainianValueFilter):
    title = "Платіжний провайдер"
    parameter_name = "provider"
    field_name = "provider"


class PaymentCurrencyFilter(UkrainianValueFilter):
    title = "Валюта"
    parameter_name = "currency"
    field_name = "currency"


class PayoutStatusFilter(UkrainianValueFilter):
    title = "Статус виплати"
    parameter_name = "status"
    field_name = "status"


class PaymentMethodBrandFilter(UkrainianValueFilter):
    title = "Платіжна система"
    parameter_name = "brand"
    field_name = "brand"


class PaymentMethodStatusFilter(UkrainianValueFilter):
    title = "Статус картки"
    parameter_name = "status"
    field_name = "status"


# =====================================================
# ФІЛЬТР ЗА ДАТОЮ СТВОРЕННЯ
# =====================================================

class UkrainianDateFilter(admin.SimpleListFilter):
    title = "За датою створення"
    parameter_name = "created_period"

    def lookups(self, request, model_admin):
        return (
            ("today", "Сьогодні"),
            ("week", "Останні 7 днів"),
            ("month", "Цей місяць"),
            ("year", "Цей рік"),
        )

    def queryset(self, request, queryset):
        now = timezone.localtime(timezone.now())
        value = self.value()

        if value == "today":
            return queryset.filter(created_at__date=now.date())

        if value == "week":
            return queryset.filter(
                created_at__date__gte=now.date() - timedelta(days=7)
            )

        if value == "month":
            return queryset.filter(
                created_at__year=now.year,
                created_at__month=now.month,
            )

        if value == "year":
            return queryset.filter(created_at__year=now.year)

        return queryset


# =====================================================
# ФІЛЬТРИ ЗА ІНШИМИ ДАТАМИ
# =====================================================

class UkrainianDateFieldListFilter(admin.DateFieldListFilter):

    TITLES = {
        "created_at": "За датою створення",
        "updated_at": "За датою оновлення",
        "paid_at": "За датою оплати",
        "scheduled_at": "За датою запланованої виплати",
    }

    def __init__(self, field, request, params, model, model_admin, field_path):
        super().__init__(
            field, request, params, model, model_admin, field_path
        )
        self.title = self.TITLES.get(field_path, "За датою")


# =====================================================
# ВИПЛАТИ ВСЕРЕДИНІ ПЛАТЕЖУ
# =====================================================

class PayoutInline(admin.StackedInline):
    model = Payout
    extra = 0
    can_delete = False

    fields = (
        "gross_amount",
        "commission_rate",
        "commission_amount",
        "taxes_amount",
        "net_amount",
        "status",
        "scheduled_at",
        "paid_at",
    )

    readonly_fields = fields

    verbose_name = "Виплата власнику"
    verbose_name_plural = "Виплата власнику"

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# =====================================================
# ПЛАТЕЖІ
# =====================================================

@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "booking_display",
        "guest",
        "property_title",
        "amount_display",
        "currency_display",
        "provider_display",
        "status_display",
        "created_display",
        "paid_display",
    )

    list_display_links = ("id", "booking_display")

    list_filter = (
        PaymentStatusFilter,
        PaymentProviderFilter,
        PaymentCurrencyFilter,
        UkrainianDateFilter,
        ("paid_at", UkrainianDateFieldListFilter),
    )

    search_fields = (
        "booking__user__username",
        "booking__user__first_name",
        "booking__user__last_name",
        "booking__user__email",
        "booking__rental_unit__property__title",
        "booking__contact_name",
        "booking__contact_email",
    )

    readonly_fields = (
        "booking_display",
        "payment_method_display",
        "provider_display",
        "amount_display",
        "currency_display",
        "status_display",
        "order_id",
        "transaction_id",
        "failure_reason_display",
        "created_display",
        "updated_display",
        "paid_display",
    )

    inlines = (PayoutInline,)

    list_select_related = (
        "booking",
        "booking__user",
        "booking__rental_unit",
        "booking__rental_unit__property",
        "payment_method",
    )

    ordering = ("-created_at",)
    list_per_page = 25
    date_hierarchy = "created_at"

    fieldsets = (
        (
            "Основна інформація",
            {
                "fields": (
                    "booking_display",
                    "payment_method_display",
                    "provider_display",
                    "status_display",
                )
            },
        ),
        (
            "Сума платежу",
            {
                "fields": (
                    "amount_display",
                    "currency_display",
                )
            },
        ),
        (
            "Ідентифікатори транзакції",
            {
                "fields": (
                    "order_id",
                    "transaction_id",
                    "failure_reason_display",
                )
            },
        ),
        (
            "Системна інформація",
            {
                "fields": (
                    "created_display",
                    "updated_display",
                    "paid_display",
                ),
                "classes": ("collapse",),
            },
        ),
    )

    @admin.display(description="Бронювання")
    def booking_display(self, obj):
        return f"Бронювання №{obj.booking_id}"

    @admin.display(description="Гість")
    def guest(self, obj):
        user = obj.booking.user
        return user.get_full_name() or user.username

    @admin.display(description="Об'єкт розміщення")
    def property_title(self, obj):
        return obj.booking.rental_unit.property.title

    @admin.display(description="Спосіб оплати")
    def payment_method_display(self, obj):
        if not obj.payment_method:
            return "—"
        return str(obj.payment_method)

    @admin.display(description="Платіжний провайдер")
    def provider_display(self, obj):
        if hasattr(obj, "get_provider_display"):
            return obj.get_provider_display()
        return obj.provider

    @admin.display(description="Сума")
    def amount_display(self, obj):
        return obj.amount

    @admin.display(description="Валюта")
    def currency_display(self, obj):
        return obj.currency

    @admin.display(description="Статус платежу")
    def status_display(self, obj):
        return get_ukrainian_status(obj)

    @admin.display(description="Причина помилки")
    def failure_reason_display(self, obj):
        return obj.failure_reason or "—"

    @admin.display(description="Дата створення", ordering="created_at")
    def created_display(self, obj):
        return obj.created_at

    @admin.display(description="Дата оновлення", ordering="updated_at")
    def updated_display(self, obj):
        return obj.updated_at

    @admin.display(description="Дата оплати", ordering="paid_at")
    def paid_display(self, obj):
        return obj.paid_at

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Платежі"
        return super().changelist_view(
            request, extra_context=extra_context
        )

    def changeform_view(
        self, request, object_id=None, form_url="", extra_context=None
    ):
        extra_context = extra_context or {}
        extra_context["title"] = "Перегляд платежу"
        return super().changeform_view(
            request, object_id, form_url, extra_context
        )


# =====================================================
# ВИПЛАТИ ВЛАСНИКАМ
# =====================================================

@admin.register(Payout)
class PayoutAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "property_title",
        "owner",
        "guest",
        "gross_display",
        "commission_display",
        "taxes_display",
        "net_display",
        "status_display",
        "scheduled_display",
        "paid_display",
    )

    list_display_links = ("id",)

    list_filter = (
        PayoutStatusFilter,
        UkrainianDateFilter,
        ("scheduled_at", UkrainianDateFieldListFilter),
        ("paid_at", UkrainianDateFieldListFilter),
    )

    search_fields = (
        "payment__booking__user__username",
        "payment__booking__user__email",
        "payment__booking__contact_name",
        "payment__booking__rental_unit__property__title",
        "payment__booking__rental_unit__property__owner__username",
        "payment__booking__rental_unit__property__owner__email",
    )

    readonly_fields = (
        "payment_display",
        "gross_display",
        "commission_rate_display",
        "commission_display",
        "taxes_display",
        "net_display",
        "status_display",
        "created_display",
        "scheduled_display",
        "paid_display",
    )

    fields = (
        "payment_display",
        "gross_display",
        "commission_rate_display",
        "commission_display",
        "taxes_display",
        "net_display",
        "status_display",
        "created_display",
        "scheduled_display",
        "paid_display",
    )

    list_select_related = (
        "payment",
        "payment__booking",
        "payment__booking__user",
        "payment__booking__rental_unit",
        "payment__booking__rental_unit__property",
        "payment__booking__rental_unit__property__owner",
    )

    ordering = ("-created_at",)
    list_per_page = 25

    @admin.display(description="Платіж")
    def payment_display(self, obj):
        return f"Платіж №{obj.payment_id}"

    @admin.display(description="Об'єкт розміщення")
    def property_title(self, obj):
        return obj.payment.booking.rental_unit.property.title

    @admin.display(description="Власник")
    def owner(self, obj):
        user = obj.payment.booking.rental_unit.property.owner
        return user.get_full_name() or user.username

    @admin.display(description="Гість")
    def guest(self, obj):
        user = obj.payment.booking.user
        return user.get_full_name() or user.username

    @admin.display(description="Загальна сума")
    def gross_display(self, obj):
        return obj.gross_amount

    @admin.display(description="Ставка комісії")
    def commission_rate_display(self, obj):
        return obj.commission_rate

    @admin.display(description="Сума комісії")
    def commission_display(self, obj):
        return obj.commission_amount

    @admin.display(description="Сума податків")
    def taxes_display(self, obj):
        return obj.taxes_amount

    @admin.display(description="Сума до виплати")
    def net_display(self, obj):
        return obj.net_amount

    @admin.display(description="Статус виплати")
    def status_display(self, obj):
        return get_ukrainian_status(obj)

    @admin.display(description="Дата створення")
    def created_display(self, obj):
        return obj.created_at

    @admin.display(description="Запланована дата виплати")
    def scheduled_display(self, obj):
        return obj.scheduled_at

    @admin.display(description="Дата виплати")
    def paid_display(self, obj):
        return obj.paid_at

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def change_payout_status(self, request, queryset, new_status):
        updated = 0
        skipped = 0

        with transaction.atomic():
            payouts = queryset.select_for_update()

            for payout in payouts:
                if payout.status != Payout.Status.EXPECTED:
                    skipped += 1
                    continue

                payout.status = new_status
                update_fields = ["status"]

                if new_status == Payout.Status.PAID:
                    payout.paid_at = timezone.now()
                    update_fields.append("paid_at")

                payout.save(update_fields=update_fields)
                updated += 1

        return updated, skipped

    @admin.action(description="Підтвердити виплату")
    def mark_as_paid(self, request, queryset):
        updated, skipped = self.change_payout_status(
            request, queryset, Payout.Status.PAID
        )

        self.message_user(
            request,
            f"Підтверджено виплат: {updated}. Пропущено: {skipped}.",
            messages.SUCCESS if updated else messages.WARNING,
        )

    @admin.action(description="Скасувати очікувані виплати")
    def cancel_payouts(self, request, queryset):
        updated, skipped = self.change_payout_status(
            request, queryset, Payout.Status.CANCELLED
        )

        self.message_user(
            request,
            f"Скасовано виплат: {updated}. Пропущено: {skipped}.",
            messages.SUCCESS if updated else messages.WARNING,
        )

    actions = (
        "mark_as_paid",
        "cancel_payouts",
    )

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Виплати власникам"
        return super().changelist_view(
            request, extra_context=extra_context
        )

    def changeform_view(
        self, request, object_id=None, form_url="", extra_context=None
    ):
        extra_context = extra_context or {}
        extra_context["title"] = "Перегляд виплати"
        return super().changeform_view(
            request, object_id, form_url, extra_context
        )


# =====================================================
# СПОСОБИ ОПЛАТИ
# =====================================================

@admin.register(PaymentMethod)
class PaymentMethodAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "user_display",
        "cardholder_display",
        "brand_display",
        "card_number_display",
        "expiry_display",
        "status_display",
        "default_display",
        "created_display",
    )

    list_display_links = ("id", "user_display")

    list_filter = (
        PaymentMethodBrandFilter,
        PaymentMethodStatusFilter,
        "is_default",
        UkrainianDateFilter,
    )

    search_fields = (
        "user__username",
        "user__email",
        "cardholder_name",
        "last4",
    )

    readonly_fields = (
        "user_display",
        "cardholder_display",
        "brand_display",
        "card_number_display",
        "expiry_display",
        "status_display",
        "default_display",
        "created_display",
    )

    fields = readonly_fields

    exclude = ("token",)

    list_select_related = ("user",)

    ordering = ("-created_at",)
    list_per_page = 25

    @admin.display(description="Користувач")
    def user_display(self, obj):
        user = obj.user
        return user.get_full_name() or user.username

    @admin.display(description="Власник картки")
    def cardholder_display(self, obj):
        return obj.cardholder_name

    @admin.display(description="Платіжна система")
    def brand_display(self, obj):
        if hasattr(obj, "get_brand_display"):
            return obj.get_brand_display()
        return obj.brand

    @admin.display(description="Номер картки")
    def card_number_display(self, obj):
        return f"**** **** **** {obj.last4}"

    @admin.display(description="Термін дії")
    def expiry_display(self, obj):
        return f"{obj.expiry_month:02d}/{obj.expiry_year}"

    @admin.display(description="Статус картки")
    def status_display(self, obj):
        return get_ukrainian_status(obj)

    @admin.display(description="Основна картка", boolean=True)
    def default_display(self, obj):
        return obj.is_default

    @admin.display(description="Дата додавання")
    def created_display(self, obj):
        return obj.created_at

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return True

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Способи оплати"
        return super().changelist_view(
            request, extra_context=extra_context
        )

    def changeform_view(
        self, request, object_id=None, form_url="", extra_context=None
    ):
        extra_context = extra_context or {}
        extra_context["title"] = "Перегляд способу оплати"
        return super().changeform_view(
            request, object_id, form_url, extra_context
        )

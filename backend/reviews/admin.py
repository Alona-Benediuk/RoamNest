
from django.contrib import admin, messages
from django.utils import timezone

from .models import Review, ReviewImage


# =====================================================
# УКРАЇНСЬКІ НАЗВИ СТАТУСІВ
# =====================================================

STATUS_LABELS = {
    "PENDING": "Очікує модерації",
    "APPROVED": "Схвалено",
    "REJECTED": "Відхилено",
}


# =====================================================
# ФОТОГРАФІЇ ВІДГУКІВ
# =====================================================

class ReviewImageInline(admin.TabularInline):
    model = ReviewImage
    extra = 0
    can_delete = False

    fields = (
        "image_key",
        "image_url",
        "created_at",
    )

    readonly_fields = (
        "image_key",
        "image_url",
        "created_at",
    )

    verbose_name = "Фотографія"
    verbose_name_plural = "Фотографії відгуку"

    def has_add_permission(self, request, obj=None):
        return False


# =====================================================
# ФІЛЬТР ЗА СТАТУСОМ
# =====================================================

class ReviewStatusFilter(admin.SimpleListFilter):
    title = "Статус модерації"
    parameter_name = "status"

    def lookups(self, request, model_admin):
        return (
            ("PENDING", "Очікує модерації"),
            ("APPROVED", "Схвалено"),
            ("REJECTED", "Відхилено"),
        )

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(status=self.value())

        return queryset


# =====================================================
# ВІДГУКИ
# =====================================================

@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "booking_display",
        "guest_display",
        "property_display",
        "overall_rating",
        "cleanliness",
        "location",
        "amenities",
        "status_display",
        "created_at",
        "published_at",
    )

    list_display_links = (
        "id",
        "booking_display",
    )

    list_filter = (
        ReviewStatusFilter,
        "created_at",
        "published_at",
    )

    search_fields = (
        "id",
        "booking__user__username",
        "booking__user__first_name",
        "booking__user__last_name",
        "booking__user__email",
        "booking__contact_name",
        "booking__contact_email",
        "booking__rental_unit__property__title",
        "comment",
    )

    readonly_fields = (
        "id",
        "booking_display",
        "guest_display",
        "property_display",
        "created_at",
        "published_at",
    )

    fields = (
        "id",
        "booking_display",
        "guest_display",
        "property_display",
        "overall_rating",
        "cleanliness",
        "location",
        "amenities",
        "comment",
        "status",
        "created_at",
        "published_at",
    )

    inlines = (ReviewImageInline,)

    list_select_related = (
        "booking",
        "booking__user",
        "booking__rental_unit",
        "booking__rental_unit__property",
    )

    ordering = ("-created_at",)
    list_per_page = 25

    # -------------------------------------------------
    # НАЗВИ ПОЛІВ
    # -------------------------------------------------

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)

        labels = {
            "overall_rating": "Загальна оцінка",
            "cleanliness": "Чистота",
            "location": "Розташування",
            "amenities": "Зручності",
            "comment": "Коментар",
            "status": "Статус модерації",
        }

        for field_name, label in labels.items():
            if field_name in form.base_fields:
                form.base_fields[field_name].label = label

        if "status" in form.base_fields:
            form.base_fields["status"].choices = [
                ("PENDING", "Очікує модерації"),
                ("APPROVED", "Схвалено"),
                ("REJECTED", "Відхилено"),
            ]

        return form

    # -------------------------------------------------
    # ВІДОБРАЖЕННЯ ДАНИХ
    # -------------------------------------------------

    @admin.display(description="Бронювання")
    def booking_display(self, obj):
        return f"Бронювання №{obj.booking_id}"

    @admin.display(description="Гість")
    def guest_display(self, obj):
        user = obj.booking.user
        return user.get_full_name() or user.username

    @admin.display(description="Об'єкт нерухомості")
    def property_display(self, obj):
        return obj.booking.rental_unit.property.title

    @admin.display(description="Статус модерації")
    def status_display(self, obj):
        return STATUS_LABELS.get(
            obj.status,
            obj.get_status_display(),
        )

    # -------------------------------------------------
    # ЛОГІКА ЗБЕРЕЖЕННЯ СТАТУСУ
    # -------------------------------------------------

    def save_model(self, request, obj, form, change):
        if obj.status == Review.Status.APPROVED:
            if not obj.published_at:
                obj.published_at = timezone.now()

        elif obj.status in (
            Review.Status.PENDING,
            Review.Status.REJECTED,
        ):
            obj.published_at = None

        super().save_model(request, obj, form, change)

    # -------------------------------------------------
    # МАСОВЕ СХВАЛЕННЯ
    # -------------------------------------------------

    @admin.action(description="Схвалити вибрані відгуки")
    def approve_selected(self, request, queryset):
        updated = 0

        for review in queryset:
            if review.status != Review.Status.APPROVED:
                review.status = Review.Status.APPROVED
                review.published_at = timezone.now()

                review.save(
                    update_fields=("status", "published_at")
                )

                updated += 1

        self.message_user(
            request,
            f"Схвалено відгуків: {updated}.",
            messages.SUCCESS,
        )

    # -------------------------------------------------
    # МАСОВЕ ВІДХИЛЕННЯ
    # -------------------------------------------------

    @admin.action(description="Відхилити вибрані відгуки")
    def reject_selected(self, request, queryset):
        updated = 0

        for review in queryset:
            if review.status != Review.Status.REJECTED:
                review.status = Review.Status.REJECTED
                review.published_at = None

                review.save(
                    update_fields=("status", "published_at")
                )

                updated += 1

        self.message_user(
            request,
            f"Відхилено відгуків: {updated}.",
            messages.SUCCESS,
        )

    actions = (
        "approve_selected",
        "reject_selected",
    )

    # -------------------------------------------------
    # ЗАГОЛОВКИ СТОРІНОК
    # -------------------------------------------------

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Відгуки"

        extra_context["pending_reviews_count"] = (
            Review.objects.filter(
                status=Review.Status.PENDING
            ).count()
        )

        return super().changelist_view(
            request,
            extra_context=extra_context,
        )

    def changeform_view(
        self, request, object_id=None, form_url="", extra_context=None
    ):
        extra_context = extra_context or {}
        extra_context["title"] = (
            "Перегляд відгуку"
            if object_id
            else "Додавання відгуку"
        )

        return super().changeform_view(
            request,
            object_id,
            form_url,
            extra_context,
        )


# =====================================================
# ОКРЕМИЙ РОЗДІЛ ФОТОГРАФІЙ
# =====================================================

@admin.register(ReviewImage)
class ReviewImageAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "review",
        "image_key",
        "created_at",
    )

    list_filter = (
        "created_at",
    )

    search_fields = (
        "review__id",
        "review__booking__user__username",
        "image_key",
    )

    readonly_fields = (
        "review",
        "image_key",
        "image_url",
        "created_at",
    )

    fields = (
        "review",
        "image_key",
        "image_url",
        "created_at",
    )

    list_select_related = (
        "review",
        "review__booking",
    )

    ordering = ("-created_at",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return True

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Фотографії відгуків"

        return super().changelist_view(
            request,
            extra_context=extra_context,
        )

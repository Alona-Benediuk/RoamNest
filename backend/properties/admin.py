
from django.contrib import admin, messages
from django import forms
from django.db.models import Count
from django.forms.models import BaseInlineFormSet
from django.utils.html import format_html

from .models import (
    Property,
    RentalUnit,
    Amenity,
    PropertyImage,
    Category,
    PropertyCollection,
    PropertyPolicy,
    CheckoutInstruction,
)
from .locking import lock_property_rental_unit_publication


# =====================================================
# УКРАЇНСЬКІ НАЗВИ ПОЛІВ ТА ВАРІАНТІВ
# =====================================================

FIELD_LABELS = {
    "name": "Назва",
    "slug": "URL-адреса (slug)",
    "description": "Опис",
    "additional_information": "Додаткова інформація",
    "image_url": "Посилання на фотографію",
    "image_key": "Ключ фотографії",
    "sort_order": "Порядок сортування",
    "is_active": "Активна",
    "is_main": "Головна фотографія",
    "is_published": "Опубліковано",
    "owner": "Власник",
    "title": "Назва",
    "property_type": "Тип житла",
    "status": "Статус",
    "address": "Адреса",
    "city": "Місто",
    "country": "Країна",
    "latitude": "Широта",
    "longitude": "Довгота",
    "distance_from_city_center": "Відстань від центру міста (км)",
    "amenities": "Зручності",
    "categories": "Категорії",
    "property": "Об'єкт нерухомості",
    "rental_unit": "Одиниця розміщення",
    "room_type": "Тип приміщення",
    "area": "Площа (м²)",
    "price_per_night": "Ціна за ніч",
    "max_guests": "Максимальна кількість гостей",
    "bedrooms": "Кількість спалень",
    "beds": "Кількість ліжок",
    "bathrooms": "Кількість ванних кімнат",
    "rooms_count": "Кількість кімнат / місць",
    "check_in_time": "Час заїзду",
    "check_out_time": "Час виїзду",
    "minimum_age": "Мінімальний вік гостя",
    "children_allowed": "Дозволено проживання з дітьми",
    "children_min_age": "Мінімальний вік дитини",
    "children_max_age": "Максимальний вік дитини",
    "pets_allowed": "Дозволено проживання з тваринами",
    "smoking_allowed": "Дозволено куріння",
    "policy": "Правила проживання",
    "sort_order": "Порядок сортування",
    "created_at": "Дата створення",
    "updated_at": "Дата оновлення",
}


CHOICE_LABELS = {
    "property_type": {
        "APARTMENT": "Квартира",
        "HOUSE": "Будинок",
        "ROOM": "Кімната",
        "HOTEL": "Готель",
        "HOSTEL": "Хостел",
        "VILLA": "Вілла",
    },
    "status": {
        "NEW": "Новий",
        "PUBLISHED": "Опублікований",
        "INACTIVE": "Неактивний",
    },
}


# =====================================================
# БАЗОВИЙ КЛАС ДЛЯ УКРАЇНСЬКИХ ФОРМ
# =====================================================

class UkrainianAdminMixin:

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        formfield = super().formfield_for_dbfield(
            db_field, request, **kwargs
        )

        if formfield:
            formfield.label = FIELD_LABELS.get(
                db_field.name,
                formfield.label,
            )

            choices = CHOICE_LABELS.get(db_field.name)

            if choices and hasattr(formfield, "choices"):
                formfield.choices = [
                    (value, choices.get(value, label))
                    for value, label in db_field.choices
                ]

        return formfield


# =====================================================
# ФІЛЬТРИ
# =====================================================

class UkrainianChoiceFilter(admin.SimpleListFilter):
    field_name = None
    title = "Фільтр"

    def lookups(self, request, model_admin):
        field = model_admin.model._meta.get_field(self.field_name)

        labels = CHOICE_LABELS.get(self.field_name, {})

        return [
            (value, labels.get(value, label))
            for value, label in field.choices
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(
                **{self.field_name: self.value()}
            )
        return queryset


class PropertyStatusFilter(UkrainianChoiceFilter):
    title = "Статус публікації"
    parameter_name = "status"
    field_name = "status"


class PropertyTypeFilter(UkrainianChoiceFilter):
    title = "Тип житла"
    parameter_name = "property_type"
    field_name = "property_type"

# =====================================================
# ДОДАТКОВІ УКРАЇНСЬКІ ФІЛЬТРИ
# =====================================================

class DistinctValueFilter(admin.SimpleListFilter):
    field_name = None
    title = "Фільтр"

    def lookups(self, request, model_admin):
        values = (
            model_admin.model.objects
            .order_by()
            .values_list(self.field_name, flat=True)
            .distinct()
        )

        return [
            (value, self.get_label(value))
            for value in values
            if value not in (None, "")
        ]

    def get_label(self, value):
        return str(value)

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(
                **{self.field_name: self.value()}
            )
        return queryset


class PropertyCountryFilter(DistinctValueFilter):
    title = "Країна"
    parameter_name = "country"
    field_name = "country"

    def get_label(self, value):
        return "Україна" if value == "Ukraine" else str(value)


class PropertyCityFilter(DistinctValueFilter):
    title = "Місто"
    parameter_name = "city"
    field_name = "city"


class RentalUnitRoomTypeFilter(DistinctValueFilter):
    title = "Тип приміщення"
    parameter_name = "room_type"
    field_name = "room_type"


class RentalUnitPublishedFilter(admin.SimpleListFilter):
    title = "Статус публікації"
    parameter_name = "is_published"

    def lookups(self, request, model_admin):
        return (
            ("yes", "Опубліковано"),
            ("no", "Не опубліковано"),
        )

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(is_published=True)

        if self.value() == "no":
            return queryset.filter(is_published=False)

        return queryset


# =====================================================
# ВБУДОВАНІ ФОРМИ
# =====================================================

class RentalUnitInlineFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return

        property_obj = self.instance
        whole_property_types = (
            Property.PropertyType.APARTMENT,
            Property.PropertyType.HOUSE,
        )
        if property_obj.property_type not in whole_property_types:
            return

        original_property_type = None
        if property_obj.pk:
            lock_property_rental_unit_publication(property_obj.pk)
            original_property_type = Property.objects.filter(
                pk=property_obj.pk
            ).values_list("property_type", flat=True).first()

        published_count = 0
        publication_requested = False
        for form in self.forms:
            cleaned_data = getattr(form, "cleaned_data", None)
            if not cleaned_data or cleaned_data.get("DELETE", False):
                continue

            is_published = cleaned_data.get(
                "is_published",
                getattr(form.instance, "is_published", False),
            )
            if not is_published:
                continue

            published_count += 1
            if (
                not form.instance.pk
                or not form.initial.get("is_published", False)
            ):
                publication_requested = True

        property_type_changed_to_whole_property = (
            original_property_type is not None
            and original_property_type not in whole_property_types
        )
        if published_count > 1 and (
            publication_requested or property_type_changed_to_whole_property
        ):
            raise forms.ValidationError(
                "APARTMENT and HOUSE properties may have only one "
                "published rental unit."
            )


class RentalUnitInline(UkrainianAdminMixin, admin.TabularInline):
    model = RentalUnit
    formset = RentalUnitInlineFormSet
    extra = 0
    show_change_link = True

    fields = (
        "title",
        "room_type",
        "area",
        "price_per_night",
        "max_guests",
        "bedrooms",
        "beds",
        "bathrooms",
        "rooms_count",
        "is_published",
    )

    verbose_name = "Одиниця розміщення"
    verbose_name_plural = "Одиниці розміщення"


class PropertyImageInline(UkrainianAdminMixin, admin.TabularInline):
    model = PropertyImage
    extra = 0

    fields = (
        "image_preview",
        "rental_unit",
        "image_url",
        "image_key",
        "is_main",
        "created_at",
    )

    readonly_fields = (
        "image_preview",
        "rental_unit",
        "created_at",
    )

    verbose_name = "Фотографія"
    verbose_name_plural = "Фотографії об'єкта"

    @admin.display(description="Попередній перегляд")
    def image_preview(self, obj):
        if not obj or not obj.image_url:
            return "—"

        return format_html(
            '<img src="{}" style="width:120px; height:80px; '
            'object-fit:cover; border-radius:6px;" />',
            obj.image_url,
        )


class PropertyPolicyInline(UkrainianAdminMixin, admin.StackedInline):
    model = PropertyPolicy
    extra = 1
    max_num = 1
    can_delete = True

    fields = (
        "check_in_time",
        "check_out_time",
        "minimum_age",
        "children_allowed",
        "children_min_age",
        "children_max_age",
        "pets_allowed",
        "smoking_allowed",
    )

    verbose_name = "Правила проживання"
    verbose_name_plural = "Правила проживання"


class CheckoutInstructionInline(
    UkrainianAdminMixin,
    admin.TabularInline,
):
    model = CheckoutInstruction
    extra = 1

    fields = (
        "title",
        "description",
        "sort_order",
    )

    verbose_name = "Інструкція"
    verbose_name_plural = "Інструкції"


# =====================================================
# ІНСТРУКЦІЇ ДЛЯ ВИЇЗДУ
# =====================================================

@admin.register(CheckoutInstruction)
class CheckoutInstructionAdmin(UkrainianAdminMixin, admin.ModelAdmin):

    list_display = (
        "id",
        "title",
        "property_title",
        "policy",
        "sort_order",
    )

    search_fields = (
        "title",
        "description",
        "policy__property__title",
        "policy__property__city",
    )

    autocomplete_fields = ("policy",)

    list_select_related = (
        "policy",
        "policy__property",
    )

    ordering = (
        "policy__property__title",
        "sort_order",
        "id",
    )

    list_editable = ("sort_order",)

    fields = (
        "policy",
        "title",
        "description",
        "sort_order",
    )

    @admin.display(description="Об'єкт нерухомості")
    def property_title(self, obj):
        return obj.policy.property.title

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Інструкції для виїзду"

        return super().changelist_view(
            request, extra_context=extra_context
        )


# =====================================================
# ОБ'ЄКТИ НЕРУХОМОСТІ
# =====================================================

@admin.register(Property)
class PropertyAdmin(UkrainianAdminMixin, admin.ModelAdmin):

    change_list_template = "property_change_list.html"

    list_display = (
        "id",
        "title_display",
        "main_image_preview",
        "owner_display",
        "city_display",
        "country_display",
        "property_type_display",
        "status_display",
        "rental_units_total",
        "created_at",
    )

    list_filter = (
        PropertyStatusFilter,
        PropertyTypeFilter,
        PropertyCountryFilter,
        PropertyCityFilter,
        "created_at",
    )

    search_fields = (
        "title",
        "address",
        "city",
        "country",
        "owner__username",
        "owner__first_name",
        "owner__last_name",
        "owner__email",
    )

    readonly_fields = (
        "id",
        "created_at",
        "updated_at",
    )

    autocomplete_fields = ("owner",)

    filter_horizontal = (
        "amenities",
        "categories",
    )

    inlines = (
        RentalUnitInline,
        PropertyImageInline,
        PropertyPolicyInline,
    )

    list_select_related = ("owner",)
    ordering = ("-created_at",)
    list_per_page = 25

    fieldsets = (
        (
            "Основна інформація",
            {
                "fields": (
                    "id",
                    "owner",
                    "title",
                    "description",
                    "additional_information",
                    "property_type",
                )
            },
        ),
        (
            "Адреса та розташування",
            {
                "fields": (
                    "address",
                    "city",
                    "country",
                    "latitude",
                    "longitude",
                    "distance_from_city_center",
                )
            },
        ),
        (
            "Категорії та зручності",
            {
                "fields": (
                    "categories",
                    "amenities",
                )
            },
        ),
        (
            "Публікація",
            {
                "fields": ("status",)
            },
        ),
        (
            "Системна інформація",
            {
                "fields": (
                    "created_at",
                    "updated_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )

    @admin.display(description="Тип житла")
    def property_type_display(self, obj):
        return CHOICE_LABELS["property_type"].get(
            obj.property_type,
            obj.get_property_type_display(),
        )

    @admin.display(description="Головне фото")
    def main_image_preview(self, obj):
        main_image = next(
            (
                image
                for image in obj.images.all()
                if image.is_main and image.image_url
            ),
            None,
        )

        if not main_image:
            return "—"

        return format_html(
            '<img src="{}" style="width:90px; height:60px; '
            'object-fit:cover; border-radius:6px;" />',
            main_image.image_url,
        )

    @admin.display(description="Статус")
    def status_display(self, obj):
        return CHOICE_LABELS["status"].get(
            obj.status,
            obj.get_status_display(),
        )

    @admin.display(description="Одиниць розміщення")
    def rental_units_total(self, obj):
        return obj.rental_units_total

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("owner")
            .prefetch_related(
                "amenities",
                "categories",
                "rental_units",
                "images",
            )
            .annotate(
                rental_units_total=Count(
                    "rental_units",
                    distinct=True,
                )
            )
        )

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}

        extra_context["title"] = "Об'єкти нерухомості"
        extra_context["new_properties_count"] = (
            Property.objects.filter(
                status=Property.Status.NEW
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
            "Перегляд об'єкта нерухомості"
            if object_id
            else "Додавання об'єкта нерухомості"
        )

        return super().changeform_view(
            request, object_id, form_url, extra_context
        )

    @admin.action(description="Опублікувати вибрані об'єкти")
    def publish_selected(self, request, queryset):
        count = 0

        for property_obj in queryset:
            if property_obj.status != Property.Status.PUBLISHED:
                property_obj.status = Property.Status.PUBLISHED
                property_obj.save(
                    update_fields=("status", "updated_at")
                )
                count += 1

        self.message_user(
            request,
            f"Опубліковано об'єктів: {count}",
            messages.SUCCESS,
        )

    @admin.action(description="Призупинити публікацію вибраних об'єктів")
    def deactivate_selected(self, request, queryset):
        count = 0

        for property_obj in queryset:
            if property_obj.status != Property.Status.INACTIVE:
                property_obj.status = Property.Status.INACTIVE
                property_obj.save(
                    update_fields=("status", "updated_at")
                )
                count += 1

        self.message_user(
            request,
            f"Призупинено публікацію об'єктів: {count}",
            messages.SUCCESS,
        )

    @admin.display(description="Назва")
    def title_display(self, obj):
        return obj.title


    @admin.display(description="Власник")
    def owner_display(self, obj):
        return obj.owner


    @admin.display(description="Місто")
    def city_display(self, obj):
        return obj.city


    @admin.display(description="Країна")
    def country_display(self, obj):
        return "Україна" if obj.country == "Ukraine" else obj.country

    actions = (
        "publish_selected",
        "deactivate_selected",
    )


# =====================================================
# ОДИНИЦІ РОЗМІЩЕННЯ
# =====================================================

class RentalUnitAdminForm(forms.ModelForm):
    class Meta:
        model = RentalUnit
        fields = "__all__"

    def clean(self):
        cleaned_data = super().clean()
        property_obj = cleaned_data.get("property")
        if property_obj is None or property_obj.property_type not in (
            Property.PropertyType.APARTMENT,
            Property.PropertyType.HOUSE,
        ):
            return cleaned_data

        wants_published = cleaned_data.get("is_published", False)
        initial_property = self.initial.get("property")
        initial_property_id = getattr(
            initial_property,
            "pk",
            initial_property,
        )
        publication_requested = (
            wants_published
            and (
                not self.instance.pk
                or not self.initial.get("is_published", False)
                or initial_property_id != property_obj.pk
            )
        )
        if not publication_requested:
            return cleaned_data

        lock_property_rental_unit_publication(property_obj.pk)
        published_units = property_obj.rental_units.filter(is_published=True)
        if self.instance.pk and self.instance.property_id == property_obj.pk:
            published_units = published_units.exclude(pk=self.instance.pk)
        if published_units.exists():
            self.add_error(
                "is_published",
                "APARTMENT and HOUSE properties may have only one "
                "published rental unit.",
            )
        return cleaned_data


@admin.register(RentalUnit)
class RentalUnitAdmin(UkrainianAdminMixin, admin.ModelAdmin):
    form = RentalUnitAdminForm

    list_display = (
        "id",
        "title_display",
        "property_display",
        "room_type_display",
        "area_display",
        "price_display",
        "max_guests_display",
        "rooms_count_display",
        "published_display",
    )

    list_filter = (
        RentalUnitPublishedFilter,
        RentalUnitRoomTypeFilter,
    )

    search_fields = (
        "title",
        "property__title",
        "property__city",
        "property__owner__username",
    )

    autocomplete_fields = ("property",)

    filter_horizontal = ("amenities",)

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    list_select_related = ("property",)

    ordering = ("-created_at",)
    list_per_page = 25

    fieldsets = (
        (
            "Основна інформація",
            {
                "fields": (
                    "property",
                    "title",
                    "description",
                    "room_type",
                    "area",
                )
            },
        ),
        (
            "Планування та вартість",
            {
                "fields": (
                    "price_per_night",
                    "max_guests",
                    "bedrooms",
                    "beds",
                    "bathrooms",
                    "rooms_count",
                )
            },
        ),
        (
            "Зручності та публікація",
            {
                "fields": (
                    "amenities",
                    "is_published",
                )
            },
        ),
        (
            "Системна інформація",
            {
                "fields": (
                    "created_at",
                    "updated_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Одиниці розміщення"

        return super().changelist_view(
            request, extra_context=extra_context
        )

    def changeform_view(
        self, request, object_id=None, form_url="", extra_context=None
    ):
        extra_context = extra_context or {}
        extra_context["title"] = (
            "Перегляд одиниці розміщення"
            if object_id
            else "Додавання одиниці розміщення"
        )

        return super().changeform_view(
            request, object_id, form_url, extra_context
        )

    @admin.display(description="Назва")
    def title_display(self, obj):
        return obj.title


    @admin.display(description="Об'єкт нерухомості")
    def property_display(self, obj):
        return obj.property


    @admin.display(description="Тип приміщення")
    def room_type_display(self, obj):
        return obj.room_type


    @admin.display(description="Площа (м²)")
    def area_display(self, obj):
        return obj.area if obj.area is not None else "—"


    @admin.display(description="Ціна за ніч")
    def price_display(self, obj):
        return obj.price_per_night


    @admin.display(description="Максимум гостей")
    def max_guests_display(self, obj):
        return obj.max_guests


    @admin.display(description="Кількість кімнат / місць")
    def rooms_count_display(self, obj):
        return obj.rooms_count


    @admin.display(description="Опубліковано", boolean=True)
    def published_display(self, obj):
        return obj.is_published


# =====================================================
# ФОТОГРАФІЇ ОБ'ЄКТІВ
# =====================================================

@admin.register(PropertyImage)
class PropertyImageAdmin(UkrainianAdminMixin, admin.ModelAdmin):

    list_display = (
        "id",
        "image_preview",
        "property",
        "rental_unit",
        "is_main",
        "created_at",
    )

    list_filter = (
        "is_main",
        "created_at",
    )

    search_fields = (
        "property__title",
        "property__city",
        "image_key",
    )

    autocomplete_fields = (
        "property",
        "rental_unit",
    )

    readonly_fields = (
        "created_at",
        "image_preview",
    )

    fields = (
        "property",
        "rental_unit",
        "image_preview",
        "image_url",
        "image_key",
        "is_main",
        "created_at",
    )

    list_select_related = (
        "property",
        "rental_unit",
    )

    ordering = ("-created_at",)

    @admin.display(description="Попередній перегляд")
    def image_preview(self, obj):
        if not obj or not obj.image_url:
            return "—"

        return format_html(
            '<img src="{}" style="max-width:300px; '
            'max-height:200px; object-fit:contain; '
            'border-radius:6px;" />',
            obj.image_url,
        )

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Фотографії об'єктів"

        return super().changelist_view(
            request, extra_context=extra_context
        )


# =====================================================
# ПРАВИЛА ПРОЖИВАННЯ
# =====================================================

@admin.register(PropertyPolicy)
class PropertyPolicyAdmin(UkrainianAdminMixin, admin.ModelAdmin):

    list_display = (
        "property",
        "check_in_time",
        "check_out_time",
        "minimum_age",
        "pets_allowed",
        "smoking_allowed",
    )

    list_filter = (
        "pets_allowed",
        "smoking_allowed",
        "children_allowed",
    )

    search_fields = (
        "property__title",
        "property__city",
    )

    autocomplete_fields = ("property",)

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    inlines = (CheckoutInstructionInline,)

    fieldsets = (
        (
            "Час заїзду та виїзду",
            {
                "fields": (
                    "property",
                    "check_in_time",
                    "check_out_time",
                )
            },
        ),
        (
            "Вікові обмеження",
            {
                "fields": (
                    "minimum_age",
                    "children_allowed",
                    "children_min_age",
                    "children_max_age",
                )
            },
        ),
        (
            "Додаткові правила",
            {
                "fields": (
                    "pets_allowed",
                    "smoking_allowed",
                )
            },
        ),
        (
            "Системна інформація",
            {
                "fields": (
                    "created_at",
                    "updated_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Правила проживання"

        return super().changelist_view(
            request, extra_context=extra_context
        )

    def changeform_view(
        self, request, object_id=None, form_url="", extra_context=None
    ):
        extra_context = extra_context or {}
        extra_context["title"] = (
            "Перегляд правил проживання"
            if object_id
            else "Додавання правил проживання"
        )

        return super().changeform_view(
            request, object_id, form_url, extra_context
        )


# =====================================================
# КАТЕГОРІЇ
# =====================================================

@admin.register(Category)
class CategoryAdmin(UkrainianAdminMixin, admin.ModelAdmin):

    list_display = (
        "id",
        "name",
        "slug",
        "sort_order",
        "is_active",
    )

    list_filter = ("is_active",)

    search_fields = (
        "name",
        "slug",
    )

    prepopulated_fields = {
        "slug": ("name",)
    }

    list_editable = (
        "sort_order",
        "is_active",
    )

    ordering = ("sort_order", "name")

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Категорії"

        return super().changelist_view(
            request, extra_context=extra_context
        )

    def changeform_view(
        self, request, object_id=None, form_url="", extra_context=None
    ):
        extra_context = extra_context or {}
        extra_context["title"] = (
            "Перегляд категорії"
            if object_id
            else "Додавання категорії"
        )

        return super().changeform_view(
            request, object_id, form_url, extra_context
        )


# =====================================================
# ЗРУЧНОСТІ
# =====================================================

@admin.register(Amenity)
class AmenityAdmin(UkrainianAdminMixin, admin.ModelAdmin):

    list_display = (
        "id",
        "name",
    )

    search_fields = ("name",)

    ordering = ("name",)

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Зручності"

        return super().changelist_view(
            request, extra_context=extra_context
        )


# =====================================================
# КОЛЕКЦІЇ ОБ'ЄКТІВ
# =====================================================

@admin.register(PropertyCollection)
class PropertyCollectionAdmin(UkrainianAdminMixin, admin.ModelAdmin):

    list_display = (
        "id",
        "name",
        "slug",
        "sort_order",
        "is_active",
    )

    list_filter = ("is_active",)

    search_fields = (
        "name",
        "slug",
        "description",
    )

    prepopulated_fields = {
        "slug": ("name",)
    }

    filter_horizontal = ("properties",)

    list_editable = (
        "sort_order",
        "is_active",
    )

    ordering = ("sort_order", "name")

    fields = (
        "name",
        "slug",
        "description",
        "image_url",
        "sort_order",
        "is_active",
        "properties",
    )

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Колекції об'єктів"

        return super().changelist_view(
            request, extra_context=extra_context
        )

    def changeform_view(
        self, request, object_id=None, form_url="", extra_context=None
    ):
        extra_context = extra_context or {}
        extra_context["title"] = (
            "Перегляд колекції"
            if object_id
            else "Додавання колекції"
        )

        return super().changeform_view(
            request, object_id, form_url, extra_context
        )

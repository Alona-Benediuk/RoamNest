from django.contrib import admin
from django.contrib.admin.views.main import ChangeList
from .models import Favorite


class FavoriteChangeList(ChangeList):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.title = "Обране"


class FavoriteDateFilter(admin.DateFieldListFilter):
    title = "За датою додавання"


@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "user_display",
        "property_display",
        "created_at_display",
    )

    list_display_links = ("id",)

    search_fields = (
        "user__username",
        "user__first_name",
        "user__last_name",
        "user__email",
        "property__title",
        "property__city",
    )

    list_filter = (
        ("created_at", FavoriteDateFilter),
    )
    list_select_related = ("user", "property")
    readonly_fields = (
        "user_display",
        "property_display",
        "created_at_display",
    )

    fields = readonly_fields

    ordering = ("-created_at",)
    list_per_page = 25

    @admin.display(description="Користувач")
    def user_display(self, obj):
        return obj.user

    @admin.display(description="Об'єкт розміщення")
    def property_display(self, obj):
        return obj.property

    @admin.display(description="Дата додавання")
    def created_at_display(self, obj):
        return obj.created_at

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        extra_context = extra_context or {}
        extra_context["title"] = "Перегляд обраного"
        return super().changeform_view(
            request, object_id, form_url, extra_context
        )

    def get_changelist(self, request, **kwargs):
        return FavoriteChangeList
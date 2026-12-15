
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django import forms
from django.core.exceptions import ValidationError

from .admin_access import sync_admin_staff_flag
from .models import Profile


User = get_user_model()


class UserEmailValidationMixin:
    def clean_email(self):
        email = self.cleaned_data["email"].strip()
        matching_users = User.objects.filter(email__iexact=email)

        if self.instance.pk:
            matching_users = matching_users.exclude(pk=self.instance.pk)

        if matching_users.exists():
            raise ValidationError(
                "Користувач із такою електронною поштою вже існує."
            )

        return email


class AdminUserCreationForm(UserEmailValidationMixin, UserAdmin.add_form):
    email = forms.EmailField(required=True)

    class Meta(UserAdmin.add_form.Meta):
        model = User
        fields = ("username", "email")


class AdminUserChangeForm(UserEmailValidationMixin, UserAdmin.form):
    email = forms.EmailField(required=True)

    class Meta(UserAdmin.form.Meta):
        model = User
        fields = "__all__"


class ProfileInline(admin.StackedInline):
    model = Profile
    can_delete = False
    extra = 0
    max_num = 1

    fields = (
        "role",
        "phone",
        "avatar",
        "gender",
        "date_of_birth",
        "address",
        "created_at",
        "updated_at",
    )

    readonly_fields = ("created_at", "updated_at")

    verbose_name = "Профіль"
    verbose_name_plural = "Профіль"

    def get_readonly_fields(self, request, obj=None):
        fields = ["created_at", "updated_at"]

        if not request.user.is_superuser:
            fields.append("role")

        return fields


class ProfileRoleFilter(admin.SimpleListFilter):
    title = "Роль"
    parameter_name = "role"

    def lookups(self, request, model_admin):
        return Profile.Role.choices

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(profile__role=self.value())
        return queryset


class CustomUserAdmin(UserAdmin):
    inlines = (ProfileInline,)
    add_form = AdminUserCreationForm
    form = AdminUserChangeForm
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("username", "email", "password1", "password2"),
            },
        ),
    )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        profile = getattr(form.instance, "profile", None)
        if profile is not None:
            sync_admin_staff_flag(form.instance, profile.role)

    list_display = (
        "username",
        "email",
        "first_name",
        "last_name",
        "profile_role",
        "is_active",
        "is_staff",
        "date_joined",
    )

    list_filter = (
        "is_active",
        "is_staff",
        ProfileRoleFilter,
    )

    search_fields = (
        "username",
        "first_name",
        "last_name",
        "email",
    )

    ordering = ("id",)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("profile")

    @admin.display(description="Роль", ordering="profile__role")
    def profile_role(self, obj):
        try:
            return obj.profile.get_role_display()
        except Profile.DoesNotExist:
            return "—"

    def get_fieldsets(self, request, obj=None):
        if obj is None:
            return self.add_fieldsets

        if request.user.is_superuser:
            return super().get_fieldsets(request, obj)

        return (
            (None, {"fields": ("username", "password")}),
            (
                "Особисті дані",
                {"fields": ("first_name", "last_name", "email")},
            ),
            (
                "Статус акаунта",
                {"fields": ("is_active",)},
            ),
            (
                "Дати",
                {"fields": ("last_login", "date_joined")},
            ),
        )


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "role",
        "phone",
        "created_at",
    )

    list_filter = ("role",)

    search_fields = (
        "user__username",
        "user__email",
        "phone",
    )

    readonly_fields = ("created_at", "updated_at")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        sync_admin_staff_flag(obj.user, obj.role)

    def get_readonly_fields(self, request, obj=None):
        fields = ["created_at", "updated_at"]

        if not request.user.is_superuser:
            fields.append("role")

        return fields


admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)


admin.site.site_header = "RoamNest — адміністративна панель"
admin.site.site_title = "RoamNest Admin"
admin.site.index_title = "Керування платформою"

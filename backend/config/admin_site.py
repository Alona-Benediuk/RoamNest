from django.contrib.admin import AdminSite

from accounts.models import Profile


class RoamNestAdminSite(AdminSite):
    def has_permission(self, request):
        if not super().has_permission(request):
            return False

        user = request.user

        # Django superusers remain a separate, explicit break-glass role.
        if user.is_superuser:
            return True

        profile = getattr(user, "profile", None)
        return profile is not None and profile.role == Profile.Role.ADMIN

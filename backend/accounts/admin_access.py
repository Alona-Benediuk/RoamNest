from .models import Profile


def sync_admin_staff_flag(user, role):
    """Keep ordinary users' Django admin access aligned with their role."""

    if user.is_superuser:
        return

    should_be_staff = role == Profile.Role.ADMIN
    if user.is_staff != should_be_staff:
        user.is_staff = should_be_staff
        user.save(update_fields=["is_staff"])

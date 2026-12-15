from types import SimpleNamespace
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth.models import Permission, User
from django.test import RequestFactory, TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from bookings.models import Booking
from payments.models import Payment

from .models import Profile


class MissingUserProfileAPITests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="profile_missing_user",
            email="profile-missing@example.com",
            password="safe-password",
        )
        self.client = APIClient()

    def test_login_creates_missing_profile(self):
        response = self.client.post(
            reverse("login"),
            {
                "email": self.user.email,
                "password": "safe-password",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["user"]["role"], Profile.Role.USER)
        self.assertEqual(Profile.objects.filter(user=self.user).count(), 1)

    def test_me_creates_missing_profile(self):
        self.client.force_authenticate(self.user)

        response = self.client.get(reverse("me"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["role"], Profile.Role.USER)
        self.assertEqual(Profile.objects.filter(user=self.user).count(), 1)

    def test_profile_get_creates_missing_profile(self):
        self.client.force_authenticate(self.user)

        response = self.client.get(reverse("profile"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["role"], Profile.Role.USER)
        self.assertEqual(Profile.objects.filter(user=self.user).count(), 1)

    def test_profile_patch_creates_missing_profile(self):
        self.client.force_authenticate(self.user)

        response = self.client.patch(
            reverse("profile"),
            {"phone": "+380501234567"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["phone"], "+380501234567")
        self.assertEqual(response.data["role"], Profile.Role.USER)
        self.assertEqual(Profile.objects.filter(user=self.user).count(), 1)

    def test_repeated_requests_reuse_the_same_profile(self):
        self.client.force_authenticate(self.user)

        first_response = self.client.get(reverse("me"))
        second_response = self.client.get(reverse("profile"))

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(second_response.status_code, status.HTTP_200_OK)
        self.assertEqual(Profile.objects.filter(user=self.user).count(), 1)

    def test_profile_creation_does_not_change_user_permissions(self):
        self.user.is_staff = True
        self.user.is_superuser = True
        self.user.save(update_fields=["is_staff", "is_superuser"])
        self.client.force_authenticate(self.user)

        response = self.client.get(reverse("me"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_staff)
        self.assertTrue(self.user.is_superuser)
        self.assertEqual(self.user.user_permissions.count(), 0)
        self.assertEqual(
            Profile.objects.get(user=self.user).role,
            Profile.Role.USER,
        )


class AdminSiteRolePermissionTests(TestCase):
    def setUp(self):
        self.request_factory = RequestFactory()

    def make_user(self, username, role, *, is_staff):
        user = User.objects.create_user(
            username=username,
            password="safe-password",
            is_staff=is_staff,
        )
        Profile.objects.create(user=user, role=role)
        return user

    def make_request(self, user):
        request = self.request_factory.get("/admin/")
        request.user = user
        return request

    def test_user_and_owner_with_staff_flag_cannot_access_admin(self):
        for role in (Profile.Role.USER, Profile.Role.OWNER):
            with self.subTest(role=role):
                user = self.make_user(
                    f"staff_{role.lower()}",
                    role,
                    is_staff=True,
                )

                self.assertFalse(
                    admin.site.has_permission(self.make_request(user))
                )

    def test_admin_without_staff_flag_cannot_access_admin(self):
        user = self.make_user(
            "admin_without_staff",
            Profile.Role.ADMIN,
            is_staff=False,
        )

        self.assertFalse(admin.site.has_permission(self.make_request(user)))

    def test_admin_site_access_keeps_model_permissions_separate(self):
        user = self.make_user(
            "permissioned_admin",
            Profile.Role.ADMIN,
            is_staff=True,
        )
        request = self.make_request(user)
        booking_admin = admin.site._registry[Booking]
        payment_admin = admin.site._registry[Payment]

        self.assertTrue(admin.site.has_permission(request))
        self.assertFalse(booking_admin.has_view_permission(request))
        self.assertFalse(payment_admin.has_view_permission(request))

        booking_view_permission = Permission.objects.get(
            content_type__app_label="bookings",
            codename="view_booking",
        )
        user.user_permissions.add(booking_view_permission)
        # Permission checks above populate Django's per-instance permission
        # cache. Use a fresh user instance to observe the newly assigned grant.
        request.user = User.objects.get(pk=user.pk)

        self.assertTrue(booking_admin.has_view_permission(request))
        self.assertFalse(payment_admin.has_view_permission(request))

    def test_superuser_keeps_explicit_staff_access_independent_of_profile_role(self):
        user = User.objects.create_superuser(
            username="root_admin",
            email="root@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=user, role=Profile.Role.USER)

        self.assertTrue(admin.site.has_permission(self.make_request(user)))


class AdminRoleStaffSynchronizationTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username="role_admin",
            password="safe-password",
            is_staff=True,
        )
        Profile.objects.create(
            user=self.admin_user,
            role=Profile.Role.ADMIN,
        )
        self.target_user = User.objects.create_user(
            username="role_target",
            password="safe-password",
        )
        self.target_profile = Profile.objects.create(
            user=self.target_user,
            role=Profile.Role.USER,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.admin_user)

    def update_role(self, role):
        return self.client.patch(
            reverse("admin-user-update", args=[self.target_user.pk]),
            {"role": role},
            format="json",
        )

    def test_rest_role_changes_synchronize_staff_flag(self):
        response = self.update_role(Profile.Role.ADMIN)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.target_user.refresh_from_db()
        self.target_profile.refresh_from_db()
        self.assertEqual(self.target_profile.role, Profile.Role.ADMIN)
        self.assertTrue(self.target_user.is_staff)

        response = self.update_role(Profile.Role.OWNER)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.target_user.refresh_from_db()
        self.target_profile.refresh_from_db()
        self.assertEqual(self.target_profile.role, Profile.Role.OWNER)
        self.assertFalse(self.target_user.is_staff)

    def test_rest_role_change_does_not_modify_superuser_flags(self):
        target = User.objects.create_superuser(
            username="role_target_superuser",
            email="target-root@example.com",
            password="safe-password",
        )
        profile = Profile.objects.create(
            user=target,
            role=Profile.Role.ADMIN,
        )

        response = self.client.patch(
            reverse("admin-user-update", args=[target.pk]),
            {"role": Profile.Role.USER},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        target.refresh_from_db()
        profile.refresh_from_db()
        self.assertEqual(profile.role, Profile.Role.USER)
        self.assertTrue(target.is_staff)
        self.assertTrue(target.is_superuser)

    def test_profile_admin_form_synchronizes_staff_flag(self):
        profile_admin = admin.site._registry[Profile]
        request = RequestFactory().post("/admin/accounts/profile/")
        request.user = self.admin_user

        self.target_profile.role = Profile.Role.ADMIN
        profile_admin.save_model(
            request,
            self.target_profile,
            form=None,
            change=True,
        )
        self.target_user.refresh_from_db()
        self.assertTrue(self.target_user.is_staff)

        self.target_profile.role = Profile.Role.OWNER
        profile_admin.save_model(
            request,
            self.target_profile,
            form=None,
            change=True,
        )
        self.target_user.refresh_from_db()
        self.assertFalse(self.target_user.is_staff)

    def test_user_admin_profile_inline_synchronizes_staff_flag(self):
        self.target_profile.role = Profile.Role.ADMIN
        self.target_profile.save(update_fields=["role", "updated_at"])
        user_admin = admin.site._registry[User]
        request = RequestFactory().post("/admin/auth/user/")
        request.user = self.admin_user

        with patch(
            "django.contrib.auth.admin.UserAdmin.save_related"
        ):
            user_admin.save_related(
                request,
                SimpleNamespace(instance=self.target_user),
                [],
                change=True,
            )

        self.target_user.refresh_from_db()
        self.assertTrue(self.target_user.is_staff)

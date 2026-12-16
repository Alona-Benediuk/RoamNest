
from rest_framework.permissions import IsAuthenticated
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, F, Q, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404

from bookings.models import Booking
from reviews.models import Review

from .admin_access import sync_admin_staff_flag
from .models import Profile
from .serializers import ProfileSerializer

User = get_user_model()


class IsAdminUser(IsAuthenticated):
    """
    Дозволяє доступ тільки авторизованим користувачам
    із роллю ADMIN.
    """

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False

        return (
            hasattr(request.user, "profile")
            and request.user.profile.role == Profile.Role.ADMIN
        )


def serialize_admin_user(user):
    """
    Формує відповідь у форматі, сумісному з попереднім MOCK_USERS.
    """
    profile = getattr(user, "profile", None)

    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "role": profile.role if profile else None,
        "phone": profile.phone if profile else "",
        "avatar": profile.avatar if profile else "",
        "is_active": user.is_active,
    }


class AdminUserQuerySerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=Profile.Role.choices, required=False)
    is_active = serializers.ChoiceField(choices=("true", "false"), required=False)
    search = serializers.CharField(required=False, allow_blank=True)
    ordering = serializers.ChoiceField(
        choices=[
            prefix + field
            for field in ("id", "first_name", "last_name", "date_joined")
            for prefix in ("", "-")
        ],
        default="id",
    )


def admin_users_queryset():
    return User.objects.select_related("profile").annotate(
        properties_count=Count("properties", distinct=True),
        completed_bookings_count=Count(
            "bookings", filter=Q(bookings__status=Booking.Status.COMPLETED), distinct=True,
        ),
    )


def serialize_admin_user_read(user):
    data = serialize_admin_user(user)
    data["date_joined"] = user.date_joined
    if data["role"] == Profile.Role.OWNER:
        data["properties_count"] = user.properties_count
    elif data["role"] == Profile.Role.USER:
        data["completed_bookings_count"] = user.completed_bookings_count
    return data


class AdminUserListAPIView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        query = AdminUserQuerySerializer(data=request.query_params.dict())
        query.is_valid(raise_exception=True)
        params = query.validated_data
        users = admin_users_queryset()
        if "role" in params:
            users = users.filter(profile__role=params["role"])
        if "is_active" in params:
            users = users.filter(is_active=params["is_active"] == "true")
        search = params.get("search")
        if search:
            users = users.alias(full_name=Concat("first_name", Value(" "), "last_name"))
            match = Q(username__icontains=search) | Q(email__icontains=search) | Q(full_name__icontains=search)
            if search.isdecimal() and len(search) <= 19 and int(search) < 2**63:
                match |= Q(pk=int(search))
            users = users.filter(match)

        data = [serialize_admin_user_read(user) for user in users.order_by(params["ordering"], "id")]

        return Response(data, status=status.HTTP_200_OK)


class AdminUserUpdateAPIView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request, pk):
        user = get_object_or_404(admin_users_queryset(), pk=pk)
        data = serialize_admin_user_read(user)
        profile = getattr(user, "profile", None)
        if profile:
            data.update(ProfileSerializer(profile).data)
        if data["role"] == Profile.Role.USER:
            data["bookings"] = list(user.bookings.order_by("-created_at", "-id").values(
                "id", "rental_unit_id", "check_in", "check_out", "guests", "status", "total_price",
                property_id=F("rental_unit__property_id"),
                property_title=F("rental_unit__property__title"),
            ))
            data["reviews"] = list(Review.objects.filter(booking__user=user).order_by("-created_at", "-id").values(
                "id", "booking_id", "overall_rating", "comment", "status", "created_at",
            ))
        elif data["role"] == Profile.Role.OWNER:
            data["properties"] = list(user.properties.order_by("id").values(
                "id", "title", "property_type", "city", "country", "status",
            ))
        return Response(data)

    @transaction.atomic
    def patch(self, request, pk):
        if not isinstance(request.data, dict):
            return Response(
                {"detail": "Request body must be a JSON object."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not request.data:
            return Response(
                {"detail": "Provide at least one field to update."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        allowed_fields = {"role", "is_active"}
        received_fields = set(request.data.keys())

        if not received_fields.issubset(allowed_fields):
            return Response(
                {
                    "detail": (
                        "Only role and is_active can be updated."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if "role" in request.data:
            role = request.data["role"]
            allowed_roles = {
                choice[0] for choice in Profile.Role.choices
            }

            if not isinstance(role, str) or role not in allowed_roles:
                return Response(
                    {"detail": "Invalid role."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        if "is_active" in request.data:
            is_active = request.data["is_active"]

            if type(is_active) is not bool:
                return Response(
                    {"detail": "is_active must be a boolean."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Блокуємо активних адміністраторів у визначеному порядку,
        # щоб не допустити одночасного видалення останнього ADMIN.
        active_admins = list(
            User.objects
            .select_for_update()
            .filter(
                is_active=True,
                profile__role=Profile.Role.ADMIN,
            )
            .order_by("id")
        )

        try:
            user = (
                User.objects
                .select_related("profile")
                .get(pk=pk)
            )
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        profile = getattr(user, "profile", None)
        current_role = profile.role if profile else None

        new_role = request.data.get("role", current_role)
        new_is_active = request.data.get("is_active", user.is_active)

        # Забороняємо адміністратору деактивувати власний акаунт.
        if user.id == request.user.id and new_is_active is False:
            return Response(
                {"detail": "You cannot deactivate your own account."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Не дозволяємо залишити систему без активного адміністратора.
        removing_active_admin = (
            user.is_active
            and current_role == Profile.Role.ADMIN
            and (
                new_role != Profile.Role.ADMIN
                or new_is_active is False
            )
        )

        if removing_active_admin and len(active_admins) <= 1:
            return Response(
                {
                    "detail": (
                        "Cannot deactivate or demote the last active administrator."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if "role" in request.data:
            if profile is None:
                profile = Profile.objects.create(user=user)

            profile.role = new_role
            profile.save(update_fields=["role", "updated_at"])
            sync_admin_staff_flag(user, new_role)

        if "is_active" in request.data:
            user.is_active = new_is_active
            user.save(update_fields=["is_active"])

        user.refresh_from_db()
        return Response(
            serialize_admin_user(user),
            status=status.HTTP_200_OK,
        )

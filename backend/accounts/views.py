
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction

from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError

from .models import Profile
from .serializers import RegisterSerializer, ProfileSerializer
from .throttles import LoginRateThrottle, RegisterRateThrottle


EMAIL_UNIQUE_INDEX_NAME = "accounts_user_email_ci_uniq"


def _is_email_unique_violation(error):
    cause = error
    while cause is not None:
        diagnostic = getattr(cause, "diag", None)
        if getattr(diagnostic, "constraint_name", None) == EMAIL_UNIQUE_INDEX_NAME:
            return True
        cause = getattr(cause, "__cause__", None)
    return False


def get_or_create_user_profile(user):
    """Return the user's profile, creating it safely when it is missing."""
    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(pk=user.pk)
        profile, _ = Profile.objects.get_or_create(user=locked_user)

    return profile


def get_user_profile_data(user):
    profile = get_or_create_user_profile(user)

    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        **ProfileSerializer(profile).data,
    }


class ProfileAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(get_user_profile_data(request.user))

    def patch(self, request):
        user = request.user
        profile = get_or_create_user_profile(user)

        if "email" in request.data:
            return Response(
                {"email": "Changing email is not allowed."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if "role" in request.data:
            return Response(
                {"role": "Changing role is not allowed here."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        allowed_fields = {
            "first_name",
            "last_name",
            "phone",
            "avatar",
            "gender",
            "date_of_birth",
            "address",
        }

        unknown_fields = set(request.data.keys()) - allowed_fields

        if unknown_fields:
            return Response(
                {
                    "detail": "Unsupported fields.",
                    "fields": sorted(unknown_fields),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Перевіряємо ім'я та прізвище.
        user_fields = ["first_name", "last_name"]

        user_data = {}

        for field in user_fields:
            if field in request.data:
                value = request.data[field]

                if not isinstance(value, str) or not value.strip():
                    return Response(
                        {"detail": f"{field} cannot be empty."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                user_data[field] = value.strip()

        # Дані, які належать до Profile.
        profile_fields = {
            "phone",
            "avatar",
            "gender",
            "date_of_birth",
            "address",
        }

        profile_data = {
            field: request.data[field]
            for field in profile_fields
            if field in request.data
        }

        serializer = ProfileSerializer(
            profile,
            data=profile_data,
            partial=True,
        )

        serializer.is_valid(raise_exception=True)

        # Оновлюємо User та Profile в одній транзакції.
        with transaction.atomic():
            if user_data:
                for field, value in user_data.items():
                    setattr(user, field, value)

                user.save(update_fields=list(user_data.keys()))

            if profile_data:
                serializer.save()

        return Response(get_user_profile_data(user))


class RegisterAPIView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [RegisterRateThrottle]

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            user = serializer.save()
        except IntegrityError as error:
            if not _is_email_unique_violation(error):
                raise
            return Response(
                {"email": ["Користувач із такою електронною поштою вже існує."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "message": "Registration successful",
                "user": get_user_profile_data(user),
            },
            status=status.HTTP_201_CREATED,
        )


class LoginAPIView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    def post(self, request):
        email = request.data.get("email")
        password = request.data.get("password")

        if not email or not password:
            return Response(
                {"detail": "Email and password are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Find accounts by email.
        # Existing duplicate emails are handled without choosing
        # an arbitrary account.
        candidates = User.objects.filter(
            email__iexact=email.strip(),
            is_active=True,
        )

        authenticated_users = []

        for candidate in candidates:
            user = authenticate(
                request,
                username=candidate.username,
                password=password,
            )

            if user is not None:
                authenticated_users.append(user)

        if len(authenticated_users) != 1:
            return Response(
                {"detail": "Invalid email or password."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        user = authenticated_users[0]
        refresh = RefreshToken.for_user(user)

        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "user": get_user_profile_data(user),
            },
            status=status.HTTP_200_OK,
        )


class MeAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(get_user_profile_data(request.user))


class LogoutAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        refresh_token = request.data.get("refresh")

        if not refresh_token:
            return Response(
                {"detail": "Refresh token is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            token = RefreshToken(refresh_token)
            token.blacklist()
        except TokenError:
            return Response(
                {"detail": "Invalid or expired refresh token."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {"message": "Logout successful."},
            status=status.HTTP_200_OK,
        )


from datetime import date

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from rest_framework import serializers

from .models import Payment, Payout, PaymentMethod


DEFAULT_PAYMENT_METHOD_CONSTRAINT = (
    "unique_default_payment_method_per_user"
)


def is_default_payment_method_conflict(error):
    database_error = error.__cause__
    constraint_name = getattr(
        getattr(database_error, "diag", None),
        "constraint_name",
        None,
    )
    if constraint_name == DEFAULT_PAYMENT_METHOD_CONSTRAINT:
        return True

    return DEFAULT_PAYMENT_METHOD_CONSTRAINT in str(error)


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = [
            "id",
            "booking",
            "provider",
            "amount",
            "currency",
            "status",
            "order_id",
            "transaction_id",
            "failure_reason",
            "created_at",
            "updated_at",
            "paid_at",
        ]
        read_only_fields = fields


class PayoutSerializer(serializers.ModelSerializer):
    property_title = serializers.CharField(
        source="payment.booking.rental_unit.property.title",
        read_only=True,
    )
    rental_unit_title = serializers.CharField(
        source="payment.booking.rental_unit.title",
        read_only=True,
    )
    booking_id = serializers.IntegerField(
        source="payment.booking_id",
        read_only=True,
    )
    check_in = serializers.DateField(
        source="payment.booking.check_in",
        read_only=True,
    )
    check_out = serializers.DateField(
        source="payment.booking.check_out",
        read_only=True,
    )

    class Meta:
        model = Payout
        fields = [
            "id",
            "payment",
            "booking_id",
            "property_title",
            "rental_unit_title",
            "check_in",
            "check_out",
            "gross_amount",
            "commission_rate",
            "commission_amount",
            "taxes_amount",
            "net_amount",
            "status",
            "created_at",
            "scheduled_at",
            "paid_at",
        ]
        read_only_fields = fields


class PaymentMethodSerializer(serializers.ModelSerializer):
    card_number = serializers.CharField(
        write_only=True,
        min_length=13,
        max_length=19,
    )

    cvv = serializers.CharField(
        write_only=True,
        min_length=3,
        max_length=4,
    )

    class Meta:
        model = PaymentMethod
        fields = [
            "id",
            "cardholder_name",
            "brand",
            "card_number",
            "last4",
            "cvv",
            "expiry_month",
            "expiry_year",
            "status",
            "is_default",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "brand",
            "last4",
            "status",
            "is_default",
            "created_at",
        ]

    def validate_card_number(self, value):
        if not value.isdigit():
            raise serializers.ValidationError(
                "Card number must contain only digits."
            )

        return value

    def validate(self, attrs):
        month = attrs["expiry_month"]
        year = attrs["expiry_year"]

        today = date.today()

        if month < 1 or month > 12:
            raise serializers.ValidationError({
                "expiry_month": "Month must be between 1 and 12."
            })

        if year < today.year or (
            year == today.year and month < today.month
        ):
            raise serializers.ValidationError({
                "expiry_date": "Card has expired."
            })

        return attrs

    def create(self, validated_data):
        card_number = validated_data.pop("card_number")
        validated_data.pop("cvv")

        validated_data["brand"] = (
            PaymentMethod.Brand.VISA
            if card_number.startswith("4")
            else PaymentMethod.Brand.MASTERCARD
        )

        validated_data["last4"] = card_number[-4:]
        validated_data["status"] = PaymentMethod.Status.VERIFIED
        validated_data["user"] = self.context["request"].user

        user = validated_data["user"]

        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=user.pk)

            has_default = PaymentMethod.objects.filter(
                user=user,
                is_default=True,
            ).exists()

            validated_data["is_default"] = not has_default

            try:
                with transaction.atomic():
                    return PaymentMethod.objects.create(**validated_data)
            except IntegrityError as error:
                if is_default_payment_method_conflict(error):
                    raise serializers.ValidationError({
                        "detail": (
                            "A default payment method already exists. "
                            "Retry the request."
                        )
                    }) from error
                raise

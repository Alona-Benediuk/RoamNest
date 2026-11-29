
from rest_framework import serializers

from .models import Payment, Payout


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
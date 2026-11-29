
from rest_framework import serializers

from .models import Payment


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

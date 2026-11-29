
import uuid

from django.db import models
from django.db.models import Q

from decimal import Decimal


class Payment(models.Model):

    class Provider(models.TextChoices):
        MOCK = "MOCK", "Mock payment"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PAID = "PAID", "Paid"
        FAILED = "FAILED", "Failed"
        CANCELLED = "CANCELLED", "Cancelled"
        REFUNDED = "REFUNDED", "Refunded"

    booking = models.ForeignKey(
        "bookings.Booking",
        on_delete=models.PROTECT,
        related_name="payments",
    )

    provider = models.CharField(
        max_length=20,
        choices=Provider.choices,
        default=Provider.MOCK,
    )

    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
    )

    currency = models.CharField(
        max_length=3,
        default="USD",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )

    order_id = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
    )

    transaction_id = models.UUIDField(
        null=True,
        blank=True,
        unique=True,
    )

    failure_reason = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="payment_amount_positive",
            ),
            models.UniqueConstraint(
                fields=["booking"],
                condition=Q(status="PAID"),
                name="unique_successful_payment_per_booking",
            ),
        ]

    def __str__(self):
        return f"Payment #{self.id} - {self.status}"


class Payout(models.Model):

    class Status(models.TextChoices):
        EXPECTED = "EXPECTED", "Expected"
        PAID = "PAID", "Paid"
        CANCELLED = "CANCELLED", "Cancelled"

    payment = models.OneToOneField(
        Payment,
        on_delete=models.PROTECT,
        related_name="payout",
    )

    gross_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
    )

    commission_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("3.00"),
    )

    commission_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
    )

    taxes_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
    )

    net_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.EXPECTED,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Payout #{self.id} - {self.status}"

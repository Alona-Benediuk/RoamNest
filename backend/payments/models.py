
import uuid

from django.db import models
from django.db.models import Q
from django.conf import settings
from django.db import transaction
from django.core.validators import MinValueValidator, MaxValueValidator

from decimal import Decimal


class Payment(models.Model):

    class Currency(models.TextChoices):
        UAH = "UAH", "Ukrainian hryvnia"
        USD = "USD", "US dollar"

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

    payment_method = models.ForeignKey(
        "payments.PaymentMethod",
        on_delete=models.PROTECT,
        related_name="payments",
        null=True,
        blank=True,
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
        default="UAH",
        choices=Currency.choices,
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


class PaymentMethod(models.Model):

    class Brand(models.TextChoices):
        VISA = "VISA", "Visa"
        MASTERCARD = "MASTERCARD", "Mastercard"

    class Status(models.TextChoices):
        NOT_VERIFIED = "NOT_VERIFIED", "Not verified"
        VERIFIED = "VERIFIED", "Verified"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="payment_methods",
    )

    cardholder_name = models.CharField(max_length=150)

    brand = models.CharField(
        max_length=20,
        choices=Brand.choices,
    )

    last4 = models.CharField(max_length=4)

    expiry_month = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(12)],
    )

    expiry_year = models.PositiveSmallIntegerField()

    token = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NOT_VERIFIED,
    )

    is_default = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(is_default=True),
                name="unique_default_payment_method_per_user",
            ),
        ]

    def __str__(self):
        return f"{self.brand} **** {self.last4} - {self.user}"

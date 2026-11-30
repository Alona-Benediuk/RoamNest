
import uuid
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from .models import Payment, PaymentMethod, Payout
from bookings.models import Booking


def create_payout_for_payment(payment):
    """Створює виплату власнику після успішної оплати."""

    commission_rate = Decimal("3.00")
    gross_amount = payment.amount

    commission_amount = (
        gross_amount * commission_rate / Decimal("100")
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    taxes_amount = Decimal("0.00")
    net_amount = gross_amount - commission_amount - taxes_amount

    payout, created = Payout.objects.get_or_create(
        payment=payment,
        defaults={
            "gross_amount": gross_amount,
            "commission_rate": commission_rate,
            "commission_amount": commission_amount,
            "taxes_amount": taxes_amount,
            "net_amount": net_amount,
            "status": Payout.Status.PAID,
            "paid_at": timezone.now(),
        },
    )

    return payout


@transaction.atomic
def process_booking_payment(booking):
    """
    Автоматично оплачує бронювання карткою гостя.

    Викликається після того, як власник підтверджує бронювання.
    """

    today = timezone.localdate()

    # Перевіряємо, чи вже є платіж для бронювання.
    existing_payment = (
        Payment.objects
        .select_for_update()
        .filter(booking=booking)
        .order_by("-created_at")
        .first()
    )

    if existing_payment is not None:
        if existing_payment.status == Payment.Status.PAID:
            return existing_payment

        if existing_payment.status == Payment.Status.FAILED:
            booking.status = Booking.Status.CANCELLED
            booking.save(update_fields=["status", "updated_at"])
            return existing_payment

        return existing_payment

    payment_method = (
        PaymentMethod.objects
        .select_for_update()
        .filter(
            user=booking.user,
            is_default=True,
            status=PaymentMethod.Status.VERIFIED,
        )
        .first()
    )

    # Перевіряємо наявність картки та термін її дії.
    card_is_valid = (
        payment_method is not None
        and (
            payment_method.expiry_year,
            payment_method.expiry_month,
        ) >= (today.year, today.month)
    )

    if card_is_valid:
        payment = Payment.objects.create(
            booking=booking,
            payment_method=payment_method,
            amount=booking.total_price,
            status=Payment.Status.PAID,
            transaction_id=uuid.uuid4(),
            paid_at=timezone.now(),
        )

        create_payout_for_payment(payment)

        booking.status = booking.Status.CONFIRMED
        booking.save(update_fields=["status", "updated_at"])

    else:
        payment = Payment.objects.create(
            booking=booking,
            amount=booking.total_price,
            status=Payment.Status.FAILED,
            failure_reason="No valid default payment method.",
        )

        booking.status = booking.Status.CANCELLED
        booking.save(update_fields=["status", "updated_at"])

    return payment


@transaction.atomic
def refund_booking_payment(booking):
    """
    Повертає кошти за бронювання до дати заїзду.
    """

    today = timezone.localdate()

    if today >= booking.check_in:
        return False, "Refund is available only before check-in."

    payment = (
        Payment.objects
        .select_for_update()
        .filter(
            booking=booking,
            status=Payment.Status.PAID,
        )
        .first()
    )

    if payment is None:
        return True, "No paid payment to refund."

    payment.status = Payment.Status.REFUNDED
    payment.save(update_fields=["status", "updated_at"])

    payout = (
        Payout.objects
        .select_for_update()
        .filter(payment=payment)
        .first()
    )

    if payout is not None:
        payout.status = Payout.Status.CANCELLED
        payout.save(update_fields=["status"])

    return True, "Payment refunded successfully."

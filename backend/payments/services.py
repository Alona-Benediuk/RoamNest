
import uuid
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from .models import Payment, PaymentMethod, Payout
from bookings.models import Booking
from properties.models import RentalUnit


@dataclass(frozen=True)
class BookingPaymentResult:
    outcome: str
    payment: Payment | None
    message: str


def create_payout_for_payment(payment):
    """Створює виплату власнику після успішної оплати."""

    payout = (
        Payout.objects
        .select_for_update()
        .filter(payment=payment)
        .first()
    )
    if payout is not None:
        return payout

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


def lock_booking_for_payment(booking):
    """Lock the rental unit and booking in the shared capacity order."""

    booking_reference = (
        Booking.objects
        .filter(pk=booking.pk)
        .values("rental_unit_id")
        .first()
    )
    if booking_reference is None:
        raise Booking.DoesNotExist

    rental_unit = (
        RentalUnit.objects
        .select_for_update()
        .filter(pk=booking_reference["rental_unit_id"])
        .first()
    )
    if rental_unit is None:
        raise Booking.DoesNotExist

    locked_booking = (
        Booking.objects
        .select_for_update()
        .filter(pk=booking.pk)
        .first()
    )
    if locked_booking is None:
        raise Booking.DoesNotExist

    # Keep the caller's instance current; API views serialize this object.
    booking.refresh_from_db()
    return booking


@transaction.atomic
def process_booking_payment(booking):
    """
    Автоматично оплачує бронювання карткою гостя.

    Викликається після того, як власник підтверджує бронювання.
    """

    booking = lock_booking_for_payment(booking)
    today = timezone.localdate()

    # Перевіряємо, чи вже є платіж для бронювання.
    existing_payment = (
        Payment.objects
        .select_for_update()
        .filter(booking=booking)
        .order_by("-created_at")
        .first()
    )

    if booking.status == Booking.Status.CANCELLED:
        return BookingPaymentResult(
            outcome="TERMINAL",
            payment=existing_payment,
            message=(
                "A cancelled booking cannot be confirmed or paid again. "
                "Create a new booking to try again."
            ),
        )

    if existing_payment is not None:
        if existing_payment.status == Payment.Status.PAID:
            create_payout_for_payment(existing_payment)

            if booking.status != Booking.Status.CONFIRMED:
                booking.status = Booking.Status.CONFIRMED
                booking.save(update_fields=["status", "updated_at"])

            return BookingPaymentResult(
                outcome="PAID",
                payment=existing_payment,
                message="Payment was already completed; booking is confirmed.",
            )

        if existing_payment.status == Payment.Status.FAILED:
            if booking.status != Booking.Status.CANCELLED:
                booking.status = Booking.Status.CANCELLED
                booking.save(update_fields=["status", "updated_at"])

            return BookingPaymentResult(
                outcome="FAILED",
                payment=existing_payment,
                message=(
                    "Payment failed and the booking was cancelled. "
                    "Create a new booking to try again."
                ),
            )

        if existing_payment.status == Payment.Status.PENDING:
            return BookingPaymentResult(
                outcome="PENDING",
                payment=existing_payment,
                message="Payment is still pending; the booking was not confirmed.",
            )

        # A cancelled or refunded payment is terminal. Do not charge it again.
        if booking.status != Booking.Status.CANCELLED:
            booking.status = Booking.Status.CANCELLED
            booking.save(update_fields=["status", "updated_at"])

        return BookingPaymentResult(
            outcome="TERMINAL",
            payment=existing_payment,
            message=(
                "This payment can no longer be used. "
                "Create a new booking to try again."
            ),
        )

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

        return BookingPaymentResult(
            outcome="PAID",
            payment=payment,
            message="Payment completed and booking confirmed.",
        )

    else:
        payment = Payment.objects.create(
            booking=booking,
            amount=booking.total_price,
            status=Payment.Status.FAILED,
            failure_reason="No valid default payment method.",
        )

        booking.status = booking.Status.CANCELLED
        booking.save(update_fields=["status", "updated_at"])

        return BookingPaymentResult(
            outcome="FAILED",
            payment=payment,
            message=(
                "Payment failed because there is no valid default card. "
                "The booking was cancelled. Create a new booking to try again."
            ),
        )


@transaction.atomic
def refund_booking_payment(booking):
    """
    Повертає кошти за бронювання до дати заїзду.
    """

    booking = lock_booking_for_payment(booking)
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

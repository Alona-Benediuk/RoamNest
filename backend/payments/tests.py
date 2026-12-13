import uuid
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import Profile
from bookings.models import Booking
from properties.models import Property, RentalUnit

from .models import Payment, PaymentMethod, Payout
from .services import process_booking_payment


class PaymentMethodDeleteAPITests(APITestCase):
    def setUp(self):
        self.guest = User.objects.create_user(
            username="delete_card_guest",
            password="safe-password",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        self.owner = User.objects.create_user(
            username="delete_card_owner",
            password="safe-password",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)

        self.property = Property.objects.create(
            owner=self.owner,
            title="Payment method test stay",
            description="Payment method deletion test",
            property_type=Property.PropertyType.APARTMENT,
            address="1 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )
        self.rental_unit = RentalUnit.objects.create(
            property=self.property,
            title="Payment method test apartment",
            room_type="APARTMENT",
            price_per_night=Decimal("100.00"),
            max_guests=2,
            is_published=True,
        )
        check_in = timezone.localdate() + timedelta(days=10)
        self.booking = Booking.objects.create(
            user=self.guest,
            rental_unit=self.rental_unit,
            check_in=check_in,
            check_out=check_in + timedelta(days=2),
            guests=1,
            contact_name="Test Guest",
            contact_phone="+380000000000",
            contact_email="guest@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("200.00"),
            status=Booking.Status.PENDING,
        )
        self.client.force_authenticate(self.guest)

    def add_card(self, user=None, *, is_default=False):
        today = timezone.localdate()
        return PaymentMethod.objects.create(
            user=user or self.guest,
            cardholder_name="TEST GUEST",
            brand=PaymentMethod.Brand.VISA,
            last4="4242",
            expiry_month=today.month,
            expiry_year=today.year + 1,
            status=PaymentMethod.Status.VERIFIED,
            is_default=is_default,
        )

    def add_payment(self, payment_method):
        return Payment.objects.create(
            booking=self.booking,
            payment_method=payment_method,
            amount=self.booking.total_price,
            status=Payment.Status.PENDING,
        )

    def delete_card(self, payment_method):
        return self.client.delete(
            reverse("payment-method-delete", args=[payment_method.pk])
        )

    def payment_snapshot(self, payment_ids):
        return list(
            Payment.objects.filter(pk__in=payment_ids)
            .order_by("pk")
            .values(
                "pk",
                "payment_method_id",
                "booking_id",
                "amount",
                "currency",
                "status",
                "order_id",
                "transaction_id",
                "failure_reason",
                "paid_at",
            )
        )

    def test_delete_unused_card_returns_no_content(self):
        card = self.add_card()

        response = self.delete_card(card)

        self.assertEqual(response.status_code, 204)
        self.assertFalse(PaymentMethod.objects.filter(pk=card.pk).exists())
        self.assertFalse(Payment.objects.filter(payment_method=card).exists())

    def test_delete_card_used_by_one_payment_returns_conflict(self):
        card = self.add_card()
        payment = self.add_payment(card)
        before = self.payment_snapshot([payment.pk])

        response = self.delete_card(card)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.data,
            {
                "detail": (
                    "This payment method cannot be deleted because it is "
                    "used in existing payments."
                )
            },
        )
        self.assertTrue(PaymentMethod.objects.filter(pk=card.pk).exists())
        self.assertEqual(self.payment_snapshot([payment.pk]), before)

    def test_delete_card_used_by_multiple_payments_returns_conflict(self):
        card = self.add_card()
        payments = [self.add_payment(card) for _ in range(2)]
        payment_ids = [payment.pk for payment in payments]
        before = self.payment_snapshot(payment_ids)

        response = self.delete_card(card)

        self.assertEqual(response.status_code, 409)
        self.assertTrue(PaymentMethod.objects.filter(pk=card.pk).exists())
        self.assertEqual(self.payment_snapshot(payment_ids), before)

    def test_deleting_default_card_selects_newest_verified_card(self):
        default_card = self.add_card(is_default=True)
        self.add_card()
        newest_card = self.add_card()

        response = self.delete_card(default_card)

        self.assertEqual(response.status_code, 204)
        self.assertFalse(PaymentMethod.objects.filter(pk=default_card.pk).exists())
        newest_card.refresh_from_db()
        self.assertTrue(newest_card.is_default)
        self.assertEqual(
            PaymentMethod.objects.filter(
                user=self.guest,
                status=PaymentMethod.Status.VERIFIED,
                is_default=True,
            ).count(),
            1,
        )

    def test_cannot_delete_another_users_card(self):
        other_user = User.objects.create_user(username="another_card_owner")
        Profile.objects.create(user=other_user, role=Profile.Role.USER)
        card = self.add_card(user=other_user)

        response = self.delete_card(card)

        self.assertEqual(response.status_code, 404)
        self.assertTrue(PaymentMethod.objects.filter(pk=card.pk).exists())

    def test_owner_role_cannot_delete_payment_card(self):
        card = self.add_card()
        self.client.force_authenticate(self.owner)

        response = self.delete_card(card)

        self.assertEqual(response.status_code, 403)
        self.assertTrue(PaymentMethod.objects.filter(pk=card.pk).exists())


class ProcessBookingPaymentTests(TestCase):
    def setUp(self):
        self.guest = User.objects.create_user(
            username="guest",
            password="safe-password",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)

        self.owner = User.objects.create_user(
            username="owner",
            password="safe-password",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)

        self.property = Property.objects.create(
            owner=self.owner,
            title="Test stay",
            description="Test property",
            property_type=Property.PropertyType.APARTMENT,
            address="1 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )
        self.rental_unit = RentalUnit.objects.create(
            property=self.property,
            title="Test apartment",
            room_type="APARTMENT",
            price_per_night=Decimal("100.00"),
            max_guests=2,
            is_published=True,
        )
        check_in = timezone.localdate() + timedelta(days=10)
        self.booking = Booking.objects.create(
            user=self.guest,
            rental_unit=self.rental_unit,
            check_in=check_in,
            check_out=check_in + timedelta(days=2),
            guests=1,
            contact_name="Test Guest",
            contact_phone="+380000000000",
            contact_email="guest@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("200.00"),
            status=Booking.Status.PENDING,
        )

    def add_default_card(self, *, expiry_year=None, expiry_month=None):
        today = timezone.localdate()
        return PaymentMethod.objects.create(
            user=self.guest,
            cardholder_name="TEST GUEST",
            brand=PaymentMethod.Brand.VISA,
            last4="4242",
            expiry_month=expiry_month or today.month,
            expiry_year=expiry_year or today.year + 1,
            status=PaymentMethod.Status.VERIFIED,
            is_default=True,
        )

    def add_payment(self, payment_status):
        return Payment.objects.create(
            booking=self.booking,
            amount=self.booking.total_price,
            status=payment_status,
            transaction_id=(
                uuid.uuid4()
                if payment_status == Payment.Status.PAID
                else None
            ),
        )

    def test_valid_default_card_confirms_booking_once(self):
        self.add_default_card()

        result = process_booking_payment(self.booking)

        self.booking.refresh_from_db()
        self.assertEqual(result.outcome, "PAID")
        self.assertEqual(self.booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(result.payment.status, Payment.Status.PAID)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)
        self.assertTrue(Payout.objects.filter(payment=result.payment).exists())

    def test_missing_default_card_fails_and_cancels_booking(self):
        result = process_booking_payment(self.booking)

        self.booking.refresh_from_db()
        self.assertEqual(result.outcome, "FAILED")
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(result.payment.status, Payment.Status.FAILED)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)

    def test_expired_default_card_fails_and_cancels_booking(self):
        today = timezone.localdate()
        self.add_default_card(
            expiry_year=today.year - 1,
            expiry_month=today.month,
        )

        result = process_booking_payment(self.booking)

        self.booking.refresh_from_db()
        self.assertEqual(result.outcome, "FAILED")
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(result.payment.status, Payment.Status.FAILED)

    def test_existing_pending_payment_does_not_confirm_or_create_another(self):
        payment = self.add_payment(Payment.Status.PENDING)

        result = process_booking_payment(self.booking)

        self.booking.refresh_from_db()
        self.assertEqual(result.outcome, "PENDING")
        self.assertEqual(result.payment.pk, payment.pk)
        self.assertEqual(self.booking.status, Booking.Status.PENDING)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)

    def test_existing_failed_payment_cancels_without_retry(self):
        payment = self.add_payment(Payment.Status.FAILED)

        result = process_booking_payment(self.booking)

        self.booking.refresh_from_db()
        self.assertEqual(result.outcome, "FAILED")
        self.assertEqual(result.payment.pk, payment.pk)
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)

    def test_existing_paid_payment_confirms_without_duplicate(self):
        payment = self.add_payment(Payment.Status.PAID)

        result = process_booking_payment(self.booking)

        self.booking.refresh_from_db()
        self.assertEqual(result.outcome, "PAID")
        self.assertEqual(result.payment.pk, payment.pk)
        self.assertEqual(self.booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)
        self.assertEqual(Payout.objects.filter(payment=payment).count(), 1)

    def test_existing_paid_payment_reuses_existing_payout(self):
        payment = self.add_payment(Payment.Status.PAID)
        payout = Payout.objects.create(
            payment=payment,
            gross_amount=payment.amount,
            commission_rate=Decimal("3.00"),
            commission_amount=Decimal("6.00"),
            taxes_amount=Decimal("0.00"),
            net_amount=Decimal("194.00"),
            status=Payout.Status.PAID,
            paid_at=timezone.now(),
        )

        result = process_booking_payment(self.booking)

        self.booking.refresh_from_db()
        self.assertEqual(result.outcome, "PAID")
        self.assertEqual(result.payment.pk, payment.pk)
        self.assertEqual(self.booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(Payout.objects.filter(payment=payment).count(), 1)
        self.assertEqual(Payout.objects.get(payment=payment).pk, payout.pk)

    def test_existing_cancelled_payment_cancels_booking_without_retry(self):
        payment = self.add_payment(Payment.Status.CANCELLED)

        result = process_booking_payment(self.booking)

        self.booking.refresh_from_db()
        self.assertEqual(result.outcome, "TERMINAL")
        self.assertEqual(result.payment.pk, payment.pk)
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)

    def test_existing_refunded_payment_cancels_booking_without_retry(self):
        payment = self.add_payment(Payment.Status.REFUNDED)

        result = process_booking_payment(self.booking)

        self.booking.refresh_from_db()
        self.assertEqual(result.outcome, "TERMINAL")
        self.assertEqual(result.payment.pk, payment.pk)
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)

    def test_cancelled_booking_is_not_paid_or_reconfirmed(self):
        self.booking.status = Booking.Status.CANCELLED
        self.booking.save(update_fields=["status", "updated_at"])
        self.add_default_card()

        result = process_booking_payment(self.booking)

        self.booking.refresh_from_db()
        self.assertEqual(result.outcome, "TERMINAL")
        self.assertIsNone(result.payment)
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertFalse(Payment.objects.filter(booking=self.booking).exists())

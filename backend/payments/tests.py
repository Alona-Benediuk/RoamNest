import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest import skipUnless

from django.contrib.auth.models import User
from django.db import close_old_connections, connection, connections
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from accounts.models import Profile
from bookings.models import Booking
from properties.models import Property, RentalUnit

from .models import Payment, PaymentMethod, Payout
from .services import process_booking_payment


class PaymentMethodDeleteAPITests(APITestCase):
    def setUp(self):
        self.guest = User.objects.create_user(
            username="delete_card_guest",
            email="delete_card_guest@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        self.owner = User.objects.create_user(
            username="delete_card_owner",
            email="delete_card_owner@example.com",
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

    def test_first_created_card_becomes_default(self):
        today = timezone.localdate()
        response = self.client.post(
            reverse("payment-method-list-create"),
            {
                "cardholder_name": "TEST GUEST",
                "card_number": "4111111111111111",
                "cvv": "123",
                "expiry_month": today.month,
                "expiry_year": today.year + 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        card = PaymentMethod.objects.get(user=self.guest)
        self.assertTrue(card.is_default)
        self.assertEqual(
            PaymentMethod.objects.filter(
                user=self.guest,
                is_default=True,
            ).count(),
            1,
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

    def test_deleting_default_card_uses_pk_when_created_at_is_equal(self):
        default_card = self.add_card(is_default=True)
        older_remaining_card = self.add_card()
        newest_card = self.add_card()
        tied_created_at = timezone.now()
        PaymentMethod.objects.filter(
            pk__in=[older_remaining_card.pk, newest_card.pk]
        ).update(created_at=tied_created_at)

        response = self.delete_card(default_card)

        self.assertEqual(response.status_code, 204)
        older_remaining_card.refresh_from_db()
        newest_card.refresh_from_db()
        self.assertFalse(older_remaining_card.is_default)
        self.assertTrue(newest_card.is_default)
        self.assertEqual(
            PaymentMethod.objects.filter(
                user=self.guest,
                is_default=True,
            ).count(),
            1,
        )

    def test_deleting_non_default_card_preserves_current_default(self):
        default_card = self.add_card(is_default=True)
        other_card = self.add_card()

        response = self.delete_card(other_card)

        self.assertEqual(response.status_code, 204)
        default_card.refresh_from_db()
        self.assertTrue(default_card.is_default)
        self.assertFalse(PaymentMethod.objects.filter(pk=other_card.pk).exists())

    def test_set_default_rejects_foreign_and_unverified_cards_without_changes(self):
        self.add_card(is_default=True)
        foreign = self.add_card(user=self.owner)
        unverified = self.add_card()
        PaymentMethod.objects.filter(pk=unverified.pk).update(status=PaymentMethod.Status.NOT_VERIFIED)
        cards = PaymentMethod.objects.order_by("pk")
        before = list(cards.values())
        for card, code, reason in (
            (foreign, 404, "Payment method not found."),
            (unverified, 400, "Only verified cards can be set as default."),
        ):
            with self.subTest(card=card.pk):
                response = self.client.post(reverse("payment-method-set-default", args=[card.pk]))
                self.assertEqual(response.status_code, code)
                self.assertEqual(response.data["detail"], reason)
                self.assertEqual(list(cards.values()), before)

    def test_default_is_not_assigned_to_unverified_card(self):
        default_card = self.add_card(is_default=True)
        unverified_card = self.add_card()
        PaymentMethod.objects.filter(pk=unverified_card.pk).update(
            status=PaymentMethod.Status.NOT_VERIFIED
        )

        response = self.delete_card(default_card)

        self.assertEqual(response.status_code, 204)
        unverified_card.refresh_from_db()
        self.assertFalse(unverified_card.is_default)
        self.assertFalse(
            PaymentMethod.objects.filter(
                user=self.guest,
                is_default=True,
            ).exists()
        )

    def test_cannot_delete_another_users_card(self):
        other_user = User.objects.create_user(
            username="another_card_owner",
            email="another_card_owner@example.com",
        )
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


@skipUnless(
    connection.vendor == "postgresql",
    "User-row locking requires PostgreSQL.",
)
class ConcurrentPaymentMethodDefaultTests(TransactionTestCase):
    def setUp(self):
        self.guest = User.objects.create_user(
            username="parallel_guest",
            email="parallel_guest@example.com",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        self.other_guest = User.objects.create_user(
            username="parallel_other_guest",
            email="parallel_other_guest@example.com",
        )
        Profile.objects.create(
            user=self.other_guest,
            role=Profile.Role.USER,
        )

    def card_request_data(self):
        today = timezone.localdate()
        return {
            "cardholder_name": "TEST GUEST",
            "card_number": "4111111111111111",
            "cvv": "123",
            "expiry_month": today.month,
            "expiry_year": today.year + 1,
        }

    def post_concurrently(self, requests):
        barrier = Barrier(len(requests))

        def send(user, url, data):
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(user=user)
                barrier.wait(timeout=10)
                response = client.post(url, data, format="json")
                return response.status_code, response.data
            except Exception as error:
                return error
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(requests)) as executor:
            futures = [
                executor.submit(send, user, url, data)
                for user, url, data in requests
            ]
            return [future.result(timeout=20) for future in futures]

    def assert_successful_responses(self, results, expected_status):
        for result in results:
            self.assertNotIsInstance(result, Exception)
            self.assertEqual(result[0], expected_status, result)

    def add_card(self, user, *, is_default=False):
        today = timezone.localdate()
        return PaymentMethod.objects.create(
            user=user,
            cardholder_name="TEST GUEST",
            brand=PaymentMethod.Brand.VISA,
            last4="4242",
            expiry_month=today.month,
            expiry_year=today.year + 1,
            status=PaymentMethod.Status.VERIFIED,
            is_default=is_default,
        )

    def test_concurrent_first_card_creation_keeps_one_default(self):
        url = reverse("payment-method-list-create")
        requests = [
            (self.guest, url, self.card_request_data()),
            (self.guest, url, self.card_request_data()),
        ]

        results = self.post_concurrently(requests)

        self.assert_successful_responses(results, 201)
        self.assertEqual(
            PaymentMethod.objects.filter(user=self.guest).count(),
            2,
        )
        self.assertEqual(
            PaymentMethod.objects.filter(
                user=self.guest,
                is_default=True,
            ).count(),
            1,
        )

    def test_concurrent_set_default_keeps_one_default(self):
        first_card = self.add_card(self.guest, is_default=True)
        second_card = self.add_card(self.guest)
        requests = [
            (
                self.guest,
                reverse("payment-method-set-default", args=[first_card.pk]),
                {},
            ),
            (
                self.guest,
                reverse("payment-method-set-default", args=[second_card.pk]),
                {},
            ),
        ]

        results = self.post_concurrently(requests)

        self.assert_successful_responses(results, 200)
        defaults = PaymentMethod.objects.filter(
            user=self.guest,
            is_default=True,
        )
        self.assertEqual(defaults.count(), 1)
        self.assertIn(
            defaults.get().pk,
            {first_card.pk, second_card.pk},
        )

    def test_concurrent_creates_for_different_users_are_independent(self):
        url = reverse("payment-method-list-create")
        requests = [
            (self.guest, url, self.card_request_data()),
            (self.other_guest, url, self.card_request_data()),
        ]

        results = self.post_concurrently(requests)

        self.assert_successful_responses(results, 201)
        for user in (self.guest, self.other_guest):
            self.assertEqual(
                PaymentMethod.objects.filter(
                    user=user,
                    is_default=True,
                ).count(),
                1,
            )


class ProcessBookingPaymentTests(TestCase):
    def setUp(self):
        self.guest = User.objects.create_user(
            username="guest",
            email="payment_guest@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)

        self.owner = User.objects.create_user(
            username="owner",
            email="payment_owner@example.com",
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

    def test_payout_rounds_three_percent_half_up(self):
        self.add_default_card()
        # 101.50 * 3% = 3.045, which half-even would round to 3.04.
        self.booking.total_price = Decimal("101.50")
        self.booking.save(update_fields=["total_price"])
        result = process_booking_payment(self.booking)
        self.assertEqual(result.outcome, "PAID")
        payout = Payout.objects.get(payment__booking=self.booking)
        self.assertEqual(payout.gross_amount, Decimal("101.50"))
        self.assertEqual(payout.commission_rate, Decimal("3.00"))
        self.assertEqual(payout.commission_amount, Decimal("3.05"))
        self.assertEqual(payout.taxes_amount, Decimal("0.00"))
        self.assertEqual(payout.net_amount, Decimal("98.45"))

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


class BookingFinanceAccessAPITests(APITestCase):
    def setUp(self):
        self.guest = User.objects.create_user(
            username="finance_guest",
            email="finance_guest@example.com",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        self.other_guest = User.objects.create_user(
            username="finance_other_guest",
            email="finance_other_guest@example.com",
        )
        Profile.objects.create(
            user=self.other_guest,
            role=Profile.Role.USER,
        )
        self.owner = User.objects.create_user(
            username="finance_owner",
            email="finance_owner@example.com",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.other_owner = User.objects.create_user(
            username="finance_other_owner",
            email="finance_other_owner@example.com",
        )
        Profile.objects.create(
            user=self.other_owner,
            role=Profile.Role.OWNER,
        )

        self.property = self.create_property(self.owner, "Owner property")
        self.other_property = self.create_property(
            self.other_owner,
            "Other owner property",
        )
        self.unit = self.create_unit(self.property, "Owner unit")
        self.other_unit = self.create_unit(
            self.other_property,
            "Other owner unit",
        )
        self.booking = self.create_booking(self.guest, self.unit, "100.00")
        self.other_booking = self.create_booking(
            self.other_guest,
            self.other_unit,
            "900.00",
        )
        self.payment, self.payout = self.create_payment_and_payout(
            self.booking
        )
        self.other_payment, self.other_payout = (
            self.create_payment_and_payout(self.other_booking)
        )

    def create_property(self, owner, title):
        return Property.objects.create(
            owner=owner,
            title=title,
            description="Finance access test property",
            property_type=Property.PropertyType.APARTMENT,
            address="20 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )

    def create_unit(self, property_obj, title):
        return RentalUnit.objects.create(
            property=property_obj,
            title=title,
            room_type="APARTMENT",
            price_per_night=Decimal("100.00"),
            max_guests=2,
            is_published=True,
        )

    def create_booking(self, guest, unit, total_price):
        check_in = timezone.localdate() + timedelta(days=25)
        return Booking.objects.create(
            user=guest,
            rental_unit=unit,
            check_in=check_in,
            check_out=check_in + timedelta(days=1),
            guests=1,
            contact_name="Finance Test Guest",
            contact_phone="+380000000000",
            contact_email=f"{guest.username}@example.com",
            price_per_night=Decimal(total_price),
            total_price=Decimal(total_price),
            status=Booking.Status.CONFIRMED,
        )

    def create_payment_and_payout(self, booking):
        payment = Payment.objects.create(
            booking=booking,
            amount=booking.total_price,
            status=Payment.Status.PAID,
            transaction_id=uuid.uuid4(),
            paid_at=timezone.now(),
        )
        commission = (booking.total_price * Decimal("0.03")).quantize(
            Decimal("0.01")
        )
        payout = Payout.objects.create(
            payment=payment,
            gross_amount=booking.total_price,
            commission_rate=Decimal("3.00"),
            commission_amount=commission,
            taxes_amount=Decimal("0.00"),
            net_amount=booking.total_price - commission,
            status=Payout.Status.PAID,
            paid_at=timezone.now(),
        )
        return payment, payout

    def test_guest_can_view_own_payment_but_not_another_guests_payment(self):
        self.client.force_authenticate(self.guest)

        own_response = self.client.get(
            reverse("payment-detail", args=[self.payment.pk])
        )
        foreign_response = self.client.get(
            reverse("payment-detail", args=[self.other_payment.pk])
        )

        self.assertEqual(own_response.status_code, status.HTTP_200_OK)
        self.assertEqual(own_response.data["id"], self.payment.pk)
        self.assertEqual(
            foreign_response.status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertNotIn(
            str(self.other_payment.amount),
            str(foreign_response.data),
        )

    def test_owner_finance_summary_contains_only_own_properties(self):
        self.client.force_authenticate(self.owner)

        response = self.client.get(reverse("owner-finance-summary"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["total_revenue"],
            self.payout.gross_amount,
        )
        self.assertEqual(
            [item["property_title"] for item in response.data["properties"]],
            [self.property.title],
        )
        self.assertNotIn(self.other_property.title, str(response.data))
        self.assertEqual(self.payment.currency, Payment.Currency.UAH)
        self.assertEqual(response.data["currency"], Payment.Currency.UAH)

    def test_finance_summary_separates_historical_usd_payouts(self):
        self.payment.currency = Payment.Currency.USD
        self.payment.save(update_fields=["currency"])
        self.client.force_authenticate(self.owner)

        response = self.client.get(reverse("owner-finance-summary"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total_revenue"], Decimal("0.00"))
        self.assertEqual(response.data["currency"], Payment.Currency.UAH)
        self.assertEqual(response.data["historical_usd"], {
            "total_revenue": self.payout.gross_amount,
            "total_net": self.payout.net_amount,
            "currency": Payment.Currency.USD,
            "payouts_count": 1,
        })

    def test_finance_summary_does_not_mix_currencies(self):
        booking = self.create_booking(self.guest, self.unit, "200.00")
        payment, payout = self.create_payment_and_payout(booking)
        payment.currency = Payment.Currency.USD
        payment.save(update_fields=["currency"])

        self.client.force_authenticate(self.owner)
        response = self.client.get(reverse("owner-finance-summary"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["currency"], Payment.Currency.UAH)
        self.assertEqual(response.data["total_revenue"], Decimal("100.00"))
        self.assertEqual(response.data["total_net"], Decimal("97.00"))
        self.assertEqual(response.data["historical_usd"], {
            "total_revenue": Decimal("200.00"),
            "total_net": Decimal("194.00"),
            "currency": Payment.Currency.USD,
            "payouts_count": 1,
        })

    def test_finance_totals_split_expected_and_paid_and_exclude_cancelled(self):
        self.client.force_authenticate(self.owner)
        for amount, payout_status in (("200.00", Payout.Status.EXPECTED), ("500.00", Payout.Status.CANCELLED)):
            booking = self.create_booking(self.guest, self.unit, amount)
            _, payout = self.create_payment_and_payout(booking)
            Payout.objects.filter(pk=payout.pk).update(status=payout_status, paid_at=None)

        response = self.client.get(reverse("owner-finance-summary"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {
            "total_revenue": Decimal("300.00"),
            "total_commission": Decimal("9.00"),
            "total_taxes": Decimal("0.00"),
            "total_net": Decimal("291.00"),
            "expected_payouts": Decimal("194.00"),
            "paid_out": Decimal("97.00"),
            "currency": Payment.Currency.UAH,
            "historical_usd": {
                "total_revenue": Decimal("0.00"),
                "total_net": Decimal("0.00"),
                "currency": Payment.Currency.USD,
                "payouts_count": 0,
            },
            "properties": [{
                "property_id": self.property.pk,
                "property_title": self.property.title,
                "bookings_count": 2,
                "gross_revenue": Decimal("300.00"),
                "commission_amount": Decimal("9.00"),
                "total_net_amount": Decimal("291.00"),
                "expected_amount": Decimal("194.00"),
                "paid_amount": Decimal("97.00"),
            }],
        })
        history = self.client.get(reverse("owner-payout-list"))
        self.assertEqual(history.status_code, 200)
        self.assertCountEqual(
            [item["status"] for item in history.data],
            [Payout.Status.PAID, Payout.Status.EXPECTED, Payout.Status.CANCELLED],
        )

    def test_finance_summary_without_transactions_returns_zeroes(self):
        owner = User.objects.create_user(username="empty_finance", email="empty-finance@example.com")
        Profile.objects.create(user=owner, role=Profile.Role.OWNER)
        self.client.force_authenticate(owner)
        response = self.client.get(reverse("owner-finance-summary"))
        self.assertEqual(response.status_code, 200)
        for field in ("total_revenue", "total_commission", "total_taxes", "total_net", "expected_payouts", "paid_out"):
            self.assertEqual(response.data[field], Decimal("0.00"), field)
        self.assertEqual(response.data["properties"], [])

    def test_owner_payout_history_excludes_other_owners_payouts(self):
        self.client.force_authenticate(self.owner)

        response = self.client.get(reverse("owner-payout-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["id"], self.payout.pk)
        self.assertEqual(response.data[0]["payment"], self.payment.pk)
        self.assertEqual(response.data[0]["booking_id"], self.booking.pk)
        self.assertNotIn(
            self.other_booking.pk,
            [item["booking_id"] for item in response.data],
        )
        self.assertNotIn(self.other_property.title, str(response.data))

    def test_financial_endpoints_require_authentication_and_owner_role(self):
        endpoints = (
            reverse("payment-detail", args=[self.payment.pk]),
            reverse("owner-finance-summary"),
            reverse("owner-payout-list"),
        )

        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                response = self.client.get(endpoint)
                self.assertEqual(
                    response.status_code,
                    status.HTTP_401_UNAUTHORIZED,
                )

        self.client.force_authenticate(self.guest)
        for endpoint in endpoints[1:]:
            with self.subTest(endpoint=endpoint, role="USER"):
                response = self.client.get(endpoint)
                self.assertEqual(
                    response.status_code,
                    status.HTTP_403_FORBIDDEN,
                )

    def test_owner_cannot_read_guest_payment_details(self):
        self.client.force_authenticate(self.owner)

        response = self.client.get(
            reverse("payment-detail", args=[self.payment.pk])
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

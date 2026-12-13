import uuid
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Profile
from properties.models import Property, RentalUnit

from payments.models import Payment, PaymentMethod

from .models import Booking


class OwnerBookingPaymentAPITests(APITestCase):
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
        self.url = reverse(
            "owner-booking-update",
            kwargs={"pk": self.booking.pk},
        )
        self.client.force_authenticate(self.owner)

    def add_default_card(self):
        today = timezone.localdate()
        return PaymentMethod.objects.create(
            user=self.guest,
            cardholder_name="TEST GUEST",
            brand=PaymentMethod.Brand.VISA,
            last4="4242",
            expiry_month=today.month,
            expiry_year=today.year + 1,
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

    def confirm(self):
        return self.client.patch(
            self.url,
            {"status": Booking.Status.CONFIRMED},
            format="json",
        )

    def test_successful_payment_returns_confirmed_booking(self):
        self.add_default_card()

        response = self.confirm()

        self.booking.refresh_from_db()
        payment = Payment.objects.get(booking=self.booking)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], Booking.Status.CONFIRMED)
        self.assertEqual(self.booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(payment.status, Payment.Status.PAID)

    def test_missing_card_returns_conflict_with_cancelled_booking(self):
        response = self.confirm()

        self.booking.refresh_from_db()
        payment = Payment.objects.get(booking=self.booking)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data["booking"]["status"], Booking.Status.CANCELLED)
        self.assertEqual(response.data["payment_status"], Payment.Status.FAILED)
        self.assertIn("new booking", response.data["detail"])
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(payment.status, Payment.Status.FAILED)

    def test_expired_card_returns_conflict_and_cancels_booking(self):
        today = timezone.localdate()
        PaymentMethod.objects.create(
            user=self.guest,
            cardholder_name="TEST GUEST",
            brand=PaymentMethod.Brand.VISA,
            last4="4242",
            expiry_month=today.month,
            expiry_year=today.year - 1,
            status=PaymentMethod.Status.VERIFIED,
            is_default=True,
        )

        response = self.confirm()

        self.booking.refresh_from_db()
        payment = Payment.objects.get(booking=self.booking)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data["booking"]["status"], Booking.Status.CANCELLED)
        self.assertEqual(response.data["payment_status"], Payment.Status.FAILED)
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(payment.status, Payment.Status.FAILED)

    def test_existing_pending_payment_is_not_confirmed_or_charged_again(self):
        payment = self.add_payment(Payment.Status.PENDING)

        response = self.confirm()

        self.booking.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data["booking"]["status"], Booking.Status.PENDING)
        self.assertEqual(response.data["payment_status"], Payment.Status.PENDING)
        self.assertEqual(self.booking.status, Booking.Status.PENDING)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)
        self.assertEqual(Payment.objects.get(booking=self.booking).pk, payment.pk)

    def test_existing_failed_payment_returns_cancelled_without_retry(self):
        payment = self.add_payment(Payment.Status.FAILED)

        response = self.confirm()

        self.booking.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data["booking"]["status"], Booking.Status.CANCELLED)
        self.assertEqual(response.data["payment_status"], Payment.Status.FAILED)
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)
        self.assertEqual(Payment.objects.get(booking=self.booking).pk, payment.pk)

    def test_existing_paid_payment_confirms_without_duplicate(self):
        payment = self.add_payment(Payment.Status.PAID)

        response = self.confirm()

        self.booking.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], Booking.Status.CONFIRMED)
        self.assertEqual(self.booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)
        self.assertEqual(Payment.objects.get(booking=self.booking).pk, payment.pk)

    def test_cancelled_booking_cannot_be_confirmed_or_charged_again(self):
        self.booking.status = Booking.Status.CANCELLED
        self.booking.save(update_fields=["status", "updated_at"])
        payment = self.add_payment(Payment.Status.FAILED)

        response = self.confirm()

        self.booking.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["current_status"], Booking.Status.CANCELLED)
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)
        self.assertEqual(Payment.objects.get(booking=self.booking).pk, payment.pk)

import uuid
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import skipUnless

from django.contrib.auth.models import User
from django.db import close_old_connections, connection, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Profile
from properties.models import Property, RentalUnit

from payments.models import Payment, PaymentMethod

from .models import Booking
from .serializers import BookingSerializer
from .availability import maximum_simultaneous_occupancy
from .admin import BookingAdmin


class MaximumOccupancyUnitTests(SimpleTestCase):
    def test_sweep_line_clips_earlier_booking_at_request_start(self):
        bookings = [
            SimpleNamespace(
                check_in=date(2027, 1, 1),
                check_out=date(2027, 1, 4),
                guests=2,
            ),
            SimpleNamespace(
                check_in=date(2027, 1, 4),
                check_out=date(2027, 1, 6),
                guests=3,
            ),
        ]

        peak = maximum_simultaneous_occupancy(
            bookings,
            date(2027, 1, 3),
            date(2027, 1, 6),
            lambda booking: booking.guests,
        )

        self.assertEqual(peak, 3)

    def test_checkout_is_exclusive_and_checkin_is_inclusive(self):
        bookings = [
            SimpleNamespace(
                check_in=date(2027, 1, 1),
                check_out=date(2027, 1, 3),
                guests=5,
            ),
            SimpleNamespace(
                check_in=date(2027, 1, 3),
                check_out=date(2027, 1, 5),
                guests=2,
            ),
        ]

        peak = maximum_simultaneous_occupancy(
            bookings,
            date(2027, 1, 3),
            date(2027, 1, 5),
            lambda booking: booking.guests,
        )

        self.assertEqual(peak, 2)

    def test_finished_booking_does_not_reduce_later_availability(self):
        bookings = [
            SimpleNamespace(
                check_in=date(2027, 1, 1),
                check_out=date(2027, 1, 3),
                guests=4,
            ),
        ]

        peak = maximum_simultaneous_occupancy(
            bookings,
            date(2027, 1, 3),
            date(2027, 1, 5),
            lambda booking: booking.guests,
        )

        self.assertEqual(peak, 0)


class CapacityBookingAPITests(APITestCase):
    def setUp(self):
        self.guest = User.objects.create_user(
            username="capacity_guest",
            password="safe-password",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        self.property = Property.objects.create(
            owner=self.guest,
            title="Capacity test stay",
            description="Capacity test",
            property_type=Property.PropertyType.HOTEL,
            address="2 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )
        self.unit = RentalUnit.objects.create(
            property=self.property,
            title="Test capacity unit",
            room_type="ROOM",
            price_per_night=Decimal("100.00"),
            max_guests=4,
            rooms_count=2,
            is_published=True,
        )
        self.start = timezone.localdate() + timedelta(days=30)
        self.client.force_authenticate(self.guest)

    def add_booking(self, start, end, guests=1, booking_status=None):
        return Booking.objects.create(
            user=self.guest,
            rental_unit=self.unit,
            check_in=start,
            check_out=end,
            guests=guests,
            contact_name="Test Guest",
            contact_phone="+380000000000",
            contact_email="guest@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("100.00") * (end - start).days,
            status=booking_status or Booking.Status.PENDING,
        )

    def booking_payload(self, start, end, guests=1):
        return {
            "rental_unit": self.unit.pk,
            "check_in": start.isoformat(),
            "check_out": end.isoformat(),
            "guests": guests,
            "contact_name": "New Guest",
            "contact_phone": "+380000000000",
            "contact_email": "new@example.com",
        }

    def test_hotel_creation_uses_peak_not_all_overlapping_bookings(self):
        self.add_booking(self.start, self.start + timedelta(days=1))
        self.add_booking(
            self.start + timedelta(days=1),
            self.start + timedelta(days=2),
        )

        response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=2),
                self.start + timedelta(days=4),
            ),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_hostel_creation_counts_guests_active_on_each_night(self):
        self.property.property_type = Property.PropertyType.HOSTEL
        self.property.save(update_fields=["property_type"])
        self.unit.rooms_count = 4
        self.unit.save(update_fields=["rooms_count"])
        self.add_booking(
            self.start,
            self.start + timedelta(days=1),
            guests=3,
        )
        self.add_booking(
            self.start + timedelta(days=1),
            self.start + timedelta(days=2),
            guests=3,
        )

        response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=2),
                self.start + timedelta(days=4),
                guests=2,
            ),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_non_capacity_types_keep_one_booking_per_overlapping_period(self):
        self.property.property_type = Property.PropertyType.APARTMENT
        self.property.save(update_fields=["property_type"])
        self.add_booking(
            self.start,
            self.start + timedelta(days=2),
        )

        response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=1),
                self.start + timedelta(days=3),
            ),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_hotel_rejects_request_when_peak_uses_all_rooms(self):
        self.add_booking(
            self.start,
            self.start + timedelta(days=3),
        )
        self.add_booking(
            self.start,
            self.start + timedelta(days=3),
        )

        response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=1),
                self.start + timedelta(days=2),
            ),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_hostel_rejects_when_peak_beds_plus_request_exceeds_capacity(self):
        self.property.property_type = Property.PropertyType.HOSTEL
        self.property.save(update_fields=["property_type"])
        self.unit.rooms_count = 4
        self.unit.save(update_fields=["rooms_count"])
        self.add_booking(
            self.start,
            self.start + timedelta(days=2),
            guests=3,
        )

        response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=1),
                self.start + timedelta(days=3),
                guests=2,
            ),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_inactive_statuses_do_not_block_capacity_booking(self):
        for booking_status in (
            Booking.Status.CANCELLED,
            Booking.Status.REJECTED,
            Booking.Status.COMPLETED,
            Booking.Status.NO_SHOW,
        ):
            with self.subTest(booking_status=booking_status):
                self.add_booking(
                    self.start,
                    self.start + timedelta(days=2),
                    booking_status=booking_status,
                )

        response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=1),
                self.start + timedelta(days=3),
            ),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_pending_and_confirmed_bookings_both_consume_rooms(self):
        self.add_booking(
            self.start,
            self.start + timedelta(days=2),
            booking_status=Booking.Status.PENDING,
        )
        self.add_booking(
            self.start,
            self.start + timedelta(days=2),
            booking_status=Booking.Status.CONFIRMED,
        )

        response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=1),
                self.start + timedelta(days=3),
            ),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


@skipUnless(
    connection.vendor == "postgresql",
    "select_for_update concurrency requires PostgreSQL.",
)
class ConcurrentCapacityBookingTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.guest = User.objects.create_user(username="lock_guest")
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        self.property = Property.objects.create(
            owner=self.guest,
            title="Lock test stay",
            description="Lock test",
            property_type=Property.PropertyType.HOTEL,
            address="4 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )
        self.unit = RentalUnit.objects.create(
            property=self.property,
            title="One room",
            room_type="ROOM",
            price_per_night=Decimal("100.00"),
            max_guests=2,
            rooms_count=1,
            is_published=True,
        )
        self.start = timezone.localdate() + timedelta(days=50)

    def test_second_transaction_rechecks_capacity_after_unit_lock(self):
        first_has_lock = threading.Event()
        second_attempting_lock = threading.Event()
        allow_first_commit = threading.Event()

        def first_request():
            close_old_connections()
            try:
                with transaction.atomic():
                    RentalUnit.objects.select_for_update().get(pk=self.unit.pk)
                    first_has_lock.set()
                    if not allow_first_commit.wait(timeout=10):
                        raise TimeoutError("Second transaction did not start")
                    Booking.objects.create(
                        user=self.guest,
                        rental_unit_id=self.unit.pk,
                        check_in=self.start,
                        check_out=self.start + timedelta(days=2),
                        guests=1,
                        contact_name="First",
                        contact_phone="+380000000000",
                        contact_email="first@example.com",
                        price_per_night=Decimal("100.00"),
                        total_price=Decimal("200.00"),
                        status=Booking.Status.PENDING,
                    )
            finally:
                close_old_connections()

        def second_request():
            close_old_connections()
            try:
                if not first_has_lock.wait(timeout=10):
                    raise TimeoutError("First transaction did not lock unit")
                with transaction.atomic():
                    second_attempting_lock.set()
                    unit = RentalUnit.objects.select_for_update().get(
                        pk=self.unit.pk
                    )
                    return BookingSerializer.has_availability(
                        unit,
                        self.start,
                        self.start + timedelta(days=2),
                        guests=1,
                    )
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(first_request)
            second = executor.submit(second_request)
            try:
                self.assertTrue(first_has_lock.wait(timeout=10))
                self.assertTrue(second_attempting_lock.wait(timeout=10))
                allow_first_commit.set()
                available = second.result(timeout=15)
                first.result(timeout=15)
            finally:
                allow_first_commit.set()

        self.assertFalse(available)


class BookingAdminCapacityTests(TestCase):
    def setUp(self):
        guest = User.objects.create_user(username="admin_capacity_guest")
        Profile.objects.create(user=guest, role=Profile.Role.USER)
        owner = User.objects.create_user(username="admin_capacity_owner")
        Profile.objects.create(user=owner, role=Profile.Role.OWNER)
        self.property = Property.objects.create(
            owner=owner,
            title="Admin capacity stay",
            description="Admin capacity test",
            property_type=Property.PropertyType.HOTEL,
            address="6 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )
        self.unit = RentalUnit.objects.create(
            property=self.property,
            title="Admin capacity unit",
            room_type="ROOM",
            price_per_night=Decimal("100.00"),
            max_guests=2,
            rooms_count=1,
            is_published=True,
        )
        self.check_in = timezone.localdate() + timedelta(days=20)
        self.active_booking = Booking.objects.create(
            user=guest,
            rental_unit=self.unit,
            check_in=self.check_in,
            check_out=self.check_in + timedelta(days=2),
            guests=1,
            contact_name="Active Guest",
            contact_phone="+380000000000",
            contact_email="active@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("200.00"),
            status=Booking.Status.PENDING,
        )
        self.target_booking = Booking.objects.create(
            user=guest,
            rental_unit=self.unit,
            check_in=self.check_in,
            check_out=self.check_in + timedelta(days=2),
            guests=1,
            contact_name="Inactive Guest",
            contact_phone="+380000000000",
            contact_email="inactive@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("200.00"),
            status=Booking.Status.CANCELLED,
        )

    def activation_form_data(self):
        return {
            "user": self.target_booking.user_id,
            "rental_unit": self.unit.pk,
            "check_in": self.check_in.isoformat(),
            "check_out": (self.check_in + timedelta(days=2)).isoformat(),
            "guests": 1,
            "contact_name": self.target_booking.contact_name,
            "contact_phone": self.target_booking.contact_phone,
            "contact_email": self.target_booking.contact_email,
            "special_requests": "",
            "price_per_night": "100.00",
            "total_price": "200.00",
            "status": Booking.Status.PENDING,
        }

    def activation_form(self, data):
        return BookingAdmin.BookingAdminForm(
            data=data,
            instance=self.target_booking,
        )

    def test_admin_form_skips_capacity_check_when_required_field_is_missing(self):
        for missing_field in ("check_in", "check_out", "guests"):
            with self.subTest(missing_field=missing_field):
                form_data = self.activation_form_data()
                form_data.pop(missing_field)
                form = self.activation_form(form_data)

                self.assertFalse(form.is_valid())
                self.assertIn(missing_field, form.errors)

    def test_admin_form_skips_capacity_check_when_required_field_is_invalid(self):
        form_data = self.activation_form_data()
        form_data["check_out"] = "not-a-date"
        form = self.activation_form(form_data)

        self.assertFalse(form.is_valid())
        self.assertIn("check_out", form.errors)

    def test_admin_cannot_activate_booking_beyond_capacity(self):
        form_data = self.activation_form_data()

        for property_type in (
            Property.PropertyType.HOTEL,
            Property.PropertyType.HOSTEL,
            Property.PropertyType.APARTMENT,
        ):
            with self.subTest(property_type=property_type):
                self.property.property_type = property_type
                self.property.save(update_fields=["property_type"])
                with transaction.atomic():
                    form = self.activation_form(form_data)
                    self.assertFalse(form.is_valid())
                    self.assertIn("status", form.errors)

        self.target_booking.refresh_from_db()
        self.assertEqual(
            self.target_booking.status,
            Booking.Status.CANCELLED,
        )
        self.assertEqual(
            Booking.objects.filter(status=Booking.Status.PENDING).count(),
            1,
        )

    def test_admin_can_activate_booking_within_capacity(self):
        self.unit.rooms_count = 2
        self.unit.save(update_fields=["rooms_count"])
        form = self.activation_form(self.activation_form_data())

        self.assertTrue(form.is_valid(), form.errors)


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

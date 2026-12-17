import uuid
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import close_old_connections, connection, connections, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from accounts.models import Profile
from properties.models import Property, RentalUnit

from payments.models import Payment, PaymentMethod, Payout

from .models import Booking
from .serializers import BookingSerializer
from .availability import maximum_simultaneous_occupancy
from .admin import BookingAdmin
from .expiration import PENDING_BOOKING_TIMEOUT


class AdminBookingCalendarTests(APITestCase):
    def setUp(self):
        self.admin = self.create_user("admin", Profile.Role.ADMIN)
        self.owner = self.create_user("owner", Profile.Role.OWNER)
        self.guest = self.create_user("guest", Profile.Role.USER)
        self.home = Property.objects.create(owner=self.owner, title="Lake", property_type="HOTEL")
        self.unit = self.create_unit(self.home)
        self.url = reverse("admin-property-bookings", args=[self.home.pk])
        self.period = {"date_from": "2027-03-10", "date_to": "2027-03-20"}
        self.client.force_authenticate(self.admin)

    def create_user(self, name, role):
        user = User.objects.create_user(
            username=f"calendar_{name}", email=f"calendar_{name}@example.com",
            first_name="Anna", last_name="Smith",
        )
        Profile.objects.create(user=user, role=role)
        return user

    def create_unit(self, home):
        return RentalUnit.objects.create(
            property=home, title="Suite", room_type="private", price_per_night=100, max_guests=2,
        )

    def book(self, start, end, state=Booking.Status.CONFIRMED, unit=None):
        return Booking.objects.create(
            user=self.guest, rental_unit=unit or self.unit, guests=2, status=state,
            check_in=date(2027, 3, start), check_out=date(2027, 3, end),
            price_per_night=100, total_price=100 * (end - start),
        )

    def test_admin_only_and_read_only(self):
        self.assertEqual(self.client.get(self.url, self.period).status_code, 200)
        for method in ("post", "patch", "put", "delete"):
            self.assertEqual(getattr(self.client, method)(self.url).status_code, 405)
        for user, expected in ((None, 401), (self.guest, 403), (self.owner, 403)):
            with self.subTest(user=user):
                self.client.force_authenticate(user)
                self.assertEqual(self.client.get(self.url, self.period).status_code, expected)

    def test_missing_property(self):
        url = reverse("admin-property-bookings", args=[0])
        self.assertEqual(self.client.get(url, self.period).status_code, 404)

    def test_only_requested_property_regardless_of_status(self):
        other = Property.objects.create(owner=self.owner, title="Hill", property_type="HOUSE")
        self.book(11, 12, unit=self.create_unit(other))
        self.assertEqual(self.client.get(self.url, self.period).data, [])
        first = self.book(11, 12)
        second = self.book(13, 14, unit=self.create_unit(self.home))
        for state in Property.Status.values:
            with self.subTest(state=state):
                Property.objects.filter(pk=self.home.pk).update(status=state)
                response = self.client.get(self.url, self.period)
                self.assertEqual([row["id"] for row in response.data], [first.pk, second.pk])

    def test_overlap_boundaries_and_ordering(self):
        self.book(5, 10)
        self.book(20, 23)
        right = self.book(19, 21)
        inside = self.book(12, 14)
        same_start = self.book(12, 13)
        exact = self.book(10, 20)
        left = self.book(9, 11)
        spanning = self.book(8, 22)
        response = self.client.get(self.url, self.period)
        self.assertEqual(
            [row["id"] for row in response.data],
            [spanning.pk, left.pk, exact.pk, inside.pk, same_start.pk, right.pk],
        )

    def test_all_booking_statuses_and_filter(self):
        bookings = [self.book(11, 12, state) for state in Booking.Status.values]
        response = self.client.get(self.url, self.period)
        self.assertEqual([row["status"] for row in response.data], Booking.Status.values)
        for booking in bookings:
            with self.subTest(state=booking.status):
                response = self.client.get(self.url, {**self.period, "status": booking.status})
                self.assertEqual([row["id"] for row in response.data], [booking.pk])

    def test_invalid_parameters(self):
        for params in (
            {}, {"date_from": "2027-03-10"}, {"date_to": "2027-03-20"},
            {**self.period, "date_from": ""}, {**self.period, "date_from": "2027-02-29"},
            {**self.period, "date_to": "20270320"}, {**self.period, "date_from": "2027-3-1"},
            {**self.period, "date_to": "2027-03-10"}, {**self.period, "date_to": "2027-03-09"},
            {**self.period, "status": ""}, {**self.period, "status": "INVALID"},
            {**self.period, "status": ["PENDING", "CONFIRMED"]}, {**self.period, "unknown": "1"},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(self.url, params).status_code, 400)

    def test_response_fields_and_constant_query_count(self):
        booking = self.book(10, 12)
        self.book(13, 15, unit=self.create_unit(self.home))
        # Permission, property existence, bookings with guests and rental units.
        with self.assertNumQueries(3):
            response = self.client.get(self.url, self.period)
        self.assertEqual(len(response.data), 2)
        self.assertEqual(response.data[0], {
            "id": booking.pk, "property_id": self.home.pk,
            "rental_unit_id": self.unit.pk, "rental_unit_title": "Suite",
            "guest": {"id": self.guest.pk, "first_name": "Anna", "last_name": "Smith"},
            "check_in": "2027-03-10", "check_out": "2027-03-12", "guests": 2,
            "status": "CONFIRMED", "total_price": "200.00",
        })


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
            email="capacity_guest@example.com",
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

    def booking_payload(self, start, end, guests=1, rental_unit=None):
        return {
            "rental_unit": (rental_unit or self.unit).pk,
            "check_in": start.isoformat(),
            "check_out": end.isoformat(),
            "guests": guests,
            "contact_name": "New Guest",
            "contact_phone": "+380000000000",
            "contact_email": "new@example.com",
        }

    def assert_expires_at_matches(self, response, expected):
        self.assertIsInstance(response.data["expires_at"], datetime)
        self.assertEqual(response.data["expires_at"], expected)
        serialized = datetime.fromisoformat(
            response.json()["expires_at"].replace("Z", "+00:00")
        )
        self.assertLess(abs((serialized - expected).total_seconds()), 0.001)

    def assert_booking_created(self, start, end, guests=1):
        response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(start, end, guests=guests),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        booking = Booking.objects.get(pk=response.data["id"])
        self.assertEqual(booking.rental_unit_id, self.unit.pk)
        self.assertEqual(booking.check_in, start)
        self.assertEqual(booking.check_out, end)
        self.assertEqual(booking.guests, guests)
        self.assertEqual(booking.status, Booking.Status.PENDING)

    def test_creation_requires_published_property_and_unit(self):
        payload = self.booking_payload(self.start, self.start + timedelta(days=1))
        for state, published, reason in (
            (Property.Status.NEW, True, "This property is not published."),
            (Property.Status.INACTIVE, True, "This property is not published."),
            (Property.Status.PUBLISHED, False, "This rental unit is not available for booking."),
        ):
            with self.subTest(state=state, published=published):
                Property.objects.filter(pk=self.property.pk).update(status=state)
                RentalUnit.objects.filter(pk=self.unit.pk).update(is_published=published)
                response = self.client.post(reverse("booking-list"), payload, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.data["rental_unit"], [reason])
                self.assertFalse(Booking.objects.exists())

    def test_creation_requires_guest_profile(self):
        payload = self.booking_payload(self.start, self.start + timedelta(days=1))
        for role in (Profile.Role.OWNER, Profile.Role.ADMIN, None):
            with self.subTest(role=role):
                user = User.objects.create_user(username=f"create_{role}", email=f"create_{role}@example.com")
                if role:
                    Profile.objects.create(user=user, role=role)
                self.client.force_authenticate(user)
                response = self.client.post(reverse("booking-list"), payload, format="json")
                self.assertEqual(response.status_code, 403)
                reason = "Only guests can create bookings." if role else "User profile not found."
                self.assertEqual(response.data["detail"], reason)
                self.assertFalse(Booking.objects.exists())

    def test_hotel_creation_uses_peak_not_all_overlapping_bookings(self):
        middle = self.start + timedelta(days=1)
        end = self.start + timedelta(days=2)
        self.add_booking(self.start, middle)
        self.add_booking(middle, end)

        self.assert_booking_created(self.start, end)
        self.assert_booking_created(end, self.start + timedelta(days=4))

    def test_hostel_creation_counts_guests_active_on_each_night(self):
        self.property.property_type = Property.PropertyType.HOSTEL
        self.property.save(update_fields=["property_type"])
        self.unit.rooms_count = 4
        self.unit.save(update_fields=["rooms_count"])
        middle = self.start + timedelta(days=1)
        end = self.start + timedelta(days=2)
        self.add_booking(self.start, middle, guests=3)
        self.add_booking(middle, end, guests=3)

        self.assert_booking_created(self.start, end, guests=1)
        self.assert_booking_created(end, self.start + timedelta(days=4), guests=2)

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

    def test_house_allows_adjacent_but_rejects_overlapping_booking(self):
        self.property.property_type = Property.PropertyType.HOUSE
        self.property.save(update_fields=["property_type"])
        self.add_booking(
            self.start,
            self.start + timedelta(days=2),
        )

        adjacent_response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=2),
                self.start + timedelta(days=4),
            ),
            format="json",
        )
        overlap_response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=1),
                self.start + timedelta(days=3),
            ),
            format="json",
        )

        self.assertEqual(adjacent_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(overlap_response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_apartment_booking_blocks_overlaps_across_rental_units(self):
        self.property.property_type = Property.PropertyType.APARTMENT
        self.property.save(update_fields=["property_type"])
        other_unit = RentalUnit.objects.create(
            property=self.property,
            title="Second apartment representation",
            room_type="WHOLE_PROPERTY",
            price_per_night=Decimal("120.00"),
            max_guests=3,
            is_published=True,
        )
        self.add_booking(
            self.start,
            self.start + timedelta(days=2),
        )

        overlapping_response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=1),
                self.start + timedelta(days=3),
                rental_unit=other_unit,
            ),
            format="json",
        )
        adjacent_response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=2),
                self.start + timedelta(days=4),
                rental_unit=other_unit,
            ),
            format="json",
        )

        self.assertEqual(overlapping_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(adjacent_response.status_code, status.HTTP_201_CREATED)

    def test_house_booking_blocks_overlaps_across_rental_units(self):
        self.property.property_type = Property.PropertyType.HOUSE
        self.property.save(update_fields=["property_type"])
        other_unit = RentalUnit.objects.create(
            property=self.property,
            title="Second house representation",
            room_type="WHOLE_PROPERTY",
            price_per_night=Decimal("120.00"),
            max_guests=3,
            is_published=True,
        )
        self.add_booking(
            self.start,
            self.start + timedelta(days=2),
        )

        response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=1),
                self.start + timedelta(days=3),
                rental_unit=other_unit,
            ),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_deactivating_first_unit_does_not_free_its_booked_dates(self):
        owner = User.objects.create_user(
            username="apartment_unit_owner",
            email="apartment_unit_owner@example.com",
        )
        Profile.objects.create(user=owner, role=Profile.Role.OWNER)
        self.property.owner = owner
        self.property.property_type = Property.PropertyType.APARTMENT
        self.property.save(update_fields=["owner", "property_type"])
        self.unit.is_published = True
        self.unit.save(update_fields=["is_published"])
        other_unit = RentalUnit.objects.create(
            property=self.property,
            title="Replacement apartment unit",
            room_type="WHOLE_PROPERTY",
            price_per_night=Decimal("120.00"),
            max_guests=3,
            is_published=True,
        )
        self.add_booking(
            self.start,
            self.start + timedelta(days=2),
        )

        owner_client = APIClient()
        owner_client.force_authenticate(owner)
        delete_response = owner_client.delete(
            reverse("rental-unit-detail", args=[self.unit.pk])
        )
        self.assertEqual(delete_response.status_code, status.HTTP_200_OK)

        self.client.force_authenticate(self.guest)
        booking_response = self.client.post(
            reverse("booking-list"),
            self.booking_payload(
                self.start + timedelta(days=1),
                self.start + timedelta(days=3),
                rental_unit=other_unit,
            ),
            format="json",
        )

        self.assertEqual(booking_response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cancelled_and_rejected_bookings_do_not_block_other_units(self):
        self.property.property_type = Property.PropertyType.HOUSE
        self.property.save(update_fields=["property_type"])
        other_unit = RentalUnit.objects.create(
            property=self.property,
            title="Second house representation",
            room_type="WHOLE_PROPERTY",
            price_per_night=Decimal("120.00"),
            max_guests=3,
            is_published=True,
        )
        for offset, inactive_status in enumerate(
            (Booking.Status.CANCELLED, Booking.Status.REJECTED)
        ):
            with self.subTest(status=inactive_status):
                check_in = self.start + timedelta(days=offset * 4)
                check_out = check_in + timedelta(days=2)
                self.add_booking(
                    check_in,
                    check_out,
                    booking_status=inactive_status,
                )
                response = self.client.post(
                    reverse("booking-list"),
                    self.booking_payload(
                        check_in + timedelta(days=1),
                        check_out + timedelta(days=1),
                        rental_unit=other_unit,
                    ),
                    format="json",
                )
                self.assertEqual(response.status_code, status.HTTP_201_CREATED)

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
        inactive_statuses = (
            Booking.Status.CANCELLED,
            Booking.Status.REJECTED,
            Booking.Status.COMPLETED,
            Booking.Status.NO_SHOW,
        )
        for index, booking_status in enumerate(inactive_statuses):
            with self.subTest(booking_status=booking_status):
                start = self.start + timedelta(days=3 * index)
                end = start + timedelta(days=2)
                self.add_booking(start, end, booking_status=Booking.Status.CONFIRMED)
                self.add_booking(start, end, booking_status=booking_status)

                self.assert_booking_created(start + timedelta(days=1), end + timedelta(days=1))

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

    def test_pending_booking_at_47_hours_59_minutes_still_blocks(self):
        self.unit.rooms_count = 1
        self.unit.save(update_fields=["rooms_count"])
        booking = self.add_booking(
            self.start,
            self.start + timedelta(days=2),
        )
        now = timezone.now()
        Booking.objects.filter(pk=booking.pk).update(
            created_at=now - timedelta(hours=47, minutes=59)
        )

        with patch("bookings.expiration.timezone.now", return_value=now):
            response = self.client.post(
                reverse("booking-list"),
                self.booking_payload(
                    self.start + timedelta(days=1),
                    self.start + timedelta(days=3),
                ),
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_pending_booking_at_48_hour_boundary_no_longer_blocks(self):
        booking = self.add_booking(
            self.start,
            self.start + timedelta(days=2),
        )
        now = timezone.now()
        Booking.objects.filter(pk=booking.pk).update(
            created_at=now - timedelta(hours=48)
        )

        with patch("bookings.expiration.timezone.now", return_value=now):
            response = self.client.post(
                reverse("booking-list"),
                self.booking_payload(
                    self.start + timedelta(days=1),
                    self.start + timedelta(days=3),
                ),
                format="json",
            )
            expired_detail = self.client.get(
                reverse("booking-detail", args=[booking.pk])
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(expired_detail.status_code, status.HTTP_200_OK)
        self.assertTrue(expired_detail.data["is_expired"])
        self.assertEqual(
            expired_detail.data["status"],
            Booking.Status.PENDING,
        )

    def test_expired_pending_does_not_block_hotel_or_hostel_capacity(self):
        existing = self.add_booking(
            self.start,
            self.start + timedelta(days=2),
            guests=1,
        )
        now = timezone.now()
        Booking.objects.filter(pk=existing.pk).update(
            created_at=now - timedelta(hours=49)
        )

        for property_type in (
            Property.PropertyType.HOTEL,
            Property.PropertyType.HOSTEL,
        ):
            with self.subTest(property_type=property_type):
                self.property.property_type = property_type
                self.property.save(update_fields=["property_type"])
                self.unit.rooms_count = 1
                self.unit.save(update_fields=["rooms_count"])
                with patch(
                    "bookings.expiration.timezone.now",
                    return_value=now,
                ):
                    response = self.client.post(
                        reverse("booking-list"),
                        self.booking_payload(
                            self.start + timedelta(days=1),
                            self.start + timedelta(days=3),
                        ),
                        format="json",
                    )
                self.assertEqual(
                    response.status_code,
                    status.HTTP_201_CREATED,
                )
                Booking.objects.filter(pk=response.data["id"]).delete()

    def test_expired_apartment_booking_on_another_unit_does_not_block(self):
        self.property.property_type = Property.PropertyType.APARTMENT
        self.property.save(update_fields=["property_type"])
        other_unit = RentalUnit.objects.create(
            property=self.property,
            title="Second whole-property unit",
            room_type="WHOLE_PROPERTY",
            price_per_night=Decimal("100.00"),
            max_guests=4,
            is_published=True,
        )
        existing = self.add_booking(
            self.start,
            self.start + timedelta(days=2),
        )
        now = timezone.now()
        Booking.objects.filter(pk=existing.pk).update(
            created_at=now - timedelta(hours=49)
        )

        with patch("bookings.expiration.timezone.now", return_value=now):
            response = self.client.post(
                reverse("booking-list"),
                self.booking_payload(
                    self.start + timedelta(days=1),
                    self.start + timedelta(days=3),
                    rental_unit=other_unit,
                ),
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_old_confirmed_booking_still_blocks_availability(self):
        self.unit.rooms_count = 1
        self.unit.save(update_fields=["rooms_count"])
        booking = self.add_booking(
            self.start,
            self.start + timedelta(days=2),
            booking_status=Booking.Status.CONFIRMED,
        )
        Booking.objects.filter(pk=booking.pk).update(
            created_at=timezone.now() - timedelta(days=10)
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

    def test_booking_api_exposes_expiry_fields_without_changing_status(self):
        payload = self.booking_payload(
            self.start + timedelta(days=5),
            self.start + timedelta(days=7),
        )
        payload.update({"expires_at": "2000-01-01T00:00:00Z", "is_expired": True})
        response = self.client.post(
            reverse("booking-list"),
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        response_data = response.json()
        self.assertIn("expires_at", response_data)
        self.assertFalse(response_data["is_expired"])
        booking = Booking.objects.get(pk=response.data["id"])
        self.assert_expires_at_matches(
            response,
            booking.created_at + PENDING_BOOKING_TIMEOUT,
        )
        now = timezone.now()
        Booking.objects.filter(pk=booking.pk).update(
            created_at=now - timedelta(hours=49)
        )

        with patch("bookings.expiration.timezone.now", return_value=now):
            detail = self.client.get(
                reverse("booking-detail", args=[booking.pk])
            )

        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data["status"], Booking.Status.PENDING)
        self.assertTrue(detail.data["is_expired"])
        booking.refresh_from_db()
        self.assert_expires_at_matches(
            detail,
            booking.created_at + PENDING_BOOKING_TIMEOUT,
        )


class ConcurrentAPIRequestMixin:
    def run_concurrently(self, requests):
        barrier = threading.Barrier(len(requests))

        def send(user, method, url, data):
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(user=user)
                barrier.wait(timeout=10)
                if method == "PATCH":
                    response = client.patch(url, data, format="json")
                else:
                    response = client.post(url, data, format="json")
                return response.status_code
            except Exception as error:
                return error
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(requests)) as executor:
            futures = [
                executor.submit(send, user, method, url, data)
                for user, method, url, data in requests
            ]
            return [future.result(timeout=30) for future in futures]


@skipUnless(
    connection.vendor == "postgresql",
    "select_for_update concurrency requires PostgreSQL.",
)
class ConcurrentCapacityBookingTests(
    ConcurrentAPIRequestMixin,
    TransactionTestCase,
):
    def setUp(self):
        self.guest = User.objects.create_user(
            username="lock_guest",
            email="lock_guest@example.com",
        )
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

    def add_booking(self, booking_status=Booking.Status.PENDING):
        return Booking.objects.create(
            user=self.guest,
            rental_unit=self.unit,
            check_in=self.start,
            check_out=self.start + timedelta(days=2),
            guests=1,
            contact_name="Race Guest",
            contact_phone="+380000000000",
            contact_email="race@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("200.00"),
            status=booking_status,
        )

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
                connections.close_all()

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
                connections.close_all()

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

    def test_expired_confirmation_racing_new_booking_never_creates_payment(self):
        owner = User.objects.create_user(
            username="expiry_race_owner",
            email="expiry_race_owner@example.com",
        )
        Profile.objects.create(user=owner, role=Profile.Role.OWNER)
        self.property.owner = owner
        self.property.save(update_fields=["owner"])
        stale_booking = self.add_booking()
        Booking.objects.filter(pk=stale_booking.pk).update(
            created_at=timezone.now() - timedelta(hours=49)
        )

        create_request = (
            self.guest,
            "POST",
            reverse("booking-list"),
            {
                "rental_unit": self.unit.pk,
                "check_in": self.start.isoformat(),
                "check_out": (self.start + timedelta(days=2)).isoformat(),
                "guests": 1,
                "contact_name": "New Guest",
                "contact_phone": "+380000000000",
                "contact_email": "new@example.com",
            },
        )
        confirm_request = (
            owner,
            "PATCH",
            reverse("owner-booking-update", args=[stale_booking.pk]),
            {"status": Booking.Status.CONFIRMED},
        )

        create_status, confirmation_status = self.run_concurrently(
            [create_request, confirm_request]
        )

        self.assertNotIsInstance(create_status, Exception)
        self.assertNotIsInstance(confirmation_status, Exception)
        self.assertEqual(
            create_status,
            status.HTTP_201_CREATED,
        )
        self.assertEqual(
            confirmation_status,
            status.HTTP_409_CONFLICT,
        )
        stale_booking.refresh_from_db()
        self.assertEqual(stale_booking.status, Booking.Status.PENDING)
        self.assertFalse(Payment.objects.filter(booking=stale_booking).exists())

    def test_concurrent_apartment_bookings_on_distinct_units_do_not_deadlock_or_overlap(self):
        self.property.property_type = Property.PropertyType.APARTMENT
        self.property.save(update_fields=["property_type"])
        second_unit = RentalUnit.objects.create(
            property=self.property,
            title="Second apartment unit",
            room_type="WHOLE_PROPERTY",
            price_per_night=Decimal("100.00"),
            max_guests=2,
            is_published=True,
        )
        start_barrier = threading.Barrier(2)

        def send_booking(unit):
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(self.guest)
                start_barrier.wait(timeout=10)
                return client.post(
                    reverse("booking-list"),
                    {
                        "rental_unit": unit.pk,
                        "check_in": self.start.isoformat(),
                        "check_out": (self.start + timedelta(days=2)).isoformat(),
                        "guests": 1,
                        "contact_name": "Concurrent Guest",
                        "contact_phone": "+380000000000",
                        "contact_email": "concurrent@example.com",
                    },
                    format="json",
                ).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(send_booking, self.unit)
            second = executor.submit(send_booking, second_unit)
            statuses = [first.result(timeout=20), second.result(timeout=20)]

        self.assertCountEqual(
            statuses,
            [status.HTTP_201_CREATED, status.HTTP_400_BAD_REQUEST],
        )
        self.assertEqual(
            Booking.objects.filter(
                rental_unit__property=self.property,
                status__in=[Booking.Status.PENDING, Booking.Status.CONFIRMED],
                check_in__lt=self.start + timedelta(days=2),
                check_out__gt=self.start,
            ).count(),
            1,
        )


class BookingAdminCapacityTests(TestCase):
    def setUp(self):
        guest = User.objects.create_user(
            username="admin_capacity_guest",
            email="admin_capacity_guest@example.com",
        )
        Profile.objects.create(user=guest, role=Profile.Role.USER)
        owner = User.objects.create_user(
            username="admin_capacity_owner",
            email="admin_capacity_owner@example.com",
        )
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
        self.admin_user = User.objects.create_user(
            username="booking_admin",
            email="booking_admin@example.com",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )

    def booking_form_data(self):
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

    def existing_booking_form(self, data):
        return BookingAdmin.BookingAdminForm(
            data=data,
            instance=self.target_booking,
        )

    def post_admin_change(self, booking, data):
        self.client.force_login(self.admin_user)
        return self.client.post(
            reverse("admin:bookings_booking_change", args=[booking.pk]),
            {**data, "_save": "Save"},
        )

    def create_paid_payment_and_payout(self, booking):
        payment = Payment.objects.create(
            booking=booking,
            amount=booking.total_price,
            status=Payment.Status.PAID,
            transaction_id=uuid.uuid4(),
            paid_at=timezone.now(),
        )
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
        return payment, payout

    def test_admin_form_skips_capacity_check_when_required_field_is_missing(self):
        for missing_field in ("check_in", "check_out", "guests"):
            with self.subTest(missing_field=missing_field):
                form_data = self.booking_form_data()
                form_data["status"] = self.target_booking.status
                form_data.pop(missing_field)
                form = self.existing_booking_form(form_data)

                self.assertFalse(form.is_valid())
                self.assertIn(missing_field, form.errors)

    def test_admin_form_skips_capacity_check_when_required_field_is_invalid(self):
        form_data = self.booking_form_data()
        form_data["status"] = self.target_booking.status
        form_data["check_out"] = "not-a-date"
        form = self.existing_booking_form(form_data)

        self.assertFalse(form.is_valid())
        self.assertIn("check_out", form.errors)

    def test_admin_rejects_new_pending_booking_beyond_capacity(self):
        form_data = self.booking_form_data()

        for property_type in (
            Property.PropertyType.HOTEL,
            Property.PropertyType.HOSTEL,
            Property.PropertyType.APARTMENT,
        ):
            with self.subTest(property_type=property_type):
                self.property.property_type = property_type
                self.property.save(update_fields=["property_type"])
                with transaction.atomic():
                    form = BookingAdmin.BookingAdminForm(data=form_data)
                    self.assertIsNone(form.instance.pk)
                    self.assertFalse(form.is_valid())
                    expected_error = (
                        "check_in"
                        if property_type == Property.PropertyType.APARTMENT
                        else "status"
                    )
                    self.assertIn(expected_error, form.errors)

        self.target_booking.refresh_from_db()
        self.assertEqual(
            self.target_booking.status,
            Booking.Status.CANCELLED,
        )
        self.assertEqual(
            Booking.objects.filter(status=Booking.Status.PENDING).count(),
            1,
        )

    def test_admin_allows_new_pending_booking_within_capacity(self):
        self.unit.rooms_count = 2
        self.unit.save(update_fields=["rooms_count"])
        form = BookingAdmin.BookingAdminForm(
            data=self.booking_form_data()
        )

        self.assertIsNone(form.instance.pk)
        self.assertTrue(form.is_valid(), form.errors)

    def test_admin_capacity_ignores_expired_pending_booking(self):
        self.property.property_type = Property.PropertyType.APARTMENT
        self.property.save(update_fields=["property_type"])
        Booking.objects.filter(pk=self.active_booking.pk).update(
            created_at=timezone.now() - timedelta(hours=49)
        )
        form = BookingAdmin.BookingAdminForm(
            data=self.booking_form_data()
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_admin_rejects_apartment_overlap_across_rental_units(self):
        self.property.property_type = Property.PropertyType.APARTMENT
        self.property.save(update_fields=["property_type"])
        second_unit = RentalUnit.objects.create(
            property=self.property,
            title="Second admin apartment unit",
            room_type="WHOLE_PROPERTY",
            price_per_night=Decimal("100.00"),
            max_guests=2,
            is_published=True,
        )
        form_data = self.booking_form_data()
        form_data["rental_unit"] = second_unit.pk

        with transaction.atomic():
            form = BookingAdmin.BookingAdminForm(data=form_data)
            self.assertFalse(form.is_valid())
            self.assertIn("check_in", form.errors)

    def test_admin_cannot_confirm_pending_booking_without_payment(self):
        self.target_booking.status = Booking.Status.PENDING
        self.target_booking.save(update_fields=["status"])
        form_data = self.booking_form_data()
        form_data["status"] = Booking.Status.CONFIRMED
        form = self.existing_booking_form(form_data)

        self.assertFalse(form.is_valid())
        self.assertIn("status", form.errors)
        self.assertIn("owner booking API", str(form.errors["status"]))

        self.target_booking.refresh_from_db()
        self.assertEqual(self.target_booking.status, Booking.Status.PENDING)
        self.assertFalse(Payment.objects.filter(booking=self.target_booking).exists())
        self.assertFalse(
            Payout.objects.filter(payment__booking=self.target_booking).exists()
        )

    def test_admin_post_keeps_pending_booking_when_confirmation_is_blocked(self):
        self.target_booking.status = Booking.Status.PENDING
        self.target_booking.save(update_fields=["status"])
        Booking.objects.filter(pk=self.target_booking.pk).update(
            created_at=timezone.now() - timedelta(hours=49)
        )
        booking_before = Booking.objects.filter(
            pk=self.target_booking.pk
        ).values().get()
        form_data = self.booking_form_data()
        form_data["status"] = Booking.Status.CONFIRMED

        response = self.post_admin_change(self.target_booking, form_data)

        self.assertEqual(response.status_code, 200)
        self.target_booking.refresh_from_db()
        self.assertEqual(
            Booking.objects.filter(pk=self.target_booking.pk).values().get(),
            booking_before,
        )
        self.assertFalse(Payment.objects.filter(booking=self.target_booking).exists())
        self.assertFalse(
            Payout.objects.filter(payment__booking=self.target_booking).exists()
        )

    def test_admin_cannot_create_confirmed_booking_without_payment(self):
        form_data = self.booking_form_data()
        form_data["status"] = Booking.Status.CONFIRMED
        form = BookingAdmin.BookingAdminForm(data=form_data)

        self.assertFalse(form.is_valid())
        self.assertIn("status", form.errors)
        self.assertFalse(
            Booking.objects.filter(
                rental_unit=self.unit,
                status=Booking.Status.CONFIRMED,
            ).exists()
        )
        self.assertFalse(Payment.objects.exists())
        self.assertFalse(Payout.objects.exists())

    def test_admin_add_post_cannot_create_confirmed_booking(self):
        form_data = self.booking_form_data()
        form_data["status"] = Booking.Status.CONFIRMED
        self.client.force_login(self.admin_user)

        response = self.client.post(
            reverse("admin:bookings_booking_add"),
            {**form_data, "_save": "Save"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Booking.objects.filter(
                rental_unit=self.unit,
                status=Booking.Status.CONFIRMED,
            ).exists()
        )
        self.assertFalse(Payment.objects.exists())
        self.assertFalse(Payout.objects.exists())

    def test_admin_can_edit_existing_confirmed_booking_without_status_change(self):
        self.unit.rooms_count = 2
        self.unit.save(update_fields=["rooms_count"])
        self.target_booking.status = Booking.Status.CONFIRMED
        self.target_booking.save(update_fields=["status"])
        form_data = self.booking_form_data()
        form_data["status"] = Booking.Status.CONFIRMED
        form = self.existing_booking_form(form_data)

        self.assertTrue(form.is_valid(), form.errors)

    def test_admin_post_can_edit_other_field_on_confirmed_booking(self):
        self.unit.rooms_count = 2
        self.unit.save(update_fields=["rooms_count"])
        self.target_booking.status = Booking.Status.CONFIRMED
        self.target_booking.save(update_fields=["status"])
        form_data = self.booking_form_data()
        form_data["status"] = Booking.Status.CONFIRMED
        form_data["contact_name"] = "Updated contact"

        response = self.post_admin_change(self.target_booking, form_data)

        self.assertEqual(response.status_code, 302)

        self.target_booking.refresh_from_db()
        self.assertEqual(self.target_booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(self.target_booking.contact_name, "Updated contact")

    def test_admin_can_reject_pending_booking_without_payment(self):
        self.target_booking.status = Booking.Status.PENDING
        self.target_booking.save(update_fields=["status"])
        form_data = self.booking_form_data()
        form_data["status"] = Booking.Status.REJECTED
        form = self.existing_booking_form(form_data)

        self.assertTrue(form.is_valid(), form.errors)

    def test_admin_post_allows_pending_to_rejected(self):
        self.target_booking.status = Booking.Status.PENDING
        self.target_booking.save(update_fields=["status"])
        form_data = self.booking_form_data()
        form_data["status"] = Booking.Status.REJECTED

        response = self.post_admin_change(self.target_booking, form_data)

        self.assertEqual(response.status_code, 302)
        self.target_booking.refresh_from_db()
        self.assertEqual(self.target_booking.status, Booking.Status.REJECTED)

    def test_admin_cannot_change_confirmed_to_another_status(self):
        self.target_booking.status = Booking.Status.CONFIRMED
        self.target_booking.save(update_fields=["status"])
        payment, payout = self.create_paid_payment_and_payout(
            self.target_booking
        )
        booking_before = Booking.objects.filter(
            pk=self.target_booking.pk
        ).values().get()
        payment_before = Payment.objects.filter(pk=payment.pk).values().get()
        payout_before = Payout.objects.filter(pk=payout.pk).values().get()

        for new_status in (
            Booking.Status.REJECTED,
            Booking.Status.CANCELLED,
            Booking.Status.COMPLETED,
            Booking.Status.NO_SHOW,
        ):
            with self.subTest(new_status=new_status):
                form_data = self.booking_form_data()
                form_data["status"] = new_status
                response = self.post_admin_change(
                    self.target_booking,
                    form_data,
                )

                self.assertEqual(response.status_code, 200)
                self.target_booking.refresh_from_db()
                self.assertEqual(
                    Booking.objects.filter(
                        pk=self.target_booking.pk
                    ).values().get(),
                    booking_before,
                )
                self.assertEqual(
                    Payment.objects.filter(pk=payment.pk).values().get(),
                    payment_before,
                )
                self.assertEqual(
                    Payout.objects.filter(pk=payout.pk).values().get(),
                    payout_before,
                )


class OwnerBookingPaymentAPITests(APITestCase):
    def setUp(self):
        self.guest = User.objects.create_user(
            username="guest",
            email="booking_guest@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)

        self.owner = User.objects.create_user(
            username="owner",
            email="booking_owner@example.com",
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

    def prepare_confirmed_payment_and_payout(self):
        self.booking.status = Booking.Status.CONFIRMED
        self.booking.save(update_fields=["status", "updated_at"])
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
        return payment, payout

    def assert_booking_financial_records_unchanged(
        self,
        payment,
        payout,
        booking_before,
        payment_before,
        payout_before,
    ):
        self.assertEqual(
            Booking.objects.filter(pk=self.booking.pk).values().get(),
            booking_before,
        )
        self.assertEqual(
            Payment.objects.filter(pk=payment.pk).values().get(),
            payment_before,
        )
        self.assertEqual(
            Payout.objects.filter(pk=payout.pk).values().get(),
            payout_before,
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
        self.assertTrue(Payout.objects.filter(payment=payment).exists())

    def test_owner_cannot_confirm_expired_pending_booking_or_create_payment(self):
        self.add_default_card()
        now = timezone.now()
        Booking.objects.filter(pk=self.booking.pk).update(
            created_at=now - timedelta(hours=48)
        )

        with patch("bookings.expiration.timezone.now", return_value=now):
            response = self.confirm()

        self.booking.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("expired", response.data["detail"])
        self.assertEqual(response.data["booking"]["status"], Booking.Status.PENDING)
        self.assertTrue(response.data["booking"]["is_expired"])
        self.assertEqual(self.booking.status, Booking.Status.PENDING)
        self.assertFalse(Payment.objects.filter(booking=self.booking).exists())
        self.assertFalse(Payout.objects.filter(payment__booking=self.booking).exists())

    def test_owner_can_reject_expired_pending_booking(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            created_at=timezone.now() - timedelta(hours=49)
        )

        response = self.client.patch(
            self.url,
            {"status": Booking.Status.REJECTED},
            format="json",
        )

        self.booking.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.booking.status, Booking.Status.REJECTED)
        self.assertFalse(Payment.objects.filter(booking=self.booking).exists())

    def test_owner_patch_rejects_unexpected_fields_without_changes(self):
        payment, payout = self.prepare_confirmed_payment_and_payout()
        booking_before = Booking.objects.filter(
            pk=self.booking.pk
        ).values().get()
        payment_before = Payment.objects.filter(pk=payment.pk).values().get()
        payout_before = Payout.objects.filter(pk=payout.pk).values().get()

        response = self.client.patch(
            self.url,
            {
                "status": Booking.Status.CANCELLED,
                "contact_email": "changed@example.com",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assert_booking_financial_records_unchanged(
            payment,
            payout,
            booking_before,
            payment_before,
            payout_before,
        )

    def test_owner_patch_rejects_non_object_json_without_changes(self):
        payment, payout = self.prepare_confirmed_payment_and_payout()
        booking_before = Booking.objects.filter(
            pk=self.booking.pk
        ).values().get()
        payment_before = Payment.objects.filter(pk=payment.pk).values().get()
        payout_before = Payout.objects.filter(pk=payout.pk).values().get()

        response = self.client.patch(
            self.url,
            ["CANCELLED"],
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assert_booking_financial_records_unchanged(
            payment,
            payout,
            booking_before,
            payment_before,
            payout_before,
        )

    def test_owner_patch_requires_status_without_changes(self):
        payment, payout = self.prepare_confirmed_payment_and_payout()
        booking_before = Booking.objects.filter(
            pk=self.booking.pk
        ).values().get()
        payment_before = Payment.objects.filter(pk=payment.pk).values().get()
        payout_before = Payout.objects.filter(pk=payout.pk).values().get()

        response = self.client.patch(self.url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assert_booking_financial_records_unchanged(
            payment,
            payout,
            booking_before,
            payment_before,
            payout_before,
        )

    def cancel_confirmed(self, actor):
        self.client.force_authenticate(actor)
        if actor == self.owner:
            return self.client.patch(self.url, {"status": Booking.Status.CANCELLED}, format="json")
        return self.client.post(reverse("booking-cancel", args=[self.booking.pk]))

    def test_paid_cancellation_on_or_after_arrival_preserves_all_records(self):
        payment, payout = self.prepare_confirmed_payment_and_payout()
        before = (
            Booking.objects.filter(pk=self.booking.pk).values().get(),
            Payment.objects.filter(pk=payment.pk).values().get(),
            Payout.objects.filter(pk=payout.pk).values().get(),
        )
        for actor in (self.guest, self.owner):
            for offset in (0, 1):
                with self.subTest(actor=actor.username, offset=offset):
                    today = self.booking.check_in + timedelta(days=offset)
                    with patch("payments.services.timezone.localdate", return_value=today):
                        response = self.cancel_confirmed(actor)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.data["detail"], "Refund is available only before check-in.")
                    self.assert_booking_financial_records_unchanged(payment, payout, *before)

    def test_confirmed_cancellation_without_paid_payment_requires_future_arrival(self):
        self.booking.status = Booking.Status.CONFIRMED
        self.booking.save(update_fields=["status"])
        for actor in (self.guest, self.owner):
            for payment_status in (None, Payment.Status.FAILED):
                with self.subTest(actor=actor.username, payment=payment_status), transaction.atomic():
                    if payment_status:
                        self.add_payment(payment_status)
                    payments = list(Payment.objects.values())
                    before = Booking.objects.values().get()
                    arrival = self.booking.check_in
                    with patch("payments.services.timezone.localdate", return_value=arrival):
                        denied = self.cancel_confirmed(actor)
                    self.assertEqual(denied.status_code, 400)
                    self.assertEqual(denied.data["detail"], "Refund is available only before check-in.")
                    self.assertEqual(Booking.objects.values().get(), before)
                    self.assertEqual(list(Payment.objects.values()), payments)
                    self.assertFalse(Payout.objects.exists())

                    with patch("payments.services.timezone.localdate", return_value=arrival - timedelta(days=1)):
                        allowed = self.cancel_confirmed(actor)
                    self.assertEqual(allowed.status_code, 200)
                    self.assertEqual(Booking.objects.get(pk=self.booking.pk).status, Booking.Status.CANCELLED)
                    self.assertEqual(list(Payment.objects.values()), payments)
                    self.assertFalse(Payout.objects.exists())
                    transaction.set_rollback(True)

    def test_owner_transition_dates_are_inclusive(self):
        self.booking.status = Booking.Status.CONFIRMED
        self.booking.save(update_fields=["status"])
        for target, boundary, reason in (
            (Booking.Status.COMPLETED, self.booking.check_out, "Booking can be completed only after check-out."),
            (Booking.Status.NO_SHOW, self.booking.check_in, "No-show can be marked on or after check-in date."),
        ):
            with self.subTest(target=target), transaction.atomic():
                payload = {"status": target}
                with patch("bookings.views.timezone.localdate", return_value=boundary - timedelta(days=1)):
                    denied = self.client.patch(self.url, payload, format="json")
                self.assertEqual(denied.status_code, 400)
                self.assertEqual(denied.data["detail"], reason)
                self.assertEqual(Booking.objects.get(pk=self.booking.pk).status, Booking.Status.CONFIRMED)
                with patch("bookings.views.timezone.localdate", return_value=boundary):
                    allowed = self.client.patch(self.url, payload, format="json")
                self.assertEqual(allowed.status_code, 200)
                self.assertEqual(Booking.objects.get(pk=self.booking.pk).status, target)
                transaction.set_rollback(True)

    def test_guest_cancellation_refunds_payment_and_cancels_payout(self):
        self.add_default_card()
        confirmation = self.confirm()
        self.assertEqual(confirmation.status_code, status.HTTP_200_OK)
        payment = Payment.objects.get(booking=self.booking)
        payout = Payout.objects.get(payment=payment)

        self.client.force_authenticate(self.guest)
        cancellation = self.client.post(
            reverse("booking-cancel", args=[self.booking.pk])
        )

        self.assertEqual(cancellation.status_code, status.HTTP_200_OK)
        self.booking.refresh_from_db()
        payment.refresh_from_db()
        payout.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(payment.status, Payment.Status.REFUNDED)
        self.assertEqual(payout.status, Payout.Status.CANCELLED)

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


class BookingAccessAPITests(APITestCase):
    def setUp(self):
        self.guest = User.objects.create_user(
            username="access_guest",
            email="access_guest@example.com",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        self.other_guest = User.objects.create_user(
            username="access_other_guest",
            email="access_other_guest@example.com",
        )
        Profile.objects.create(
            user=self.other_guest,
            role=Profile.Role.USER,
        )
        self.owner = User.objects.create_user(
            username="access_owner",
            email="access_owner@example.com",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.other_owner = User.objects.create_user(
            username="access_other_owner",
            email="access_other_owner@example.com",
        )
        Profile.objects.create(
            user=self.other_owner,
            role=Profile.Role.OWNER,
        )
        self.admin = User.objects.create_user(
            username="access_admin",
            email="access_admin@example.com",
        )
        Profile.objects.create(user=self.admin, role=Profile.Role.ADMIN)

        self.property = self.create_property(self.owner, "Access property")
        self.other_property = self.create_property(
            self.other_owner,
            "Other owner's property",
        )
        self.unit = self.create_unit(self.property, "Access unit")
        self.other_unit = self.create_unit(
            self.other_property,
            "Other owner's unit",
        )
        self.own_booking = self.create_booking(
            self.guest,
            self.unit,
            "guest@example.com",
        )
        self.other_booking = self.create_booking(
            self.other_guest,
            self.other_unit,
            "other-guest@example.com",
        )

    def create_property(self, owner, title):
        return Property.objects.create(
            owner=owner,
            title=title,
            description="Access test property",
            property_type=Property.PropertyType.APARTMENT,
            address="10 Test Street",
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

    def create_booking(self, guest, unit, contact_email):
        check_in = timezone.localdate() + timedelta(days=20)
        return Booking.objects.create(
            user=guest,
            rental_unit=unit,
            check_in=check_in,
            check_out=check_in + timedelta(days=2),
            guests=1,
            contact_name="Access Test Guest",
            contact_phone="+380000000000",
            contact_email=contact_email,
            price_per_night=Decimal("100.00"),
            total_price=Decimal("200.00"),
            status=Booking.Status.PENDING,
        )

    def add_paid_payment_and_payout(self, booking):
        payment = Payment.objects.create(
            booking=booking,
            amount=booking.total_price,
            status=Payment.Status.PAID,
            transaction_id=uuid.uuid4(),
            paid_at=timezone.now(),
        )
        payout = Payout.objects.create(
            payment=payment,
            gross_amount=booking.total_price,
            commission_rate=Decimal("3.00"),
            commission_amount=Decimal("6.00"),
            taxes_amount=Decimal("0.00"),
            net_amount=Decimal("194.00"),
            status=Payout.Status.PAID,
            paid_at=timezone.now(),
        )
        return payment, payout

    def test_guest_booking_list_contains_only_own_bookings(self):
        self.client.force_authenticate(self.guest)

        response = self.client.get(reverse("booking-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [item["id"] for item in response.data],
            [self.own_booking.pk],
        )

    def test_guest_can_view_own_booking(self):
        self.client.force_authenticate(self.guest)

        response = self.client.get(
            reverse("booking-detail", args=[self.own_booking.pk])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], self.own_booking.pk)
        self.assertEqual(response.data["contact_email"], "guest@example.com")

    def test_guest_can_cancel_expired_pending_booking(self):
        Booking.objects.filter(pk=self.own_booking.pk).update(
            created_at=timezone.now() - timedelta(hours=49)
        )
        self.client.force_authenticate(self.guest)

        response = self.client.post(
            reverse("booking-cancel", args=[self.own_booking.pk])
        )

        self.own_booking.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.own_booking.status, Booking.Status.CANCELLED)

    def test_guest_cannot_view_another_guests_booking(self):
        self.client.force_authenticate(self.guest)

        response = self.client.get(
            reverse("booking-detail", args=[self.other_booking.pk])
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertNotIn("other-guest@example.com", str(response.data))

    def test_guest_cannot_cancel_another_guests_booking_without_changes(self):
        payment, payout = self.add_paid_payment_and_payout(self.other_booking)
        booking_before = Booking.objects.filter(
            pk=self.other_booking.pk
        ).values().get()
        payment_before = Payment.objects.filter(pk=payment.pk).values().get()
        payout_before = Payout.objects.filter(pk=payout.pk).values().get()
        self.client.force_authenticate(self.guest)

        response = self.client.post(
            reverse("booking-cancel", args=[self.other_booking.pk])
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            Booking.objects.filter(pk=self.other_booking.pk).values().get(),
            booking_before,
        )
        self.assertEqual(
            Payment.objects.filter(pk=payment.pk).values().get(),
            payment_before,
        )
        self.assertEqual(
            Payout.objects.filter(pk=payout.pk).values().get(),
            payout_before,
        )

    def test_owner_and_admin_cannot_cancel_their_own_bookings(self):
        for user in (self.owner, self.admin):
            with self.subTest(role=user.profile.role):
                booking = self.create_booking(
                    user,
                    self.unit,
                    f"{user.username}@example.com",
                )
                booking.status = Booking.Status.CONFIRMED
                booking.save(update_fields=["status", "updated_at"])
                payment, payout = self.add_paid_payment_and_payout(booking)
                booking_before = Booking.objects.filter(
                    pk=booking.pk
                ).values().get()
                payment_before = Payment.objects.filter(
                    pk=payment.pk
                ).values().get()
                payout_before = Payout.objects.filter(
                    pk=payout.pk
                ).values().get()
                self.client.force_authenticate(user)

                response = self.client.post(
                    reverse("booking-cancel", args=[booking.pk])
                )

                self.assertEqual(
                    response.status_code,
                    status.HTTP_403_FORBIDDEN,
                )
                self.assertEqual(
                    Booking.objects.filter(pk=booking.pk).values().get(),
                    booking_before,
                )
                self.assertEqual(
                    Payment.objects.filter(pk=payment.pk).values().get(),
                    payment_before,
                )
                self.assertEqual(
                    Payout.objects.filter(pk=payout.pk).values().get(),
                    payout_before,
                )

    def test_guest_patch_to_booking_detail_is_not_allowed(self):
        booking_before = Booking.objects.filter(
            pk=self.own_booking.pk
        ).values().get()
        self.client.force_authenticate(self.guest)

        response = self.client.patch(
            reverse("booking-detail", args=[self.own_booking.pk]),
            {"status": Booking.Status.CANCELLED},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertEqual(
            Booking.objects.filter(pk=self.own_booking.pk).values().get(),
            booking_before,
        )

    def test_owner_booking_list_excludes_other_owners_and_their_contacts(self):
        self.client.force_authenticate(self.owner)

        response = self.client.get(reverse("owner-booking-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [item["id"] for item in response.data],
            [self.own_booking.pk],
        )
        self.assertEqual(
            response.data[0]["contact_email"],
            "guest@example.com",
        )
        self.assertNotIn("other-guest@example.com", str(response.data))

    def test_owner_cannot_update_another_owners_booking(self):
        booking_before = Booking.objects.filter(
            pk=self.other_booking.pk
        ).values().get()
        self.client.force_authenticate(self.owner)

        for requested_status in (
            Booking.Status.CONFIRMED,
            Booking.Status.REJECTED,
        ):
            with self.subTest(requested_status=requested_status):
                response = self.client.patch(
                    reverse(
                        "owner-booking-update",
                        args=[self.other_booking.pk],
                    ),
                    {
                        "status": requested_status,
                        "contact_email": "changed@example.com",
                    },
                    format="json",
                )

                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(
                    Booking.objects.filter(
                        pk=self.other_booking.pk
                    ).values().get(),
                    booking_before,
                )
        self.assertFalse(
            Payment.objects.filter(booking=self.other_booking).exists()
        )
        self.assertFalse(
            Payout.objects.filter(
                payment__booking=self.other_booking
            ).exists()
        )


@skipUnless(
    connection.vendor == "postgresql",
    "Booking payment concurrency requires PostgreSQL.",
)
class ConcurrentBookingPaymentAPITests(
    ConcurrentAPIRequestMixin,
    TransactionTestCase,
):
    def setUp(self):
        self.guest = User.objects.create_user(
            username="concurrent_pay_guest",
            email="concurrent_pay_guest@example.com",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        self.owner = User.objects.create_user(
            username="concurrent_pay_owner",
            email="concurrent_pay_owner@example.com",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.property = Property.objects.create(
            owner=self.owner,
            title="Concurrent payment stay",
            description="Concurrent payment test",
            property_type=Property.PropertyType.APARTMENT,
            address="9 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )
        self.unit = RentalUnit.objects.create(
            property=self.property,
            title="Concurrent payment unit",
            room_type="APARTMENT",
            price_per_night=Decimal("100.00"),
            max_guests=2,
            is_published=True,
        )
        check_in = timezone.localdate() + timedelta(days=30)
        self.booking = Booking.objects.create(
            user=self.guest,
            rental_unit=self.unit,
            check_in=check_in,
            check_out=check_in + timedelta(days=2),
            guests=1,
            contact_name="Concurrent Guest",
            contact_phone="+380000000000",
            contact_email="concurrent@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("200.00"),
            status=Booking.Status.PENDING,
        )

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

    def add_paid_payment_and_payout(self):
        payment = Payment.objects.create(
            booking=self.booking,
            amount=self.booking.total_price,
            status=Payment.Status.PAID,
            transaction_id=uuid.uuid4(),
            paid_at=timezone.now(),
        )
        payout = Payout.objects.create(
            payment=payment,
            gross_amount=self.booking.total_price,
            commission_rate=Decimal("3.00"),
            commission_amount=Decimal("6.00"),
            taxes_amount=Decimal("0.00"),
            net_amount=Decimal("194.00"),
            status=Payout.Status.PAID,
            paid_at=timezone.now(),
        )
        self.booking.status = Booking.Status.CONFIRMED
        self.booking.save(update_fields=["status", "updated_at"])
        return payment, payout

    def confirm_request(self):
        return (
            self.owner,
            "PATCH",
            reverse("owner-booking-update", args=[self.booking.pk]),
            {"status": Booking.Status.CONFIRMED},
        )

    def cancel_request(self):
        return (
            self.guest,
            "POST",
            reverse("booking-cancel", args=[self.booking.pk]),
            {},
        )

    def assert_no_worker_errors(self, results):
        for result in results:
            self.assertNotIsInstance(result, Exception)

    def test_concurrent_confirmations_create_one_payment_and_payout(self):
        self.add_default_card()

        results = self.run_concurrently(
            [self.confirm_request(), self.confirm_request()]
        )

        self.assert_no_worker_errors(results)
        self.assertCountEqual(
            results,
            [status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST],
        )
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CONFIRMED)
        payments = Payment.objects.filter(booking=self.booking)
        self.assertEqual(payments.count(), 1)
        payment = payments.get()
        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertEqual(Payout.objects.filter(payment=payment).count(), 1)
        self.assertEqual(
            Payout.objects.get(payment=payment).status,
            Payout.Status.PAID,
        )

    def test_concurrent_cancellations_refund_once_and_cancel_payout(self):
        payment, payout = self.add_paid_payment_and_payout()

        results = self.run_concurrently(
            [self.cancel_request(), self.cancel_request()]
        )

        self.assert_no_worker_errors(results)
        self.assertCountEqual(
            results,
            [status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST],
        )
        self.booking.refresh_from_db()
        payment.refresh_from_db()
        payout.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(payment.status, Payment.Status.REFUNDED)
        self.assertEqual(payout.status, Payout.Status.CANCELLED)
        self.assertEqual(Payment.objects.filter(booking=self.booking).count(), 1)
        self.assertEqual(Payout.objects.filter(payment=payment).count(), 1)

    def test_concurrent_confirmation_and_cancellation_end_consistently(self):
        self.add_default_card()

        results = self.run_concurrently(
            [self.confirm_request(), self.cancel_request()]
        )

        self.assert_no_worker_errors(results)
        self.assertTrue(all(code in {200, 400} for code in results), results)
        self.booking.refresh_from_db()
        payments = list(Payment.objects.filter(booking=self.booking))
        payouts = list(Payout.objects.filter(payment__booking=self.booking))

        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        if not payments:
            # Cancellation acquired the locks first; confirmation was rejected.
            self.assertEqual(payouts, [])
        else:
            # Confirmation acquired the locks first; cancellation refunded it.
            self.assertEqual(len(payments), 1)
            self.assertEqual(payments[0].status, Payment.Status.REFUNDED)
            self.assertEqual(len(payouts), 1)
            self.assertEqual(payouts[0].status, Payout.Status.CANCELLED)

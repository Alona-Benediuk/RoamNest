from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Profile
from bookings.models import Booking
from properties.models import Property, RentalUnit


class CapacityAvailabilitySearchAPITests(APITestCase):
    def setUp(self):
        owner = User.objects.create_user(
            username="search_owner",
            password="safe-password",
        )
        Profile.objects.create(user=owner, role=Profile.Role.OWNER)
        guest = User.objects.create_user(
            username="search_guest",
            password="safe-password",
        )
        Profile.objects.create(user=guest, role=Profile.Role.USER)
        self.guest = guest
        self.property = Property.objects.create(
            owner=owner,
            title="Search capacity stay",
            description="Search capacity test",
            property_type=Property.PropertyType.HOTEL,
            address="3 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )
        self.unit = RentalUnit.objects.create(
            property=self.property,
            title="Search capacity unit",
            room_type="ROOM",
            price_per_night=Decimal("100.00"),
            max_guests=4,
            rooms_count=2,
            is_published=True,
        )
        self.start = timezone.localdate() + timedelta(days=40)

    def add_booking(self, start, end, guests=1, booking_status=None):
        return Booking.objects.create(
            user=self.guest,
            rental_unit=self.unit,
            check_in=start,
            check_out=end,
            guests=guests,
            contact_name="Existing Guest",
            contact_phone="+380000000000",
            contact_email="existing@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("100.00") * (end - start).days,
            status=booking_status or Booking.Status.PENDING,
        )

    def search(self, start, end, guests=1):
        response = self.client.get(
            reverse("property-list"),
            {
                "check_in": start.isoformat(),
                "check_out": end.isoformat(),
                "guests": guests,
                "ordering": "price",
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response

    def test_hotel_search_uses_peak_and_includes_earlier_active_stay(self):
        self.add_booking(
            self.start - timedelta(days=1),
            self.start + timedelta(days=1),
        )
        self.add_booking(
            self.start + timedelta(days=1),
            self.start + timedelta(days=2),
        )

        response = self.search(
            self.start,
            self.start + timedelta(days=3),
        )

        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["id"], self.property.pk)

    def test_hostel_search_uses_peak_beds_and_active_statuses(self):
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

        # A non-active overlap must not reduce the available beds.
        self.add_booking(
            self.start + timedelta(days=2),
            self.start + timedelta(days=3),
            guests=4,
            booking_status=Booking.Status.CANCELLED,
        )

        response = self.search(
            self.start + timedelta(days=2),
            self.start + timedelta(days=4),
            guests=2,
        )

        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["id"], self.property.pk)

from datetime import timedelta
from decimal import Decimal
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest import addModuleCleanup, skipUnless
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection, connections, transaction
from django.forms.models import inlineformset_factory
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from accounts.models import Profile
from bookings.models import Booking
from payments.models import PaymentMethod
from properties.models import (
    CheckoutInstruction,
    Property,
    PropertyCollection,
    PropertyImage,
    PropertyPolicy,
    RentalUnit,
)
from properties.admin import RentalUnitAdminForm, RentalUnitInlineFormSet
from properties.geocoding import AddressNotFoundError, GeocodingServiceError
from properties.storage import StorageError
from reviews.models import Review


def setUpModule():
    # Keep higher-level mocks usable while blocking unmocked network access.
    for target in ("properties.geocoding.urlopen", "properties.storage._get_s3_client"):
        guard = patch(target, side_effect=AssertionError(f"Unexpected call to {target}"))
        guard.start()
        addModuleCleanup(guard.stop)


class AdminPropertyReadTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username="admin", email="admin@example.com")
        self.guest = User.objects.create_user(username="guest", email="guest@example.com")
        self.owner = User.objects.create_user(
            username="host", first_name="Anna", last_name="Melnyk", email="host@example.com",
        )
        Profile.objects.create(user=self.admin, role=Profile.Role.ADMIN)
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER, phone="123")
        self.home = Property.objects.create(
            owner=self.owner, title="Lake House", country="Ukraine", property_type="HOUSE",
            additional_information="Parking",
        )
        other = User.objects.create_user(username="other", email="other@example.com")
        Profile.objects.create(user=other, role=Profile.Role.OWNER)
        self.hotel = Property.objects.create(
            owner=other, title="Alpine", country="Austria", property_type="HOTEL", status="PUBLISHED",
        )
        self.url = reverse("admin-property-list")
        self.detail = reverse("admin-property-update", args=[self.home.pk])
        self.client.force_authenticate(self.admin)

    def test_list_and_detail_require_admin(self):
        for user, expected in ((None, 401), (self.guest, 403), (self.owner, 403)):
            self.client.force_authenticate(user)
            for url in (self.url, self.detail):
                with self.subTest(user=user, url=url):
                    self.assertEqual(self.client.get(url).status_code, expected)

    def test_filters_search_and_ordering(self):
        home, hotel = self.home.pk, self.hotel.pk
        for params, expected in [
            ({}, [home, hotel]),
            ({"status": "NEW"}, [home]),
            ({"property_type": "HOTEL"}, [hotel]),
            ({"owner": self.owner.pk}, [home]),
            ({"owner": self.owner.pk, "status": "PUBLISHED"}, []),
            ({"ordering": "title"}, [hotel, home]),
            ({"ordering": "-id"}, [hotel, home]),
            *[({"search": term}, [home]) for term in ("lake", str(home), "anna", "MELNYK", "Anna Melnyk", "ukra")],
        ]:
            with self.subTest(params=params):
                response = self.client.get(self.url, params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual([item["id"] for item in response.data], expected)

    def test_invalid_parameters(self):
        for key, value in [
            ("status", "INVALID"), ("property_type", "INVALID"), ("owner", 0),
            ("owner", "abc"), ("owner", ""), ("ordering", "owner__email"), ("ordering", "-unknown"),
        ]:
            with self.subTest(key=key, value=value):
                response = self.client.get(self.url, {key: value})
                self.assertEqual(response.status_code, 400)
                self.assertIn(key, response.data)

    def test_detail_all_statuses_and_missing_property(self):
        PropertyImage.objects.create(property=self.home, image_url="https://example.com/home.jpg")
        policy = PropertyPolicy.objects.create(property=self.home, minimum_age=21)
        CheckoutInstruction.objects.create(policy=policy, title="Leave keys")
        for state in Property.Status.values:
            self.home.status = state
            self.home.save(update_fields=["status"])
            response = self.client.get(self.detail)
            self.assertEqual(response.status_code, 200)
            data = response.data
            self.assertEqual(data["status"], state)
            self.assertEqual(data["owner"], self.owner.pk)
            self.assertEqual(data["owner_details"]["phone"], "123")
            self.assertEqual(data["owner_details"]["email"], self.owner.email)
            self.assertTrue(data["created_at"])
            self.assertEqual(data["additional_information"], "Parking")
            self.assertEqual(data["policy"]["minimum_age"], 21)
            self.assertEqual(data["policy"]["checkout_instructions"][0]["title"], "Leave keys")
            self.assertEqual(len(data["images"]), 1)
            self.assertEqual(data["amenities"], [])
            self.assertEqual(data["rental_units"], [])
        self.assertEqual(self.client.get(reverse("admin-property-update", args=[0])).status_code, 404)

    def test_approved_average_and_active_bookings(self):
        unit = RentalUnit.objects.create(
            property=self.home, title="Room", room_type="double", max_guests=2, price_per_night=100,
        )
        today = timezone.localdate()
        for state, review_status, score in [
            ("COMPLETED", "APPROVED", 8), ("COMPLETED", "APPROVED", 9),
            ("COMPLETED", "REJECTED", 1), ("COMPLETED", "PENDING", 2),
            ("CONFIRMED", None, None), ("PENDING", None, None), ("CANCELLED", None, None),
            ("PENDING", None, None),
        ]:
            booking = Booking.objects.create(
                user=self.guest, rental_unit=unit, status=state, guests=1,
                check_in=today, check_out=today + timedelta(days=1), price_per_night=100, total_price=100,
            )
            if review_status:
                Review.objects.create(
                    booking=booking, status=review_status, overall_rating=score, cleanliness=8, location=8, amenities=8,
                )
        Booking.objects.filter(pk=booking.pk).update(created_at=timezone.now() - timedelta(hours=49))
        home, hotel = self.client.get(self.url).data
        for data in (home, self.client.get(self.detail).data):
            self.assertEqual(data["average_rating"], 8.5)
            self.assertEqual(data["active_bookings_count"], 2)
            self.assertEqual(data["rental_units"][0]["id"], unit.pk)
        self.assertIsNone(hotel["average_rating"])
        self.assertEqual(hotel["active_bookings_count"], 0)

    def test_patch_rejects_json_array(self):
        original_status = self.home.status
        original_updated_at = self.home.updated_at
        response = self.client.patch(self.detail, [1], format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {"error": "Only status can be updated."})
        self.home.refresh_from_db()
        self.assertEqual(self.home.status, original_status)
        self.assertEqual(self.home.updated_at, original_updated_at)

    def test_patch_keeps_status_only_contract(self):
        self.assertEqual(self.client.patch(self.detail, {"title": "Changed"}, format="json").status_code, 400)
        response = self.client.patch(self.detail, {"status": "PUBLISHED"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "PUBLISHED")
        self.assertNotIn("owner_details", response.data)


class RentalUnitCapacityUpdateAPITests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="capacity_update_owner",
            email="capacity_update_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.guest = User.objects.create_user(
            username="capacity_update_guest",
            email="capacity_update_guest@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        self.property = Property.objects.create(
            owner=self.owner,
            title="Capacity update stay",
            description="Capacity update test",
            property_type=Property.PropertyType.HOTEL,
            address="5 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )
        self.unit = RentalUnit.objects.create(
            property=self.property,
            title="Capacity update unit",
            room_type="ROOM",
            price_per_night=Decimal("100.00"),
            max_guests=4,
            rooms_count=3,
            is_published=True,
        )
        self.start = timezone.localdate() + timedelta(days=30)
        self.client.force_authenticate(self.owner)

    def add_booking(self, start, end, guests=1, booking_status=None):
        return Booking.objects.create(
            user=self.guest,
            rental_unit=self.unit,
            check_in=start,
            check_out=end,
            guests=guests,
            contact_name="Capacity Guest",
            contact_phone="+380000000000",
            contact_email="guest@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("100.00") * (end - start).days,
            status=booking_status or Booking.Status.PENDING,
        )

    def update_rooms(self, rooms_count):
        return self.client.patch(
            reverse("rental-unit-detail", args=[self.unit.pk]),
            {"rooms_count": rooms_count},
            format="json",
        )


    def test_hotel_rejects_capacity_below_peak_and_preserves_state(self):
        first = self.add_booking(self.start, self.start + timedelta(days=3))
        second = self.add_booking(
            self.start + timedelta(days=1),
            self.start + timedelta(days=4),
        )
        before = list(
            Booking.objects.filter(pk__in=[first.pk, second.pk])
            .order_by("pk")
            .values("pk", "status", "check_in", "check_out", "guests")
        )

        response = self.update_rooms(1)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("rooms_count", response.data)
        self.assertEqual(
            str(response.data["rooms_count"][0]),
            "Rooms count cannot be lower than the capacity occupied by active bookings.",
        )
        self.unit.refresh_from_db()
        self.assertEqual(self.unit.rooms_count, 3)
        self.assertEqual(
            list(
                Booking.objects.filter(pk__in=[first.pk, second.pk])
                .order_by("pk")
                .values("pk", "status", "check_in", "check_out", "guests")
            ),
            before,
        )

    def test_hostel_rejects_capacity_below_peak_guest_count(self):
        self.property.property_type = Property.PropertyType.HOSTEL
        self.property.save(update_fields=["property_type"])
        self.unit.rooms_count = 5
        self.unit.save(update_fields=["rooms_count"])
        self.add_booking(self.start, self.start + timedelta(days=2), guests=2)
        self.add_booking(
            self.start + timedelta(days=1),
            self.start + timedelta(days=3),
            guests=2,
        )

        response = self.update_rooms(3)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.unit.refresh_from_db()
        self.assertEqual(self.unit.rooms_count, 5)

    def test_hotel_can_reduce_capacity_to_peak_booking_count(self):
        self.add_booking(self.start, self.start + timedelta(days=2))
        self.add_booking(
            self.start + timedelta(days=1),
            self.start + timedelta(days=3),
        )

        response = self.update_rooms(2)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.unit.refresh_from_db()
        self.assertEqual(self.unit.rooms_count, 2)

    def test_hostel_can_reduce_capacity_to_peak_guest_count(self):
        self.property.property_type = Property.PropertyType.HOSTEL
        self.property.save(update_fields=["property_type"])
        self.unit.rooms_count = 5
        self.unit.save(update_fields=["rooms_count"])
        self.add_booking(self.start, self.start + timedelta(days=2), guests=2)
        self.add_booking(
            self.start + timedelta(days=1),
            self.start + timedelta(days=3),
            guests=2,
        )

        response = self.update_rooms(4)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.unit.refresh_from_db()
        self.assertEqual(self.unit.rooms_count, 4)

    def test_increasing_rooms_count_is_allowed(self):
        self.add_booking(self.start, self.start + timedelta(days=2))

        response = self.update_rooms(4)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.unit.refresh_from_db()
        self.assertEqual(self.unit.rooms_count, 4)

    def test_unchanged_rooms_count_is_allowed(self):
        self.add_booking(self.start, self.start + timedelta(days=2))

        response = self.update_rooms(3)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.unit.refresh_from_db()
        self.assertEqual(self.unit.rooms_count, 3)

    def test_inactive_bookings_do_not_reduce_allowed_capacity(self):
        for inactive_status in (
            Booking.Status.REJECTED,
            Booking.Status.CANCELLED,
            Booking.Status.COMPLETED,
            Booking.Status.NO_SHOW,
        ):
            with self.subTest(booking_status=inactive_status), transaction.atomic():
                end = self.start + timedelta(days=2)
                self.add_booking(self.start, end, booking_status=Booking.Status.CONFIRMED)
                self.add_booking(self.start, end, booking_status=inactive_status)

                response = self.update_rooms(1)

                self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
                self.unit.refresh_from_db()
                self.assertEqual(self.unit.rooms_count, 1)
                transaction.set_rollback(True)

    def test_expired_pending_bookings_do_not_reduce_hotel_or_hostel_capacity(self):
        for property_type in (
            Property.PropertyType.HOTEL,
            Property.PropertyType.HOSTEL,
        ):
            with self.subTest(property_type=property_type), transaction.atomic():
                self.unit.refresh_from_db()
                self.assertEqual(self.unit.rooms_count, 3)
                self.property.property_type = property_type
                self.property.save(update_fields=["property_type"])
                first = self.add_booking(
                    self.start,
                    self.start + timedelta(days=2),
                    guests=3,
                )
                second = self.add_booking(
                    self.start,
                    self.start + timedelta(days=2),
                    guests=3,
                )
                Booking.objects.filter(
                    pk__in=[first.pk, second.pk]
                ).update(created_at=timezone.now() - timedelta(hours=49))

                response = self.update_rooms(1)

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.unit.refresh_from_db()
                self.assertEqual(self.unit.rooms_count, 1)
                transaction.set_rollback(True)

    def test_non_capacity_property_types_keep_existing_behavior(self):
        for property_type in (
            Property.PropertyType.APARTMENT,
            Property.PropertyType.HOUSE,
            Property.PropertyType.ROOM,
            Property.PropertyType.VILLA,
        ):
            with self.subTest(property_type=property_type):
                self.property.property_type = property_type
                self.property.save(update_fields=["property_type"])
                self.unit.rooms_count = 3
                self.unit.save(update_fields=["rooms_count"])
                self.add_booking(
                    self.start,
                    self.start + timedelta(days=2),
                )

                response = self.update_rooms(1)

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.unit.refresh_from_db()
                self.assertEqual(self.unit.rooms_count, 1)
                Booking.objects.all().delete()

    def test_adjacent_booking_periods_do_not_overlap(self):
        self.add_booking(self.start, self.start + timedelta(days=2))
        self.add_booking(
            self.start + timedelta(days=2),
            self.start + timedelta(days=4),
        )

        response = self.update_rooms(1)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.unit.refresh_from_db()
        self.assertEqual(self.unit.rooms_count, 1)


class RentalUnitPropertyTypeRulesAPITests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="rental_unit_type_owner",
            email="rental_unit_type_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.client.force_authenticate(self.owner)

    def make_property(self, title, property_type):
        return Property.objects.create(
            owner=self.owner,
            title=title,
            description="Rental unit type rule test",
            property_type=property_type,
            address="13 Test Street",
            city="Kyiv",
        )

    def make_rental_unit(self, property_obj):
        return RentalUnit.objects.create(
            property=property_obj,
            title="Type rule room",
            room_type="ROOM",
            price_per_night=Decimal("100.00"),
            max_guests=2,
        )

    def room_payload(self):
        return {
            "title": "New type rule room",
            "room_type": "ROOM",
            "price_per_night": "100.00",
            "max_guests": 2,
        }

    def test_post_and_patch_cannot_publish_units_of_unpublished_properties(self):
        for state in (Property.Status.NEW, Property.Status.INACTIVE):
            with self.subTest(state=state):
                home = self.make_property(f"{state} hotel", Property.PropertyType.HOTEL)
                home.status = state
                home.save(update_fields=["status"])
                reason = "Cannot publish a room while its property is not published."
                response = self.client.post(
                    reverse("property-room-list-create", args=[home.pk]),
                    {**self.room_payload(), "is_published": True},
                    format="json",
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.data["is_published"], reason)
                self.assertFalse(home.rental_units.exists())

                unit = self.make_rental_unit(home)
                self.assertFalse(unit.is_published)
                response = self.client.patch(
                    reverse("rental-unit-detail", args=[unit.pk]),
                    {"is_published": True, "title": "Should not persist"},
                    format="json",
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.data["is_published"], reason)
                unit.refresh_from_db()
                self.assertFalse(unit.is_published)
                self.assertEqual(unit.title, "Type rule room")

    def test_rental_unit_creation_by_property_type(self):
        for property_type, expected_status in (
            (Property.PropertyType.HOTEL, status.HTTP_201_CREATED),
            (Property.PropertyType.HOSTEL, status.HTTP_201_CREATED),
            (Property.PropertyType.APARTMENT, status.HTTP_201_CREATED),
            (Property.PropertyType.HOUSE, status.HTTP_201_CREATED),
        ):
            with self.subTest(property_type=property_type):
                property_obj = self.make_property(
                    f"{property_type} type rule stay",
                    property_type,
                )

                response = self.client.post(
                    reverse("property-room-list-create", args=[property_obj.pk]),
                    self.room_payload(),
                    format="json",
                )

                self.assertEqual(response.status_code, expected_status)
                self.assertEqual(
                    property_obj.rental_units.count(),
                    1 if expected_status == status.HTTP_201_CREATED else 0,
                )

    def test_property_type_can_change_when_units_are_unpublished(self):
        property_obj = self.make_property(
            "Existing rental unit stay",
            Property.PropertyType.HOTEL,
        )
        self.make_rental_unit(property_obj)

        for property_type in (
            Property.PropertyType.APARTMENT,
            Property.PropertyType.HOUSE,
        ):
            with self.subTest(property_type=property_type):
                response = self.client.patch(
                    reverse("property-detail", args=[property_obj.pk]),
                    {"property_type": property_type},
                    format="json",
                )

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                property_obj.refresh_from_db()
                self.assertEqual(
                    property_obj.property_type,
                    property_type,
                )

    def test_property_type_can_change_to_apartment_or_house_without_units(self):
        apartment_property = self.make_property(
            "Hotel changing to apartment",
            Property.PropertyType.HOTEL,
        )

        apartment_response = self.client.patch(
            reverse("property-detail", args=[apartment_property.pk]),
            {"property_type": Property.PropertyType.APARTMENT},
            format="json",
        )

        self.assertEqual(apartment_response.status_code, status.HTTP_200_OK)
        apartment_property.refresh_from_db()
        self.assertEqual(
            apartment_property.property_type,
            Property.PropertyType.APARTMENT,
        )

        house_property = self.make_property(
            "Hotel changing to house",
            Property.PropertyType.HOTEL,
        )

        house_response = self.client.patch(
            reverse("property-detail", args=[house_property.pk]),
            {"property_type": Property.PropertyType.HOUSE},
            format="json",
        )

        self.assertEqual(house_response.status_code, status.HTTP_200_OK)
        house_property.refresh_from_db()
        self.assertEqual(
            house_property.property_type,
            Property.PropertyType.HOUSE,
        )

    def test_apartment_and_house_allow_only_one_published_unit(self):
        for property_type in (
            Property.PropertyType.APARTMENT,
            Property.PropertyType.HOUSE,
        ):
            with self.subTest(property_type=property_type):
                property_obj = self.make_property(
                    f"Published {property_type}", property_type
                )
                property_obj.status = Property.Status.PUBLISHED
                property_obj.save(update_fields=["status"])

                first_response = self.client.post(
                    reverse("property-room-list-create", args=[property_obj.pk]),
                    {**self.room_payload(), "title": "First unit", "is_published": True},
                    format="json",
                )
                second_response = self.client.post(
                    reverse("property-room-list-create", args=[property_obj.pk]),
                    {**self.room_payload(), "title": "Second unit"},
                    format="json",
                )
                self.assertEqual(first_response.status_code, status.HTTP_201_CREATED)
                self.assertEqual(second_response.status_code, status.HTTP_201_CREATED)

                duplicate_publish_response = self.client.post(
                    reverse("property-room-list-create", args=[property_obj.pk]),
                    {
                        **self.room_payload(),
                        "title": "Duplicate published unit",
                        "is_published": True,
                    },
                    format="json",
                )
                self.assertEqual(
                    duplicate_publish_response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )

                second_unit = RentalUnit.objects.get(
                    property=property_obj,
                    title="Second unit",
                )
                publish_response = self.client.patch(
                    reverse("rental-unit-detail", args=[second_unit.pk]),
                    {"is_published": True},
                    format="json",
                )
                self.assertEqual(publish_response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("is_published", publish_response.data)
                self.assertIn(
                    "only one published rental unit",
                    str(publish_response.data["is_published"]),
                )
                first_unit = RentalUnit.objects.get(
                    property=property_obj,
                    title="First unit",
                )
                first_unit.refresh_from_db()
                second_unit.refresh_from_db()
                self.assertTrue(first_unit.is_published)
                self.assertFalse(second_unit.is_published)
                self.assertEqual(
                    property_obj.rental_units.filter(is_published=True).count(),
                    1,
                )

    def test_type_change_rejected_when_multiple_units_are_published(self):
        property_obj = self.make_property("Multi unit hotel", Property.PropertyType.HOTEL)
        property_obj.status = Property.Status.PUBLISHED
        property_obj.save(update_fields=["status"])
        for title in ("First", "Second"):
            RentalUnit.objects.create(
                property=property_obj,
                title=title,
                room_type="ROOM",
                price_per_night=Decimal("100.00"),
                max_guests=2,
                is_published=True,
            )

        response = self.client.patch(
            reverse("property-detail", args=[property_obj.pk]),
            {"property_type": Property.PropertyType.HOUSE},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        property_obj.refresh_from_db()
        self.assertEqual(property_obj.property_type, Property.PropertyType.HOTEL)

    def test_property_type_change_rejected_with_active_booking(self):
        property_obj = self.make_property(
            "Booked hotel", Property.PropertyType.HOTEL
        )
        unit = self.make_rental_unit(property_obj)
        guest = User.objects.create_user(
            username="type_change_guest",
            email="type_change_guest@example.com",
        )
        today = timezone.localdate()
        Booking.objects.create(
            user=guest,
            rental_unit=unit,
            check_in=today + timedelta(days=20),
            check_out=today + timedelta(days=22),
            guests=1,
            contact_name="Guest",
            contact_phone="+380000000000",
            contact_email="guest@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("200.00"),
            status=Booking.Status.PENDING,
        )

        response = self.client.patch(
            reverse("property-detail", args=[property_obj.pk]),
            {"property_type": Property.PropertyType.APARTMENT},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        property_obj.refresh_from_db()
        self.assertEqual(property_obj.property_type, Property.PropertyType.HOTEL)

    def test_property_type_change_ignores_expired_pending_booking(self):
        property_obj = self.make_property(
            "Expired booking hotel",
            Property.PropertyType.HOTEL,
        )
        unit = self.make_rental_unit(property_obj)
        guest = User.objects.create_user(
            username="expired_type_guest",
            email="expired_type_guest@example.com",
        )
        today = timezone.localdate()
        booking = Booking.objects.create(
            user=guest,
            rental_unit=unit,
            check_in=today + timedelta(days=20),
            check_out=today + timedelta(days=22),
            guests=1,
            contact_name="Guest",
            contact_phone="+380000000000",
            contact_email="expired@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("200.00"),
            status=Booking.Status.PENDING,
        )
        Booking.objects.filter(pk=booking.pk).update(
            created_at=timezone.now() - timedelta(hours=49)
        )

        response = self.client.patch(
            reverse("property-detail", args=[property_obj.pk]),
            {"property_type": Property.PropertyType.APARTMENT},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        property_obj.refresh_from_db()
        self.assertEqual(
            property_obj.property_type,
            Property.PropertyType.APARTMENT,
        )

    def test_other_owner_cannot_create_rental_unit(self):
        other_owner = User.objects.create_user(
            username="other_rental_unit_type_owner",
            email="other_rental_unit_type_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=other_owner, role=Profile.Role.OWNER)
        other_property = Property.objects.create(
            owner=other_owner,
            title="Other owner's hotel",
            description="Ownership rule test",
            property_type=Property.PropertyType.HOTEL,
            address="14 Test Street",
            city="Kyiv",
        )

        response = self.client.post(
            reverse("property-room-list-create", args=[other_property.pk]),
            self.room_payload(),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(other_property.rental_units.exists())


class RentalUnitAdminPublicationTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="unit_admin_owner",
            email="unit_admin_owner@example.com",
        )
        self.property = Property.objects.create(
            owner=self.owner,
            title="Admin apartment",
            description="Admin publication test",
            property_type=Property.PropertyType.APARTMENT,
            address="15 Admin Street",
            city="Kyiv",
        )

    def make_unit(self, title, published):
        return RentalUnit.objects.create(
            property=self.property,
            title=title,
            room_type="WHOLE_PROPERTY",
            price_per_night=Decimal("100.00"),
            max_guests=2,
            is_published=published,
        )

    def unit_form_data(self, title, is_published):
        return {
            "property": str(self.property.pk),
            "title": title,
            "description": "Admin unit",
            "room_type": "WHOLE_PROPERTY",
            "price_per_night": "100.00",
            "max_guests": "2",
            "bedrooms": "1",
            "beds": "1",
            "bathrooms": "1",
            "rooms_count": "1",
            "is_published": "on" if is_published else "",
        }

    def test_standalone_admin_rejects_second_published_unit_on_create(self):
        self.make_unit("Published unit", True)
        form = RentalUnitAdminForm(
            data=self.unit_form_data("Second unit", True)
        )

        with transaction.atomic():
            self.assertFalse(form.is_valid())

        self.assertIn("is_published", form.errors)
        self.assertIn("only one", str(form.errors["is_published"]))

    def test_standalone_admin_rejects_republication(self):
        self.make_unit("Published unit", True)
        unit_to_republish = self.make_unit("Inactive unit", False)
        form = RentalUnitAdminForm(
            data=self.unit_form_data("Inactive unit", True),
            instance=unit_to_republish,
        )

        with transaction.atomic():
            self.assertFalse(form.is_valid())

        self.assertIn("is_published", form.errors)

    def test_property_inline_rejects_second_published_unit(self):
        published_unit = self.make_unit("Published unit", True)
        formset_class = inlineformset_factory(
            Property,
            RentalUnit,
            formset=RentalUnitInlineFormSet,
            fields=(
                "title",
                "description",
                "room_type",
                "price_per_night",
                "max_guests",
                "bedrooms",
                "beds",
                "bathrooms",
                "rooms_count",
                "is_published",
            ),
            extra=1,
        )
        prefix = "rental_units"
        data = {
            f"{prefix}-TOTAL_FORMS": "2",
            f"{prefix}-INITIAL_FORMS": "1",
            f"{prefix}-MIN_NUM_FORMS": "0",
            f"{prefix}-MAX_NUM_FORMS": "1000",
            f"{prefix}-0-id": str(published_unit.pk),
            f"{prefix}-0-title": published_unit.title,
            f"{prefix}-0-description": "",
            f"{prefix}-0-room_type": published_unit.room_type,
            f"{prefix}-0-price_per_night": "100.00",
            f"{prefix}-0-max_guests": "2",
            f"{prefix}-0-bedrooms": "1",
            f"{prefix}-0-beds": "1",
            f"{prefix}-0-bathrooms": "1",
            f"{prefix}-0-rooms_count": "1",
            f"{prefix}-0-is_published": "on",
            f"{prefix}-1-title": "Inline second unit",
            f"{prefix}-1-description": "Admin unit",
            f"{prefix}-1-room_type": "WHOLE_PROPERTY",
            f"{prefix}-1-price_per_night": "100.00",
            f"{prefix}-1-max_guests": "2",
            f"{prefix}-1-bedrooms": "1",
            f"{prefix}-1-beds": "1",
            f"{prefix}-1-bathrooms": "1",
            f"{prefix}-1-rooms_count": "1",
            f"{prefix}-1-is_published": "on",
        }
        formset = formset_class(
            data=data,
            instance=self.property,
            queryset=self.property.rental_units.all(),
        )

        with transaction.atomic():
            self.assertFalse(formset.is_valid())

        self.assertIn("only one", str(formset.non_form_errors()))

    def test_property_inline_rejects_republication(self):
        published_unit = self.make_unit("Published unit", True)
        inactive_unit = self.make_unit("Inactive unit", False)
        formset_class = inlineformset_factory(
            Property,
            RentalUnit,
            formset=RentalUnitInlineFormSet,
            fields=(
                "title",
                "description",
                "room_type",
                "price_per_night",
                "max_guests",
                "bedrooms",
                "beds",
                "bathrooms",
                "rooms_count",
                "is_published",
            ),
            extra=0,
        )
        prefix = "rental_units"
        data = {
            f"{prefix}-TOTAL_FORMS": "2",
            f"{prefix}-INITIAL_FORMS": "2",
            f"{prefix}-MIN_NUM_FORMS": "0",
            f"{prefix}-MAX_NUM_FORMS": "1000",
        }
        for index, unit in enumerate((published_unit, inactive_unit)):
            data.update({
                f"{prefix}-{index}-id": str(unit.pk),
                f"{prefix}-{index}-title": unit.title,
                f"{prefix}-{index}-description": unit.description,
                f"{prefix}-{index}-room_type": unit.room_type,
                f"{prefix}-{index}-price_per_night": str(unit.price_per_night),
                f"{prefix}-{index}-max_guests": str(unit.max_guests),
                f"{prefix}-{index}-bedrooms": str(unit.bedrooms),
                f"{prefix}-{index}-beds": str(unit.beds),
                f"{prefix}-{index}-bathrooms": str(unit.bathrooms),
                f"{prefix}-{index}-rooms_count": str(unit.rooms_count),
                f"{prefix}-{index}-is_published": "on",
            })

        formset = formset_class(
            data=data,
            instance=self.property,
            queryset=self.property.rental_units.order_by("pk"),
        )

        with transaction.atomic():
            self.assertFalse(formset.is_valid())

        self.assertIn("only one", str(formset.non_form_errors()))


class PropertyGeocodingFallbackAPITests(APITestCase):
    def setUp(self):
        owner = User.objects.create_user(
            username="geocoding_fallback_owner",
            email="geocoding_fallback_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=owner, role=Profile.Role.OWNER)
        self.owner = owner
        self.client.force_authenticate(owner)

    def property_payload(self, **overrides):
        payload = {
            "title": "Geocoding fallback stay",
            "description": "Geocoding fallback test",
            "property_type": Property.PropertyType.HOTEL,
            "address": "15 Test Street",
            "city": "Kyiv",
            "country": "Ukraine",
        }
        payload.update(overrides)
        return payload

    def test_create_saves_null_coordinates_when_address_is_not_found(self):
        with patch(
            "properties.geocoding.get_coordinates",
            side_effect=AddressNotFoundError("Address not found"),
        ):
            response = self.client.post(
                reverse("property-list"),
                self.property_payload(),
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        property_obj = Property.objects.get(title="Geocoding fallback stay")
        self.assertIsNone(property_obj.latitude)
        self.assertIsNone(property_obj.longitude)
        self.assertIsNone(property_obj.distance_from_city_center)

    def test_create_saves_null_coordinates_after_photon_timeout(self):
        with patch(
            "properties.geocoding.urlopen",
            side_effect=TimeoutError("Photon timed out"),
        ):
            response = self.client.post(
                reverse("property-list"),
                self.property_payload(),
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        property_obj = Property.objects.get(title="Geocoding fallback stay")
        self.assertIsNone(property_obj.latitude)
        self.assertIsNone(property_obj.longitude)

    def test_manual_coordinates_are_saved_when_city_center_lookup_fails(self):
        with patch(
            "properties.views.property_views.get_city_center_coordinates",
            side_effect=GeocodingServiceError("Photon unavailable"),
        ):
            response = self.client.post(
                reverse("property-list"),
                self.property_payload(
                    latitude="50.45010000000000",
                    longitude="30.52340000000000",
                ),
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        property_obj = Property.objects.get(title="Geocoding fallback stay")
        self.assertEqual(property_obj.latitude, Decimal("50.45010000000000"))
        self.assertEqual(property_obj.longitude, Decimal("30.52340000000000"))
        self.assertIsNone(property_obj.distance_from_city_center)

    def test_address_change_clears_old_coordinates_when_geocoding_fails(self):
        property_obj = Property.objects.create(
            owner=self.owner,
            title="Existing geocoding stay",
            description="Existing address",
            property_type=Property.PropertyType.HOTEL,
            address="Old address",
            city="Kyiv",
            country="Ukraine",
            latitude=Decimal("50.45010000000000"),
            longitude=Decimal("30.52340000000000"),
        )

        with patch(
            "properties.geocoding.get_coordinates",
            side_effect=GeocodingServiceError("Photon unavailable"),
        ):
            response = self.client.patch(
                reverse("property-detail", args=[property_obj.pk]),
                {"address": "New address"},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        property_obj.refresh_from_db()
        self.assertEqual(property_obj.address, "New address")
        self.assertIsNone(property_obj.latitude)
        self.assertIsNone(property_obj.longitude)
        self.assertIsNone(property_obj.distance_from_city_center)

    def test_successful_geocoding_still_saves_coordinates(self):
        with (
            patch(
                "properties.geocoding.get_coordinates",
                return_value=(50.45, 30.52),
            ),
            patch(
                "properties.views.property_views.get_city_center_coordinates",
                return_value=(50.45, 30.52),
            ),
        ):
            response = self.client.post(
                reverse("property-list"),
                self.property_payload(),
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        property_obj = Property.objects.get(title="Geocoding fallback stay")
        self.assertEqual(property_obj.latitude, Decimal("50.45"))
        self.assertEqual(property_obj.longitude, Decimal("30.52"))
        self.assertEqual(property_obj.distance_from_city_center, Decimal("0.00"))


@skipUnless(
    connection.vendor == "postgresql",
    "Concurrent capacity updates require PostgreSQL row locks.",
)
class ConcurrentRentalUnitCapacityTests(TransactionTestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="capacity_race_owner",
            email="capacity_race_owner@example.com",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.guest = User.objects.create_user(
            username="capacity_race_guest",
            email="capacity_race_guest@example.com",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        self.property = Property.objects.create(
            owner=self.owner,
            title="Capacity race stay",
            description="Capacity race test",
            property_type=Property.PropertyType.HOTEL,
            address="7 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )
        self.unit = RentalUnit.objects.create(
            property=self.property,
            title="Capacity race unit",
            room_type="ROOM",
            price_per_night=Decimal("100.00"),
            max_guests=2,
            rooms_count=2,
            is_published=True,
        )
        self.start = timezone.localdate() + timedelta(days=60)

    def add_booking(self, status_value=Booking.Status.PENDING):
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
            status=status_value,
        )

    def locked_request_pair(self, first_request, second_request):
        lock_acquired = threading.Event()
        release_lock = threading.Event()
        first_attempting = threading.Event()
        second_attempting = threading.Event()

        def hold_unit_lock():
            close_old_connections()
            try:
                with transaction.atomic():
                    RentalUnit.objects.select_for_update().get(pk=self.unit.pk)
                    lock_acquired.set()
                    if not release_lock.wait(timeout=15):
                        raise TimeoutError("Concurrent requests did not start")
            finally:
                connections.close_all()

        def run_request(request_fn, attempting):
            close_old_connections()
            try:
                if not lock_acquired.wait(timeout=15):
                    raise TimeoutError("Capacity lock was not acquired")
                attempting.set()
                return request_fn()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=3) as executor:
            holder = executor.submit(hold_unit_lock)
            first = executor.submit(
                run_request,
                first_request,
                first_attempting,
            )
            second = executor.submit(
                run_request,
                second_request,
                second_attempting,
            )
            try:
                self.assertTrue(lock_acquired.wait(timeout=15))
                self.assertTrue(first_attempting.wait(timeout=15))
                self.assertTrue(second_attempting.wait(timeout=15))
                time.sleep(0.2)
                self.assertFalse(first.done())
                self.assertFalse(second.done())
            finally:
                release_lock.set()

            first_result = first.result(timeout=20)
            second_result = second.result(timeout=20)
            holder.result(timeout=20)

        return first_result, second_result

    def test_capacity_update_serializes_with_booking_creation(self):
        def create_booking():
            client = APIClient()
            client.force_authenticate(self.guest)
            return client.post(
                reverse("booking-list"),
                {
                    "rental_unit": self.unit.pk,
                    "check_in": self.start.isoformat(),
                    "check_out": (self.start + timedelta(days=2)).isoformat(),
                    "guests": 1,
                    "contact_name": "Concurrent Guest",
                    "contact_phone": "+380000000000",
                    "contact_email": "concurrent@example.com",
                },
                format="json",
            )

        def reduce_capacity():
            client = APIClient()
            client.force_authenticate(self.owner)
            return client.patch(
                reverse("rental-unit-detail", args=[self.unit.pk]),
                {"rooms_count": 1},
                format="json",
            )

        booking_response, update_response = self.locked_request_pair(
            create_booking,
            reduce_capacity,
        )

        self.assertEqual(booking_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(update_response.status_code, status.HTTP_200_OK)
        self.unit.refresh_from_db()
        self.assertEqual(self.unit.rooms_count, 1)
        self.assertEqual(
            Booking.objects.filter(
                rental_unit=self.unit,
                status__in=[Booking.Status.PENDING, Booking.Status.CONFIRMED],
            ).count(),
            1,
        )

    def test_capacity_update_serializes_with_owner_confirmation(self):
        first_booking = self.add_booking()
        second_booking = self.add_booking()
        today = timezone.localdate()
        PaymentMethod.objects.create(
            user=self.guest,
            cardholder_name="RACE GUEST",
            brand=PaymentMethod.Brand.VISA,
            last4="4242",
            expiry_month=today.month,
            expiry_year=today.year + 1,
            status=PaymentMethod.Status.VERIFIED,
            is_default=True,
        )

        def confirm_booking():
            client = APIClient()
            client.force_authenticate(self.owner)
            return client.patch(
                reverse(
                    "owner-booking-update",
                    kwargs={"pk": first_booking.pk},
                ),
                {"status": Booking.Status.CONFIRMED},
                format="json",
            )

        def reduce_capacity():
            client = APIClient()
            client.force_authenticate(self.owner)
            return client.patch(
                reverse("rental-unit-detail", args=[self.unit.pk]),
                {"rooms_count": 1},
                format="json",
            )

        confirmation_response, update_response = self.locked_request_pair(
            confirm_booking,
            reduce_capacity,
        )

        self.assertEqual(
            confirmation_response.status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            update_response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        first_booking.refresh_from_db()
        second_booking.refresh_from_db()
        self.unit.refresh_from_db()
        self.assertEqual(first_booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(second_booking.status, Booking.Status.PENDING)
        self.assertEqual(self.unit.rooms_count, 2)


class CapacityAvailabilitySearchAPITests(APITestCase):
    def setUp(self):
        owner = User.objects.create_user(
            username="search_owner",
            email="search_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=owner, role=Profile.Role.OWNER)
        guest = User.objects.create_user(
            username="search_guest",
            email="search_guest@example.com",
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

    def search_by_guest_count(self, guests):
        response = self.client.get(
            reverse("property-list"),
            {"guests": guests},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response

    def rooms(self, **params):
        url = reverse("property-room-list-create", args=[self.property.pk])
        response = self.client.get(url, params)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.data

    def test_hostel_guest_filter_uses_bed_count_without_dates(self):
        self.property.property_type = Property.PropertyType.HOSTEL
        self.property.save(update_fields=["property_type"])
        self.unit.max_guests = 4
        self.unit.rooms_count = 1
        self.unit.save(update_fields=["max_guests", "rooms_count"])

        response = self.search_by_guest_count(3)

        self.assertEqual(response.data, [])
        self.assertEqual(self.rooms(guests=3), [])

        self.unit.max_guests = 2
        self.unit.rooms_count = 4
        self.unit.save(update_fields=["max_guests", "rooms_count"])

        response = self.search_by_guest_count(3)

        self.assertEqual([row["id"] for row in response.data], [self.property.pk])
        self.assertEqual(response.data[0]["rental_units"], self.rooms(guests=3))
        limited = self.client.get(reverse("property-list"), {"guests": 3, "max_guests": 1})
        self.assertEqual(limited.data, [])

    def test_hostel_bed_search_and_rooms_use_peak_not_sum(self):
        self.property.property_type = Property.PropertyType.HOSTEL
        self.property.save(update_fields=["property_type"])
        self.unit.room_type = "HOSTEL_BED"
        self.unit.max_guests = 1
        self.unit.rooms_count = 5
        self.unit.save(update_fields=["room_type", "max_guests", "rooms_count"])
        middle = self.start + timedelta(days=1)
        end = middle + timedelta(days=1)
        self.add_booking(self.start, middle, guests=2, booking_status=Booking.Status.CONFIRMED)
        self.add_booking(middle, end, guests=2)
        dates = {"check_in": self.start.isoformat(), "check_out": end.isoformat()}

        available = self.search(self.start, end, guests=3)
        rooms = self.rooms(**dates, guests=3)
        self.assertEqual([room["id"] for room in rooms], [self.unit.pk])
        self.assertEqual(available.data[0]["rental_units"], rooms)
        self.assertEqual(self.search(self.start, end, guests=4).data, [])
        self.assertEqual(self.rooms(**dates, guests=4), [])

    def test_price_guests_and_dates_must_match_the_same_unit(self):
        end = self.start + timedelta(days=1)
        self.add_booking(self.start, end)
        self.add_booking(self.start, end)
        for price, capacity in ((50, 1), (200, 4)):
            RentalUnit.objects.create(
                property=self.property, title="Other", room_type="ROOM", price_per_night=price,
                max_guests=capacity, is_published=True,
            )
        params = {"check_in": self.start.isoformat(), "check_out": end.isoformat(), "guests": 2}
        response = self.client.get(reverse("property-list"), {**params, "max_price": 100})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, [])
        rooms = self.rooms(**params)
        self.assertEqual([Decimal(room["price_per_night"]) for room in rooms], [Decimal("200")])

    def test_rooms_without_filters_and_with_dates_only(self):
        end = self.start + timedelta(days=1)
        self.add_booking(self.start, end)
        self.add_booking(self.start, end)
        RentalUnit.objects.create(
            property=self.property, title="Hidden", room_type="ROOM", price_per_night=50,
            max_guests=4, is_published=False,
        )
        self.assertEqual([room["id"] for room in self.rooms()], [self.unit.pk])
        self.assertEqual(self.rooms(check_in=self.start.isoformat(), check_out=end.isoformat()), [])
        adjacent = self.rooms(check_in=end.isoformat(), check_out=(end + timedelta(days=1)).isoformat())
        self.assertEqual([room["id"] for room in adjacent], [self.unit.pk])

    def test_rooms_and_catalog_reject_invalid_stay_params(self):
        rooms_url = reverse("property-room-list-create", args=[self.property.pk])
        start = self.start.isoformat()
        end = (self.start + timedelta(days=1)).isoformat()
        for params in (
            {"check_in": start}, {"check_out": end},
            {"check_in": start, "check_out": start}, {"check_in": end, "check_out": start},
            {"check_in": self.start.strftime("%Y%m%d"), "check_out": end},
            {"check_in": start, "check_out": "invalid"},
            {"check_in": (timezone.localdate() - timedelta(days=1)).isoformat(), "check_out": end},
            {"guests": 0}, {"guests": -1}, {"guests": "1.5"}, {"guests": ""}, {"guests": "abc"},
        ):
            with self.subTest(params=params):
                rooms = self.client.get(rooms_url, params)
                catalog = self.client.get(reverse("property-list"), params)
                self.assertEqual(rooms.status_code, 400)
                self.assertEqual(catalog.status_code, 400)
                self.assertEqual(rooms.data, catalog.data)

    def test_rooms_public_visibility_is_the_same_for_all_roles(self):
        admin = User.objects.create_user(username="rooms_admin", email="rooms-admin@example.com")
        Profile.objects.create(user=admin, role=Profile.Role.ADMIN)
        url = reverse("property-room-list-create", args=[self.property.pk])
        RentalUnit.objects.create(
            property=self.property, title="Draft", room_type="ROOM", price_per_night=40,
            max_guests=4, is_published=False,
        )
        for user in (None, self.guest, self.property.owner, admin):
            with self.subTest(user=user):
                self.client.force_authenticate(user)
                self.assertEqual([room["id"] for room in self.rooms(guests=2)], [self.unit.pk])
        Property.objects.filter(pk=self.property.pk).update(status=Property.Status.INACTIVE)
        for user in (None, self.guest, self.property.owner, admin):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(url, {"guests": 2}).status_code, 404)

    def test_guest_filter_uses_max_guests_for_other_property_types(self):
        for property_type in (
            Property.PropertyType.HOTEL,
            Property.PropertyType.APARTMENT,
            Property.PropertyType.HOUSE,
            Property.PropertyType.ROOM,
            Property.PropertyType.VILLA,
        ):
            with self.subTest(property_type=property_type):
                self.property.property_type = property_type
                self.property.save(update_fields=["property_type"])
                self.unit.max_guests = 2
                self.unit.rooms_count = 4
                self.unit.save(update_fields=["max_guests", "rooms_count"])

                response = self.search_by_guest_count(3)

                self.assertEqual(response.data, [])
                self.assertEqual(self.rooms(guests=3), [])

                self.unit.max_guests = 4
                self.unit.rooms_count = 1
                self.unit.save(update_fields=["max_guests", "rooms_count"])

                response = self.search_by_guest_count(3)

                self.assertEqual(
                    [row["id"] for row in response.data],
                    [self.property.pk],
                )
                self.assertEqual(response.data[0]["rental_units"], self.rooms(guests=3))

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

        end = self.start + timedelta(days=4)
        response = self.search(self.start, end, guests=1)

        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["id"], self.property.pk)
        self.assertEqual(self.search(self.start, end, guests=2).data, [])
        adjacent = self.search(self.start + timedelta(days=2), end, guests=2)
        self.assertEqual([row["id"] for row in adjacent.data], [self.property.pk])

    def test_apartment_search_excludes_property_with_overlap_on_other_unit(self):
        self.property.property_type = Property.PropertyType.APARTMENT
        self.property.save(update_fields=["property_type"])
        other_unit = RentalUnit.objects.create(
            property=self.property,
            title="Second whole-property unit",
            room_type="WHOLE_PROPERTY",
            price_per_night=Decimal("110.00"),
            max_guests=4,
            is_published=True,
        )
        self.add_booking(
            self.start,
            self.start + timedelta(days=2),
        )

        overlapping_response = self.search(
            self.start + timedelta(days=1),
            self.start + timedelta(days=3),
        )
        adjacent_response = self.search(
            self.start + timedelta(days=2),
            self.start + timedelta(days=4),
        )

        self.assertEqual(overlapping_response.data, [])
        self.assertEqual(
            [row["id"] for row in adjacent_response.data],
            [self.property.pk],
        )

    def test_expired_pending_does_not_hide_any_property_type_in_search(self):
        booking = self.add_booking(
            self.start,
            self.start + timedelta(days=2),
        )
        now = timezone.now()
        Booking.objects.filter(pk=booking.pk).update(
            created_at=now - timedelta(hours=49)
        )

        for property_type in Property.PropertyType.values:
            with self.subTest(property_type=property_type):
                self.property.property_type = property_type
                self.property.save(update_fields=["property_type"])
                self.unit.rooms_count = 1
                self.unit.save(update_fields=["rooms_count"])
                with patch(
                    "bookings.expiration.timezone.now",
                    return_value=now,
                ):
                    response = self.search(
                        self.start,
                        self.start + timedelta(days=2),
                    )
                self.assertEqual(
                    [row["id"] for row in response.data],
                    [self.property.pk],
                )


class PropertyPolicyUpdateAPITests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="policy_update_owner",
            email="policy_update_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.property = Property.objects.create(
            owner=self.owner,
            title="Policy test stay",
            description="Policy test",
            property_type=Property.PropertyType.APARTMENT,
            address="8 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )
        self.policy = PropertyPolicy.objects.create(
            property=self.property,
            pets_allowed=False,
        )
        self.old_instruction = CheckoutInstruction.objects.create(
            policy=self.policy,
            title="Old instruction",
            description="Keep this instruction until update succeeds.",
            sort_order=1,
        )
        self.client.force_authenticate(self.owner)
        self.url = reverse("property-policy", args=[self.property.pk])

    def test_patch_replaces_instruction_list(self):
        response = self.client.patch(
            self.url,
            {
                "checkout_instructions": [
                    {"title": "New instruction", "sort_order": 2},
                    {"title": "Another instruction", "sort_order": 3},
                ]
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            list(
                self.policy.checkout_instructions.values_list(
                    "title", flat=True
                )
            ),
            ["New instruction", "Another instruction"],
        )

    def test_patch_without_instructions_preserves_existing_list(self):
        response = self.client.patch(
            self.url,
            {"pets_allowed": True},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.policy.refresh_from_db()
        self.assertTrue(self.policy.pets_allowed)
        self.assertEqual(
            list(
                self.policy.checkout_instructions.values_list(
                    "id", "title"
                )
            ),
            [(self.old_instruction.pk, "Old instruction")],
        )

    def test_patch_with_empty_list_removes_existing_instructions(self):
        response = self.client.patch(
            self.url,
            {"checkout_instructions": []},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(self.policy.checkout_instructions.exists())

    def test_patch_rolls_back_policy_and_instructions_on_create_failure(self):
        original_create = CheckoutInstruction.objects.create
        create_calls = 0

        def create_then_fail(**kwargs):
            nonlocal create_calls
            create_calls += 1
            if create_calls == 2:
                raise RuntimeError("Simulated instruction insert failure")
            return original_create(**kwargs)

        with patch(
            "properties.serializers.CheckoutInstruction.objects.create",
            side_effect=create_then_fail,
        ):
            with self.assertRaises(RuntimeError):
                self.client.patch(
                    self.url,
                    {
                        "pets_allowed": True,
                        "checkout_instructions": [
                            {"title": "First new instruction"},
                            {"title": "Second new instruction"},
                        ],
                    },
                    format="json",
                )

        self.policy.refresh_from_db()
        self.assertFalse(self.policy.pets_allowed)
        self.assertEqual(
            list(
                self.policy.checkout_instructions.values_list(
                    "id", "title"
                )
            ),
            [(self.old_instruction.pk, "Old instruction")],
        )

    def test_create_rolls_back_policy_on_instruction_failure(self):
        self.policy.delete()
        original_create = CheckoutInstruction.objects.create
        create_calls = 0

        def create_then_fail(**kwargs):
            nonlocal create_calls
            create_calls += 1
            if create_calls == 2:
                raise RuntimeError("Simulated instruction insert failure")
            return original_create(**kwargs)

        with patch(
            "properties.serializers.CheckoutInstruction.objects.create",
            side_effect=create_then_fail,
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    self.url,
                    {
                        "pets_allowed": True,
                        "checkout_instructions": [
                            {"title": "First new instruction"},
                            {"title": "Second new instruction"},
                        ],
                    },
                    format="json",
                )

        self.assertFalse(
            PropertyPolicy.objects.filter(property=self.property).exists()
        )


class PropertyImageIntegrityTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="image_integrity_owner",
            email="image_integrity_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.property = self.make_property("Image property")
        self.other_property = self.make_property("Other image property")
        self.rental_unit = self.make_rental_unit(self.property)
        self.other_rental_unit = self.make_rental_unit(self.other_property)

    def make_property(self, title):
        return Property.objects.create(
            owner=self.owner,
            title=title,
            description="Image integrity test",
            property_type=Property.PropertyType.APARTMENT,
            address="9 Test Street",
            city="Kyiv",
        )

    def make_rental_unit(self, property_obj):
        return RentalUnit.objects.create(
            property=property_obj,
            title="Image test room",
            room_type="ROOM",
            price_per_night=Decimal("100.00"),
            max_guests=2,
        )

    def image(self, property_obj, rental_unit=None):
        return PropertyImage(
            property=property_obj,
            rental_unit=rental_unit,
            image_url="https://example.com/photo.jpg",
        )

    def test_image_with_property_rental_unit_pair_saves(self):
        image = self.image(self.property, self.rental_unit)

        image.save()

        self.assertTrue(PropertyImage.objects.filter(pk=image.pk).exists())

    def test_image_without_rental_unit_saves(self):
        image = self.image(self.property)

        image.save()

        self.assertIsNone(image.rental_unit_id)

    def test_direct_save_rejects_rental_unit_from_another_property(self):
        image = self.image(self.property, self.other_rental_unit)

        with self.assertRaises(ValidationError):
            image.save()

        self.assertFalse(PropertyImage.objects.filter(property=self.property).exists())

    def test_admin_rejects_creating_mismatched_image(self):
        admin_user = User.objects.create_superuser(
            username="image_admin_create",
            email="image_admin_create@example.com",
            password="safe-password",
        )
        self.client.force_login(admin_user)

        response = self.client.post(
            reverse("admin:properties_propertyimage_add"),
            {
                "property": self.property.pk,
                "rental_unit": self.other_rental_unit.pk,
                "image_url": "https://example.com/photo.jpg",
                "image_key": "",
                "is_main": "on",
                "_save": "Save",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("rental_unit", response.context["adminform"].form.errors)
        self.assertFalse(PropertyImage.objects.exists())

    def test_admin_rejects_editing_image_to_mismatched_pair(self):
        image = self.image(self.property, self.rental_unit)
        image.save()
        admin_user = User.objects.create_superuser(
            username="image_admin_edit",
            email="image_admin_edit@example.com",
            password="safe-password",
        )
        self.client.force_login(admin_user)

        response = self.client.post(
            reverse(
                "admin:properties_propertyimage_change",
                args=[image.pk],
            ),
            {
                "property": self.property.pk,
                "rental_unit": self.other_rental_unit.pk,
                "image_url": image.image_url,
                "image_key": image.image_key,
                "is_main": "on",
                "_save": "Save",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("rental_unit", response.context["adminform"].form.errors)
        image.refresh_from_db()
        self.assertEqual(image.rental_unit_id, self.rental_unit.pk)
        self.assertEqual(image.property_id, self.property.pk)

    @patch("properties.views.image_views.upload_file")
    def test_api_keeps_friendly_error_for_mismatched_rental_unit(self, upload_file):
        self.client.force_authenticate(self.owner)

        response = self.client.post(
            reverse("property-image-create", args=[self.property.pk]),
            {
                "rental_unit": str(self.other_rental_unit.pk),
                "image": SimpleUploadedFile(
                    "photo.jpg",
                    b"\xff\xd8\xff" + b"\x00" * 20,
                    content_type="image/jpeg",
                ),
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("rental_unit", response.data)
        self.assertIn(
            "Rental unit not found for this property.",
            str(response.data["rental_unit"]),
        )
        upload_file.assert_not_called()
        self.assertFalse(PropertyImage.objects.exists())


class PropertyLifecycleAPITests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="property_lifecycle_owner",
            email="property_lifecycle_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.other_owner = User.objects.create_user(
            username="property_lifecycle_other_owner",
            email="property_lifecycle_other_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(
            user=self.other_owner,
            role=Profile.Role.OWNER,
        )
        self.guest = User.objects.create_user(
            username="property_lifecycle_guest",
            email="property_lifecycle_guest@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.guest, role=Profile.Role.USER)
        self.property = Property.objects.create(
            owner=self.owner,
            title="Lifecycle property",
            description="Lifecycle test",
            property_type=Property.PropertyType.HOTEL,
            address="14 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )

    def test_owner_can_create_property_with_backend_geocoding(self):
        self.client.force_authenticate(self.owner)

        with patch(
            "properties.geocoding.get_coordinates",
            return_value=(50.45, 30.52),
        ), patch(
            "properties.views.property_views.get_city_center_coordinates",
            return_value=(50.45, 30.52),
        ):
            response = self.client.post(
                reverse("property-list"),
                {
                    "title": "Created through API",
                    "description": "Creation contract test",
                    "property_type": Property.PropertyType.HOTEL,
                    "address": "17 Test Street",
                    "city": "Kyiv",
                    "country": "Ukraine",
                },
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        created = Property.objects.get(title="Created through API")
        self.assertEqual(created.owner_id, self.owner.pk)
        self.assertEqual(created.status, Property.Status.NEW)
        self.assertEqual(created.latitude, Decimal("50.45000000000000"))
        self.assertEqual(created.longitude, Decimal("30.52000000000000"))

    @patch("properties.geocoding.get_coordinates")
    @patch("properties.views.property_views.get_city_center_coordinates")
    def test_patch_requires_latitude_and_longitude_together(self, city_center, coordinates):
        self.client.force_authenticate(self.owner)

        response = self.client.patch(
            reverse("property-detail", args=[self.property.pk]),
            {"latitude": "50.45000000000000"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.property.refresh_from_db()
        self.assertIsNone(self.property.latitude)
        self.assertIsNone(self.property.longitude)
        city_center.assert_not_called()
        coordinates.assert_not_called()

    def test_other_owner_cannot_patch_or_deactivate_property(self):
        self.client.force_authenticate(self.other_owner)
        detail_url = reverse("property-detail", args=[self.property.pk])

        patch_response = self.client.patch(
            detail_url,
            {"title": "Changed by another owner"},
            format="json",
        )
        delete_response = self.client.delete(detail_url)

        self.assertEqual(patch_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(delete_response.status_code, status.HTTP_403_FORBIDDEN)
        self.property.refresh_from_db()
        self.assertEqual(self.property.title, "Lifecycle property")
        self.assertEqual(self.property.status, Property.Status.PUBLISHED)

    def test_owner_delete_deactivates_property_and_preserves_booking(self):
        unit = RentalUnit.objects.create(
            property=self.property,
            title="Lifecycle room",
            room_type="ROOM",
            price_per_night=Decimal("100.00"),
            max_guests=2,
        )
        today = timezone.localdate()
        booking = Booking.objects.create(
            user=self.guest,
            rental_unit=unit,
            check_in=today + timedelta(days=30),
            check_out=today + timedelta(days=32),
            guests=1,
            contact_name="Lifecycle Guest",
            contact_phone="+380000000000",
            contact_email="lifecycle@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("200.00"),
        )
        self.client.force_authenticate(self.owner)

        response = self.client.delete(
            reverse("property-detail", args=[self.property.pk])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.property.refresh_from_db()
        self.assertEqual(self.property.status, Property.Status.INACTIVE)
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())


class RentalUnitOwnerAccessAPITests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="unit_access_owner",
            email="unit_access_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.other_owner = User.objects.create_user(
            username="unit_access_other_owner",
            email="unit_access_other_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(
            user=self.other_owner,
            role=Profile.Role.OWNER,
        )
        self.property = Property.objects.create(
            owner=self.other_owner,
            title="Other owner's property",
            description="Unit access test",
            property_type=Property.PropertyType.HOTEL,
            address="15 Test Street",
            city="Kyiv",
        )

    def test_owner_can_create_unit_for_own_property(self):
        self.property.owner = self.owner
        self.property.save(update_fields=["owner"])
        self.client.force_authenticate(self.owner)

        response = self.client.post(
            reverse("property-room-list-create", args=[self.property.pk]),
            {
                "title": "Owner room",
                "room_type": "ROOM",
                "price_per_night": "100.00",
                "max_guests": 2,
                "bedrooms": 1,
                "beds": 1,
                "bathrooms": 1,
                "rooms_count": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            RentalUnit.objects.filter(
                property=self.property,
                title="Owner room",
            ).exists()
        )

    def test_other_owner_cannot_create_rental_unit(self):
        self.client.force_authenticate(self.owner)

        response = self.client.post(
            reverse("property-room-list-create", args=[self.property.pk]),
            {
                "title": "Unauthorized room",
                "room_type": "ROOM",
                "price_per_night": "100.00",
                "max_guests": 2,
                "bedrooms": 1,
                "beds": 1,
                "bathrooms": 1,
                "rooms_count": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(RentalUnit.objects.filter(property=self.property).exists())


class PropertyImageDeleteAPITests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="image_delete_owner",
            email="image_delete_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.property = Property.objects.create(
            owner=self.owner,
            title="Image delete property",
            description="Image delete test",
            property_type=Property.PropertyType.APARTMENT,
            address="16 Test Street",
            city="Kyiv",
        )
        self.client.force_authenticate(self.owner)

    def upload_photo(self):
        image = SimpleUploadedFile("photo.jpg", b"\xff\xd8\xff" + b"\x00" * 20, content_type="image/jpeg")
        return self.client.post(
            reverse("property-image-create", args=[self.property.pk]),
            {"image": image},
            format="multipart",
        )

    @patch("properties.views.image_views.get_public_url", return_value="https://example.com/photo.jpg")
    @patch("properties.views.image_views.upload_file", return_value="properties/photo.jpg")
    def test_first_uploaded_image_automatically_becomes_main(self, upload, public_url):
        response = self.upload_photo()
        self.assertEqual(response.status_code, 201)
        upload.assert_called_once()
        public_url.assert_called_once_with("properties/photo.jpg")
        image = PropertyImage.objects.get(property=self.property)
        self.assertEqual(response.data["id"], image.pk)
        self.assertTrue(image.is_main)
        self.assertIsNone(image.rental_unit_id)
        self.assertEqual(image.image_key, "properties/photo.jpg")
        self.assertEqual(image.image_url, "https://example.com/photo.jpg")

    @patch("properties.views.image_views.delete_file")
    @patch("properties.views.image_views.upload_file", side_effect=StorageError("Unavailable"))
    def test_storage_upload_failure_leaves_no_image(self, upload, delete):
        with self.assertLogs("properties.views.image_views", level="ERROR"):
            response = self.upload_photo()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.data["detail"], "Failed to upload image to storage.")
        upload.assert_called_once()
        delete.assert_not_called()
        self.assertFalse(PropertyImage.objects.filter(property=self.property).exists())

    @patch("properties.views.image_views.delete_file", side_effect=StorageError("Unavailable"))
    def test_storage_delete_failure_keeps_database_deletion(self, delete):
        image = PropertyImage.objects.create(
            property=self.property, image_key="properties/orphan.jpg",
            image_url="https://example.com/orphan.jpg", is_main=True,
        )
        with self.assertLogs("properties.views.image_views", level="ERROR"):
            response = self.client.delete(reverse("property-image-delete", args=[self.property.pk, image.pk]))
        self.assertEqual(response.status_code, 502)
        self.assertIn("Image record was deleted", response.data["detail"])
        delete.assert_called_once_with(image.image_key)
        self.assertFalse(PropertyImage.objects.filter(pk=image.pk).exists())

    def test_delete_removes_image_and_promotes_next_image(self):
        image = PropertyImage.objects.create(
            property=self.property,
            image_url="https://example.com/first.jpg",
            image_key="properties/first.jpg",
            is_main=True,
        )
        next_image = PropertyImage.objects.create(
            property=self.property,
            image_url="https://example.com/next.jpg",
            image_key="properties/next.jpg",
        )

        with patch("properties.views.image_views.delete_file") as delete_file:
            response = self.client.delete(
                reverse(
                    "property-image-delete",
                    args=[self.property.pk, image.pk],
                )
            )

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(PropertyImage.objects.filter(pk=image.pk).exists())
        next_image.refresh_from_db()
        self.assertTrue(next_image.is_main)
        delete_file.assert_called_once_with("properties/first.jpg")


class AdminPropertyDeleteStorageTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="storage_delete_admin",
            email="storage_delete_admin@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.admin, role=Profile.Role.ADMIN)
        self.owner = User.objects.create_user(
            username="storage_delete_owner",
            email="storage_delete_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        self.guest = User.objects.create_user(
            username="storage_delete_guest",
            email="storage_delete_guest@example.com",
            password="safe-password",
        )
        self.property = Property.objects.create(
            owner=self.owner,
            title="Storage cleanup stay",
            description="Storage cleanup test",
            property_type=Property.PropertyType.APARTMENT,
            address="10 Test Street",
            city="Kyiv",
        )
        self.unit = RentalUnit.objects.create(
            property=self.property,
            title="Storage cleanup room",
            room_type="ROOM",
            price_per_night=Decimal("100.00"),
            max_guests=2,
        )
        self.client.force_authenticate(self.admin)
        self.url = reverse("admin-property-update", args=[self.property.pk])

    def add_image(self, property_obj=None, image_key="properties/test.jpg"):
        property_obj = property_obj or self.property
        return PropertyImage.objects.create(
            property=property_obj,
            image_url="https://example.com/test.jpg",
            image_key=image_key,
        )

    def test_successful_delete_cleans_storage_after_commit(self):
        self.add_image(image_key="properties/delete-me.jpg")

        with patch("properties.admin_views.delete_file") as delete_file:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(len(callbacks), 1)
        delete_file.assert_called_once_with("properties/delete-me.jpg")
        self.assertFalse(Property.objects.filter(pk=self.property.pk).exists())

    def test_empty_image_key_is_skipped(self):
        self.add_image(image_key="")

        with patch("properties.admin_views.delete_file") as delete_file:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        delete_file.assert_not_called()

    def test_shared_image_key_is_not_deleted(self):
        shared_key = "properties/shared.jpg"
        self.add_image(image_key=shared_key)
        other_property = Property.objects.create(
            owner=self.owner,
            title="Other storage stay",
            description="Other storage test",
            property_type=Property.PropertyType.APARTMENT,
            address="11 Test Street",
            city="Kyiv",
        )
        self.add_image(property_obj=other_property, image_key=shared_key)

        with patch("properties.admin_views.delete_file") as delete_file:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        delete_file.assert_not_called()

    def test_storage_error_is_logged_without_changing_delete_response(self):
        self.add_image(image_key="properties/storage-error.jpg")

        with patch(
            "properties.admin_views.delete_file",
            side_effect=StorageError("Storage unavailable"),
        ):
            with self.assertLogs(
                "properties.admin_views",
                level="ERROR",
            ):
                with self.captureOnCommitCallbacks(execute=True):
                    response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Property.objects.filter(pk=self.property.pk).exists())

    def test_property_with_bookings_does_not_start_storage_cleanup(self):
        self.add_image(image_key="properties/has-booking.jpg")
        today = timezone.localdate()
        Booking.objects.create(
            user=self.guest,
            rental_unit=self.unit,
            check_in=today + timedelta(days=30),
            check_out=today + timedelta(days=32),
            guests=1,
            contact_name="Storage Guest",
            contact_phone="+380000000000",
            contact_email="storage-guest@example.com",
            price_per_night=Decimal("100.00"),
            total_price=Decimal("200.00"),
        )

        with patch("properties.admin_views.delete_file") as delete_file:
            response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        delete_file.assert_not_called()
        self.assertTrue(Property.objects.filter(pk=self.property.pk).exists())


class AdminPropertyDeleteRollbackTests(TransactionTestCase):
    def setUp(self):
        admin = User.objects.create_user(
            username="storage_rollback_admin",
            email="storage_rollback_admin@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=admin, role=Profile.Role.ADMIN)
        owner = User.objects.create_user(
            username="storage_rollback_owner",
            email="storage_rollback_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=owner, role=Profile.Role.OWNER)
        self.property = Property.objects.create(
            owner=owner,
            title="Storage rollback stay",
            description="Storage rollback test",
            property_type=Property.PropertyType.APARTMENT,
            address="12 Test Street",
            city="Kyiv",
        )
        self.image = PropertyImage.objects.create(
            property=self.property,
            image_url="https://example.com/rollback.jpg",
            image_key="properties/rollback.jpg",
        )
        self.client = APIClient()
        self.client.force_authenticate(admin)
        self.url = reverse("admin-property-update", args=[self.property.pk])

    def test_rollback_does_not_clean_storage(self):
        with patch("properties.admin_views.delete_file") as delete_file:
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    response = self.client.delete(self.url)
                    self.assertEqual(
                        response.status_code,
                        status.HTTP_204_NO_CONTENT,
                    )
                    self.assertFalse(
                        Property.objects.filter(pk=self.property.pk).exists()
                    )
                    raise RuntimeError("Simulated outer transaction rollback")

        delete_file.assert_not_called()
        self.assertTrue(Property.objects.filter(pk=self.property.pk).exists())
        self.assertTrue(
            PropertyImage.objects.filter(pk=self.image.pk).exists()
        )


class PropertyCoordinateValidationAPITests(APITestCase):
    def setUp(self):
        owner = User.objects.create_user(
            username="coordinate_validation_owner",
            email="coordinate_validation_owner@example.com",
            password="safe-password",
        )
        Profile.objects.create(user=owner, role=Profile.Role.OWNER)
        self.client.force_authenticate(owner)

    def property_payload(self, latitude, longitude):
        return {
            "title": "Coordinate validation stay",
            "description": "Coordinate validation test",
            "property_type": Property.PropertyType.HOTEL,
            "address": "16 Test Street",
            "city": "Kyiv",
            "country": "Ukraine",
            "latitude": latitude,
            "longitude": longitude,
        }

    def test_coordinate_range_boundaries_are_accepted(self):
        boundary_pairs = (
            ("-90.00000000000000", "0"),
            ("90.00000000000000", "0"),
            ("0", "-180.00000000000000"),
            ("0", "180.00000000000000"),
        )

        with patch(
            "properties.views.property_views.get_city_center_coordinates",
            return_value=(0, 0),
        ):
            for latitude, longitude in boundary_pairs:
                with self.subTest(latitude=latitude, longitude=longitude):
                    response = self.client.post(
                        reverse("property-list"),
                        self.property_payload(latitude, longitude),
                        format="json",
                    )

                    self.assertEqual(
                        response.status_code,
                        status.HTTP_201_CREATED,
                    )

    @patch("properties.geocoding.get_coordinates")
    @patch("properties.views.property_views.get_city_center_coordinates")
    def test_latitude_outside_range_is_rejected(self, city_center, coordinates):
        for latitude in ("-90.00000000000001", "90.00000000000001"):
            with self.subTest(latitude=latitude):
                response = self.client.post(
                    reverse("property-list"),
                    self.property_payload(latitude, "0"),
                    format="json",
                )

                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )
                self.assertIn("latitude", response.data)
                city_center.assert_not_called()
                coordinates.assert_not_called()

    @patch("properties.geocoding.get_coordinates")
    @patch("properties.views.property_views.get_city_center_coordinates")
    def test_longitude_outside_range_is_rejected(self, city_center, coordinates):
        for longitude in ("-180.00000000000001", "180.00000000000001"):
            with self.subTest(longitude=longitude):
                response = self.client.post(
                    reverse("property-list"),
                    self.property_payload("0", longitude),
                    format="json",
                )

                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )
                self.assertIn("longitude", response.data)
                city_center.assert_not_called()
                coordinates.assert_not_called()


class PublicPropertyVisibilityTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="host", email="visibility-host@example.com")
        self.admin = User.objects.create_user(username="admin", email="visibility-admin@example.com")
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        Profile.objects.create(user=self.admin, role=Profile.Role.ADMIN)
        self.collection = PropertyCollection.objects.create(name="Popular", slug="popular")
        self.empty = self.create_home("Empty")
        self.hidden = self.create_home("Hidden")
        self.create_unit(self.hidden, 10, False)
        self.visible = self.create_home("Visible")
        self.create_unit(self.visible, 5, False)
        self.first = self.create_unit(self.visible, 100, True)
        self.second = self.create_unit(self.visible, 150, True)

    def create_home(self, title):
        home = Property.objects.create(
            owner=self.owner, title=title, property_type="HOTEL", status=Property.Status.PUBLISHED,
        )
        self.collection.properties.add(home)
        return home

    def create_unit(self, home, price, published):
        return RentalUnit.objects.create(
            property=home, title="Room", price_per_night=price, max_guests=2,
            room_type="private", is_published=published,
        )

    def test_catalog_and_collections_require_published_units_without_duplicates(self):
        catalog = self.client.get(reverse("property-list")).data
        collection = self.client.get(reverse("collection-list")).data[0]["properties"]
        for rows in (catalog, collection):
            self.assertEqual([row["id"] for row in rows], [self.visible.pk])
            self.assertEqual([unit["id"] for unit in rows[0]["rental_units"]], [self.first.pk, self.second.pk])

    def test_price_filters_and_ordering_ignore_unpublished_units(self):
        cheaper = self.create_home("Cheaper")
        self.create_unit(cheaper, 80, True)
        url = reverse("property-list")
        rows = self.client.get(url, {"ordering": "price"}).data
        self.assertEqual([row["id"] for row in rows], [cheaper.pk, self.visible.pk])
        rows = self.client.get(url, {"min_price": 120, "ordering": "-price"}).data
        self.assertEqual([row["id"] for row in rows], [self.visible.pk])
        self.assertEqual([unit["id"] for unit in rows[0]["rental_units"]], [self.second.pk])
        self.assertEqual(self.client.get(url, {"max_price": 20}).data, [])

    def test_owner_and_admin_keep_access_to_empty_and_unpublished_units(self):
        for user, route in ((self.owner, "owner-property-list"), (self.admin, "admin-property-list")):
            with self.subTest(route=route):
                self.client.force_authenticate(user)
                response = self.client.get(reverse(route))
                self.assertEqual(response.status_code, 200)
                rows = {row["id"]: row for row in response.data}
                self.assertEqual(rows[self.empty.pk]["rental_units"], [])
                self.assertFalse(rows[self.hidden.pk]["rental_units"][0]["is_published"])
                self.assertEqual(len(rows[self.visible.pk]["rental_units"]), 3)


class PropertyListQueryCountTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="property_query_owner",
            email="property_query_owner@example.com",
            password="safe-password",
        )
        self.properties = [self.create_property("Query property 0")]

    def create_property(self, title):
        property_obj = Property.objects.create(
            owner=self.owner,
            title=title,
            description="Property query-count test",
            property_type=Property.PropertyType.HOTEL,
            address="1 Test Street",
            city="Kyiv",
            status=Property.Status.PUBLISHED,
        )
        RentalUnit.objects.create(
            property=property_obj, title="Room", room_type="private", max_guests=2,
            price_per_night=100, is_published=True,
        )
        policy = PropertyPolicy.objects.create(property=property_obj)
        CheckoutInstruction.objects.create(
            policy=policy,
            title="Leave the key",
            description="Return the key at checkout.",
        )
        return property_obj

    def capture_list_query_count(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse("property-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response, len(queries)

    def test_policy_prefetch_keeps_list_query_count_constant(self):
        one_property_response, one_property_query_count = (
            self.capture_list_query_count()
        )

        self.properties.extend(
            self.create_property(f"Query property {index}")
            for index in range(1, 5)
        )
        many_properties_response, many_properties_query_count = (
            self.capture_list_query_count()
        )

        # Published units also prefetch their amenities and images.
        self.assertEqual(one_property_query_count, 9)
        self.assertEqual(one_property_query_count, many_properties_query_count)
        self.assertEqual(len(one_property_response.data), 1)
        self.assertEqual(len(many_properties_response.data), 5)
        self.assertEqual(
            many_properties_response.data[0]["policy"]["checkout_instructions"][0]["title"],
            "Leave the key",
        )
        self.assertEqual(
            many_properties_response.data[0]["policy"]["checkout_instructions"][0]["description"],
            "Return the key at checkout.",
        )

        detail_response = self.client.get(
            reverse("property-detail", args=[self.properties[0].pk])
        )
        self.assertEqual(detail_response.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_response.data, many_properties_response.data[0])



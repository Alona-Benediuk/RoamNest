from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework.test import APITestCase

from accounts.models import Profile
from properties.models import Property, PropertyImage, RentalUnit

from .models import Favorite


class FavoriteVisibilityTests(APITestCase):
    def setUp(self):
        owner = User.objects.create_user(username="host", email="favorite-host@example.com")
        guest = User.objects.create_user(username="guest", email="favorite-guest@example.com")
        Profile.objects.create(user=owner, role=Profile.Role.OWNER)
        Profile.objects.create(user=guest, role=Profile.Role.USER)
        self.client.force_authenticate(guest)
        home = Property.objects.create(
            owner=owner, title="Hotel", property_type="HOTEL", status=Property.Status.PUBLISHED,
        )
        hidden = RentalUnit.objects.create(
            property=home, title="Hidden", price_per_night=10, max_guests=2, room_type="private",
        )
        PropertyImage.objects.create(
            property=home, rental_unit=hidden, image_url="https://example.com/hidden.jpg",
        )
        self.unit = RentalUnit.objects.create(
            property=home, title="Suite", price_per_night=90, max_guests=2, room_type="private", is_published=True,
        )
        self.url = reverse("property-favorite", args=[home.pk])

    def test_new_existing_and_list_favorites_match_public_catalog(self):
        public = self.client.get(reverse("property-list")).data[0]
        self.assertEqual([unit["id"] for unit in public["rental_units"]], [self.unit.pk])
        self.assertEqual(public["images"], [])
        for expected in (201, 200):
            response = self.client.post(self.url)
            self.assertEqual(response.status_code, expected)
            self.assertEqual(response.data["property"], public)
        self.assertEqual(self.client.get(reverse("favorite-list")).data[0]["property"], public)

    def test_unpublishing_last_unit_preserves_favorite_without_hidden_data(self):
        favorite_id = self.client.post(self.url).data["id"]
        RentalUnit.objects.filter(pk=self.unit.pk).update(is_published=False)
        item = self.client.get(reverse("favorite-list")).data[0]
        self.assertEqual(item["id"], favorite_id)
        self.assertEqual(item["property"]["rental_units"], [])
        self.assertTrue(Favorite.objects.filter(pk=favorite_id).exists())

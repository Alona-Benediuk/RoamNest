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
        self.guest = guest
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
        favorite = Favorite.objects.get(user=self.guest, property=self.unit.property)
        self.assertEqual(response.data["id"], favorite.pk)

    def test_favorites_are_private_and_deletion_only_removes_own_entry(self):
        other = User.objects.create_user(username="other_favorite", email="other-favorite@example.com")
        Profile.objects.create(user=other, role=Profile.Role.USER)
        existing = Favorite.objects.create(user=other, property=self.unit.property)
        listing = self.client.get(reverse("favorite-list"))
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data, [])
        self.assertEqual(self.client.delete(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url).status_code, 201)
        self.assertEqual(Favorite.objects.count(), 2)
        self.assertEqual(self.client.delete(self.url).status_code, 204)
        self.assertEqual(Favorite.objects.get().pk, existing.pk)
        self.assertEqual(self.client.delete(self.url).status_code, 404)

    def test_anonymous_requests_cannot_read_or_modify_favorites(self):
        favorite = Favorite.objects.create(user=self.guest, property=self.unit.property)
        self.client.force_authenticate(user=None)
        for method, url in (("get", reverse("favorite-list")), ("post", self.url), ("delete", self.url)):
            with self.subTest(method=method):
                self.assertEqual(getattr(self.client, method)(url).status_code, 401)
                self.assertEqual(Favorite.objects.get().pk, favorite.pk)

    def test_unpublished_property_is_hidden_but_existing_favorite_can_be_removed(self):
        for state in (Property.Status.NEW, Property.Status.INACTIVE):
            with self.subTest(state=state):
                Property.objects.filter(pk=self.unit.property_id).update(status=state)
                favorite = Favorite.objects.create(user=self.guest, property=self.unit.property)
                listing = self.client.get(reverse("favorite-list"))
                self.assertEqual(listing.status_code, 200)
                self.assertEqual(listing.data, [])
                self.assertEqual(self.client.post(self.url).status_code, 404)
                self.assertTrue(Favorite.objects.filter(pk=favorite.pk).exists())
                self.assertEqual(self.client.delete(self.url).status_code, 204)
                self.assertEqual(self.client.post(self.url).status_code, 404)
                self.assertFalse(Favorite.objects.exists())

    def test_unpublishing_last_unit_preserves_favorite_without_hidden_data(self):
        favorite_id = self.client.post(self.url).data["id"]
        RentalUnit.objects.filter(pk=self.unit.pk).update(is_published=False)
        item = self.client.get(reverse("favorite-list")).data[0]
        self.assertEqual(item["id"], favorite_id)
        self.assertEqual(item["property"]["rental_units"], [])
        self.assertTrue(Favorite.objects.filter(pk=favorite_id).exists())

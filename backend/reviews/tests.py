from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import Profile
from bookings.models import Booking
from properties.models import Property, RentalUnit
from reviews.models import Review, ReviewImage
from reviews.storage import StorageError


@override_settings(REVIEWS_STORAGE_BUCKET_NAME="reviews")
class ReviewAPITests(APITestCase):
    base_fields = {
        "id", "booking", "overall_rating", "cleanliness", "location", "amenities",
        "comment", "status", "images", "created_at", "published_at",
    }

    def setUp(self):
        storage = patch("properties.storage._get_s3_client", side_effect=AssertionError("Unexpected storage access"))
        storage.start()
        self.addCleanup(storage.stop)
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="guest",
            email="review_guest@example.com",
            password="password",
        )
        self.other_user = user_model.objects.create_user(
            username="other",
            email="review_other@example.com",
            password="password",
        )
        self.owner = user_model.objects.create_user(
            username="owner",
            email="review_owner@example.com",
            password="password",
        )
        self.admin = user_model.objects.create_user(
            username="admin",
            email="review_admin@example.com",
            password="password",
        )
        Profile.objects.create(user=self.user, role=Profile.Role.USER)
        Profile.objects.create(user=self.other_user, role=Profile.Role.USER)
        Profile.objects.create(user=self.owner, role=Profile.Role.OWNER)
        Profile.objects.create(user=self.admin, role=Profile.Role.ADMIN)
        self.property = Property.objects.create(
            owner=self.owner,
            title="Test stay",
            description="Description",
            property_type=Property.PropertyType.HOTEL,
            address="1 Main Street",
            city="Kyiv",
        )
        self.unit = RentalUnit.objects.create(
            property=self.property,
            title="Room",
            room_type="private",
            price_per_night="100.00",
            max_guests=2,
        )
        self.booking = self.make_booking(self.user)

    def make_booking(
        self, user, status=Booking.Status.COMPLETED, rental_unit=None
    ):
        today = timezone.localdate()
        return Booking.objects.create(
            user=user,
            rental_unit=rental_unit or self.unit,
            check_in=today - timedelta(days=5),
            check_out=today - timedelta(days=3),
            guests=1,
            contact_name="Guest",
            contact_phone="+380000000000",
            contact_email="guest@example.com",
            price_per_night="100.00",
            total_price="200.00",
            status=status,
        )

    def review_payload(self, booking=None, **overrides):
        data = {
            "booking": booking or self.booking.pk,
            "overall_rating": 8,
            "cleanliness": 8,
            "location": 8,
            "amenities": 8,
            "comment": "A good stay",
        }
        data.update(overrides)
        return data

    def create_review(self, booking=None, status=Review.Status.PENDING):
        return Review.objects.create(
            booking=booking or self.booking,
            overall_rating=8,
            cleanliness=7,
            location=9,
            amenities=8,
            comment="Review text",
            status=status,
        )

    def test_admin_review_list_requires_admin(self):
        for user, expected in ((None, 401), (self.user, 403), (self.owner, 403), (self.admin, 200)):
            with self.subTest(user=user):
                self.client.force_authenticate(user)
                self.assertEqual(self.client.get("/api/admin/reviews/").status_code, expected)

    @patch("reviews.serializers.get_signed_url", return_value="https://example.com/review.jpg")
    def test_admin_review_data_and_query_count(self, signed_url):
        self.user.first_name = "Anna"
        self.user.last_name = "Smith"
        self.user.save(update_fields=["first_name", "last_name"])
        Profile.objects.filter(user=self.user).update(avatar="https://example.com/avatar.jpg")
        pending = self.create_review()
        ReviewImage.objects.create(review=pending, image_key="reviews/photo.jpg")
        self.create_review(self.make_booking(self.other_user), Review.Status.APPROVED)
        self.create_review(self.make_booking(self.user), Review.Status.REJECTED)
        self.client.force_authenticate(self.admin)
        # One permission check, one joined review query and one image prefetch.
        with self.assertNumQueries(3):
            response = self.client.get("/api/admin/reviews/?ordering=id")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["status"] for row in response.data], ["PENDING", "APPROVED", "REJECTED"])
        row = response.data[0]
        self.assertEqual(set(row), self.base_fields | {"author", "property_id", "property_title"})
        self.assertEqual(row["author"], {
            "id": self.user.pk, "first_name": "Anna", "last_name": "Smith",
            "avatar": "https://example.com/avatar.jpg",
        })
        self.assertEqual(row["property_id"], self.property.pk)
        self.assertEqual(row["property_title"], self.property.title)
        self.assertEqual(row["booking"], self.booking.pk)
        for key in ("id", "overall_rating", "cleanliness", "location", "amenities", "comment"):
            self.assertEqual(row[key], getattr(pending, key))
        self.assertTrue(row["created_at"])
        self.assertIsNone(row["published_at"])
        self.assertEqual(row["images"][0]["image_url"], signed_url.return_value)
        self.assertNotIn("image_key", row["images"][0])

    def test_admin_review_filters_and_search(self):
        self.client.force_authenticate(self.admin)
        self.user.first_name = "Anna"
        self.user.last_name = "Smith"
        self.user.save(update_fields=["first_name", "last_name"])
        first = self.create_review()
        other_property = Property.objects.create(owner=self.owner, title="Lake", property_type="HOUSE")
        unit = RentalUnit.objects.create(
            property=other_property, title="Cabin", room_type="private", price_per_night=100, max_guests=2,
        )
        second = self.create_review(self.make_booking(self.other_user, rental_unit=unit), Review.Status.REJECTED)
        Review.objects.filter(pk=second.pk).update(overall_rating=4)
        for params, expected in [
            ({"status": "REJECTED"}, [second.pk]),
            ({"property": self.property.pk}, [first.pk]),
            ({"overall_rating": 4}, [second.pk]),
            ({"property": self.property.pk, "status": "REJECTED"}, []),
            *[({"search": term}, [first.pk]) for term in (str(first.pk), "STAY", "anna", "smith", "Anna Smith")],
        ]:
            with self.subTest(params=params):
                response = self.client.get("/api/admin/reviews/", params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual([row["id"] for row in response.data], expected)

    def test_admin_review_ordering(self):
        self.client.force_authenticate(self.admin)
        first = self.create_review(status=Review.Status.APPROVED)
        second = self.create_review(self.make_booking(self.other_user), Review.Status.APPROVED)
        now = timezone.now()
        Review.objects.filter(pk=first.pk).update(created_at=now - timedelta(days=2), published_at=now)
        Review.objects.filter(pk=second.pk).update(
            created_at=now - timedelta(days=1), published_at=now - timedelta(hours=1), overall_rating=5,
        )
        for ordering, expected in [
            ("-id", [second.pk, first.pk]), ("created_at", [first.pk, second.pk]),
            ("published_at", [second.pk, first.pk]), ("-overall_rating", [first.pk, second.pk]),
        ]:
            with self.subTest(ordering=ordering):
                response = self.client.get("/api/admin/reviews/", {"ordering": ordering})
                self.assertEqual([row["id"] for row in response.data], expected)

    def test_admin_review_invalid_query_returns_400(self):
        self.client.force_authenticate(self.admin)
        for query in (
            "status=INVALID", "property=0", "property=-1", "property=abc", "property=9223372036854775808",
            "overall_rating=0", "overall_rating=11", "overall_rating=1.5", "overall_rating=",
            "ordering=booking__user", "ordering=-comment", "unknown=1", "status=PENDING&status=APPROVED",
        ):
            with self.subTest(query=query):
                self.assertEqual(self.client.get("/api/admin/reviews/?" + query).status_code, 400)

    def test_admin_access_does_not_expand_public_review_visibility(self):
        pending = self.create_review()
        approved = self.create_review(self.make_booking(self.other_user), Review.Status.APPROVED)
        rejected = self.create_review(self.make_booking(self.user), Review.Status.REJECTED)
        self.client.force_authenticate(self.admin)
        self.assertEqual(len(self.client.get("/api/admin/reviews/").data), 3)
        for user in (self.admin, None):
            self.client.force_authenticate(user)
            response = self.client.get("/api/reviews/", {"property": self.property.pk})
            self.assertEqual([row["id"] for row in response.data], [approved.pk])
            for review in (pending, rejected):
                self.assertEqual(self.client.get(f"/api/reviews/{review.pk}/").status_code, 404)

    def test_create_ignores_display_fields_and_preserves_response(self):
        self.client.force_authenticate(self.user)
        payload = self.review_payload(
            author_first_name="Other", author_last_name="Author", stay_nights=50,
            stay_month=1, stay_year=2000, property_id=0, property_title="Other",
        )
        response = self.client.post("/api/reviews/create/", payload, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(set(response.data), self.base_fields)
        self.assertEqual(response.data["booking"], self.booking.pk)

    def test_create_requires_authentication_and_completed_booking_owner(self):
        response = self.client.post(
            "/api/reviews/create/", self.review_payload(), format="json"
        )
        self.assertEqual(response.status_code, 401)

        self.client.force_authenticate(self.other_user)
        response = self.client.post(
            "/api/reviews/create/", self.review_payload(), format="json"
        )
        self.assertEqual(response.status_code, 400)

        pending_booking = self.make_booking(
            self.user, status=Booking.Status.CONFIRMED
        )
        self.client.force_authenticate(self.user)
        response = self.client.post(
            "/api/reviews/create/",
            self.review_payload(booking=pending_booking.pk),
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_any_authenticated_role_can_create_as_current_implementation(self):
        owner_booking = self.make_booking(self.owner)
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            "/api/reviews/create/",
            self.review_payload(booking=owner_booking.pk),
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], Review.Status.PENDING)
        self.assertIsNone(response.data["published_at"])

    def test_second_review_for_same_booking_is_rejected(self):
        self.create_review()
        self.client.force_authenticate(self.user)
        response = self.client.post(
            "/api/reviews/create/", self.review_payload(), format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_rating_values_are_limited_to_one_through_ten(self):
        self.client.force_authenticate(self.user)
        for field, value in (("overall_rating", 0), ("cleanliness", 11)):
            payload = self.review_payload(**{field: value})
            response = self.client.post(
                "/api/reviews/create/", payload, format="json"
            )
            self.assertEqual(response.status_code, 400)
        response = self.client.post(
            "/api/reviews/create/",
            self.review_payload(
                overall_rating=1, cleanliness=10, location=1, amenities=10
            ),
            format="json",
        )
        self.assertEqual(response.status_code, 201)

    def test_moderation_requires_admin_and_sets_status_and_publication_date(self):
        review = self.create_review()
        self.client.force_authenticate(self.user)
        response = self.client.patch(
            f"/api/reviews/{review.pk}/moderate/",
            {"status": "APPROVED"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

        self.client.force_authenticate(self.admin)
        response = self.client.patch(
            f"/api/reviews/{review.pk}/moderate/",
            {"status": "APPROVED"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data), self.base_fields)
        review.refresh_from_db()
        self.assertEqual(review.status, Review.Status.APPROVED)
        self.assertIsNotNone(review.published_at)

        response = self.client.patch(
            f"/api/reviews/{review.pk}/moderate/",
            {"status": "REJECTED"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        review.refresh_from_db()
        self.assertEqual(review.status, Review.Status.REJECTED)
        self.assertIsNone(review.published_at)

    def test_invalid_moderation_status_is_rejected(self):
        review = self.create_review()
        self.client.force_authenticate(self.admin)
        response = self.client.patch(
            f"/api/reviews/{review.pk}/moderate/",
            {"status": "PENDING"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_public_review_display_fields_privacy_and_query_count(self):
        self.user.first_name = "Олена"
        self.user.last_name = "Мельник"
        self.user.save(update_fields=["first_name", "last_name"])
        self.booking.check_in = date(2024, 12, 30)
        self.booking.check_out = date(2025, 1, 2)
        self.booking.save(update_fields=["check_in", "check_out"])
        review = self.create_review(status=Review.Status.APPROVED)
        other = self.create_review(self.make_booking(self.other_user), Review.Status.APPROVED)
        self.create_review(self.make_booking(self.other_user), Review.Status.PENDING)
        self.create_review(self.make_booking(self.other_user), Review.Status.REJECTED)

        with self.assertNumQueries(2):
            response = self.client.get("/api/reviews/")
        self.assertEqual(response.status_code, 200)
        rows = {row["id"]: row for row in response.json()}
        self.assertEqual(set(rows), {review.pk, other.pk})
        row = rows[review.pk]
        self.assertEqual(set(row), self.base_fields | {
            "author_first_name", "author_last_name", "stay_nights", "stay_month", "stay_year",
        })
        self.assertEqual(row["author_first_name"], "Олена")
        self.assertEqual(row["author_last_name"], "Мельник")
        self.assertEqual(row["stay_nights"], 3)
        self.assertEqual(row["stay_month"], 12)
        self.assertEqual(row["stay_year"], 2024)
        self.assertEqual(row["booking"], self.booking.pk)
        self.assertEqual(rows[other.pk]["stay_nights"], 2)
        for value in (
            self.user.email, self.booking.contact_email, self.booking.contact_phone,
            self.booking.check_in.isoformat(), self.booking.check_out.isoformat(),
        ):
            self.assertNotContains(response, value)
        detail = self.client.get(f"/api/reviews/{review.pk}/")
        self.assertEqual(set(detail.data), self.base_fields)

    def test_public_list_and_detail_only_expose_approved_reviews(self):
        pending = self.create_review()
        approved_booking = self.make_booking(self.other_user)
        approved = self.create_review(approved_booking, Review.Status.APPROVED)
        rejected_booking = self.make_booking(self.other_user)
        rejected = self.create_review(rejected_booking, Review.Status.REJECTED)

        response = self.client.get("/api/reviews/")
        self.assertEqual(response.status_code, 200)
        ids = {item["id"] for item in response.data}
        self.assertEqual(ids, {approved.pk})
        self.assertEqual(self.client.get(f"/api/reviews/{pending.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/reviews/{rejected.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/reviews/{approved.pk}/").status_code, 200)

    def test_public_list_filters_approved_reviews_by_property(self):
        first_review = self.create_review(
            self.make_booking(self.user), Review.Status.APPROVED
        )
        second_property = Property.objects.create(
            owner=self.owner,
            title="Another stay",
            description="Another description",
            property_type=Property.PropertyType.HOTEL,
            address="2 Main Street",
            city="Lviv",
        )
        second_unit = RentalUnit.objects.create(
            property=second_property,
            title="Another room",
            room_type="private",
            price_per_night="120.00",
            max_guests=2,
        )
        second_booking = self.make_booking(
            self.other_user, rental_unit=second_unit
        )
        second_review = self.create_review(
            second_booking, Review.Status.APPROVED
        )
        self.create_review(self.make_booking(self.user), Review.Status.PENDING)

        response = self.client.get(
            "/api/reviews/", {"property": self.property.pk}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {item["id"] for item in response.data}, {first_review.pk}
        )
        self.assertNotIn(second_review.pk, {item["id"] for item in response.data})

    def test_public_list_rejects_invalid_property_filter(self):
        for property_id in ("", "abc", "-1", "0", "1.5"):
            with self.subTest(property_id=property_id):
                response = self.client.get(
                    "/api/reviews/",
                    {"property": property_id},
                )

                self.assertEqual(response.status_code, 400)
                self.assertIn("property", response.data)

    def test_public_list_returns_empty_for_unknown_positive_property_id(self):
        self.create_review(status=Review.Status.APPROVED)
        max_property_id = Property.objects.order_by("-pk").values_list(
            "pk", flat=True
        ).first()

        response = self.client.get(
            "/api/reviews/",
            {"property": str(max_property_id + 1)},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, [])

    def test_public_list_without_property_returns_all_approved_reviews(self):
        first_review = self.create_review(
            self.make_booking(self.user), Review.Status.APPROVED
        )
        second_property = Property.objects.create(
            owner=self.owner,
            title="Another stay",
            description="Another description",
            property_type=Property.PropertyType.HOTEL,
            address="2 Main Street",
            city="Lviv",
        )
        second_unit = RentalUnit.objects.create(
            property=second_property,
            title="Another room",
            room_type="private",
            price_per_night="120.00",
            max_guests=2,
        )
        second_review = self.create_review(
            self.make_booking(self.other_user, rental_unit=second_unit),
            Review.Status.APPROVED,
        )
        self.create_review(self.make_booking(self.user), Review.Status.REJECTED)

        response = self.client.get("/api/reviews/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {item["id"] for item in response.data},
            {first_review.pk, second_review.pk},
        )

    def test_my_reviews_returns_all_own_moderation_statuses_only(self):
        pending = self.create_review()
        approved_booking = self.make_booking(self.user)
        approved = self.create_review(approved_booking, Review.Status.APPROVED)
        rejected = self.create_review(self.make_booking(self.user), Review.Status.REJECTED)
        self.create_review(self.make_booking(self.other_user))
        self.create_review(self.make_booking(self.other_user), Review.Status.REJECTED)

        self.assertEqual(self.client.get("/api/reviews/my/").status_code, 401)
        self.client.force_authenticate(self.user)
        with self.assertNumQueries(2):
            response = self.client.get("/api/reviews/my/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"] for item in response.data}, {pending.pk, approved.pk, rejected.pk})
        self.assertEqual({item["status"] for item in response.data}, set(Review.Status.values))
        for item in response.data:
            self.assertEqual(set(item), self.base_fields | {"property_id", "property_title"})
            self.assertEqual(item["property_id"], self.property.pk)
            self.assertEqual(item["property_title"], self.property.title)

    def test_edit_and_delete_require_owner_and_published_within_48_hours(self):
        review = self.create_review(status=Review.Status.APPROVED)
        review.published_at = timezone.now()
        review.save(update_fields=["published_at"])

        self.client.force_authenticate(self.other_user)
        response = self.client.patch(
            f"/api/reviews/{review.pk}/", {"comment": "Changed"}, format="json"
        )
        self.assertEqual(response.status_code, 403)

        self.client.force_authenticate(self.user)
        response = self.client.patch(
            f"/api/reviews/{review.pk}/", {"comment": "Changed"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data), self.base_fields)
        review.refresh_from_db()
        self.assertEqual(review.comment, "Changed")

        response = self.client.delete(f"/api/reviews/{review.pk}/")
        self.assertEqual(response.status_code, 204)

    def test_edit_and_delete_at_exact_deadline_and_one_microsecond_later(self):
        review = self.create_review(status=Review.Status.APPROVED)
        review.published_at = timezone.now()
        review.save(update_fields=["published_at"])
        deadline = review.published_at + timedelta(hours=48)
        self.client.force_authenticate(self.user)
        url = f"/api/reviews/{review.pk}/"
        with patch("reviews.views.timezone.now", return_value=deadline + timedelta(microseconds=1)):
            for response in (
                self.client.patch(url, {"comment": "Too late"}, format="json"),
                self.client.delete(url),
            ):
                self.assertEqual(response.status_code, 403)
                self.assertIn("within 48 hours", response.data["detail"])
            review.refresh_from_db()
            self.assertEqual(review.comment, "Review text")

        with patch("reviews.views.timezone.now", return_value=deadline):
            response = self.client.patch(url, {"comment": "At deadline"}, format="json")
            self.assertEqual(response.status_code, 200)
            review.refresh_from_db()
            self.assertEqual(review.comment, "At deadline")
            self.assertEqual(self.client.delete(url).status_code, 204)
            self.assertFalse(Review.objects.filter(pk=review.pk).exists())

    @patch("reviews.storage.delete_file")
    def test_non_author_cannot_delete_review_or_remove_its_image(self, delete_file):
        review = self.create_review(status=Review.Status.APPROVED)
        review.published_at = timezone.now()
        review.save(update_fields=["published_at"])
        image = ReviewImage.objects.create(review=review, image_key="reviews/private.jpg")
        self.client.force_authenticate(self.other_user)
        url = f"/api/reviews/{review.pk}/"
        for response in (
            self.client.patch(url, {"remove_images": [image.pk]}, format="json"),
            self.client.delete(url),
        ):
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.data["detail"], "You can only modify your own reviews.")
        own = self.create_review(booking=self.make_booking(self.other_user), status=Review.Status.APPROVED)
        own.published_at = timezone.now()
        own.save(update_fields=["published_at"])
        response = self.client.patch(f"/api/reviews/{own.pk}/", {"remove_images": [image.pk]}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("remove_images", response.data)
        self.assertTrue(Review.objects.filter(pk=review.pk).exists())
        self.assertTrue(ReviewImage.objects.filter(pk=image.pk, review=review).exists())
        delete_file.assert_not_called()

    @patch("reviews.serializers.get_signed_url", return_value="https://example.com/photo.jpg")
    @patch("reviews.storage.delete_file")
    @patch("reviews.storage.upload_file", return_value="reviews/photo.jpg")
    def test_author_adds_and_removes_review_image(self, upload, delete, signed_url):
        review = self.create_review(status=Review.Status.APPROVED)
        review.published_at = timezone.now()
        review.save(update_fields=["published_at"])
        self.client.force_authenticate(self.user)
        url = f"/api/reviews/{review.pk}/"
        photo = SimpleUploadedFile("photo.jpg", b"image", content_type="image/jpeg")
        response = self.client.patch(url, {"images": [photo]}, format="multipart")
        self.assertEqual(response.status_code, 200)
        upload.assert_called_once()
        signed_url.assert_called_once()
        image = ReviewImage.objects.get(review=review)
        self.assertEqual(image.image_key, "reviews/photo.jpg")
        self.assertEqual(response.data["images"][0]["id"], image.pk)
        delete.assert_not_called()
        response = self.client.patch(url, {"remove_images": [image.pk]}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["images"], [])
        delete.assert_called_once_with(object_key=image.image_key, bucket_name="reviews")
        self.assertFalse(ReviewImage.objects.filter(review=review).exists())
        self.assertTrue(Review.objects.filter(pk=review.pk).exists())

    def test_pending_review_cannot_be_edited_under_current_publication_rule(self):
        review = self.create_review()
        self.client.force_authenticate(self.user)
        response = self.client.patch(
            f"/api/reviews/{review.pk}/", {"comment": "Changed"}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    @patch("reviews.storage.upload_file")
    def test_upload_rejects_more_than_five_images(self, upload_file):
        self.client.force_authenticate(self.user)
        payload = self.review_payload()
        payload["images"] = [
            SimpleUploadedFile(f"{index}.jpg", b"image", content_type="image/jpeg")
            for index in range(6)
        ]
        response = self.client.post(
            "/api/reviews/create/", payload, format="multipart"
        )
        self.assertEqual(response.status_code, 400)
        upload_file.assert_not_called()
        self.assertFalse(Review.objects.filter(booking=self.booking).exists())
    @patch("reviews.storage.upload_file")
    def test_upload_rejects_unsupported_format_and_oversized_file(self, upload_file):
        self.client.force_authenticate(self.user)
        payload = self.review_payload()
        payload["images"] = [
            SimpleUploadedFile("image.gif", b"x", content_type="image/gif")
        ]
        response = self.client.post(
            "/api/reviews/create/", payload, format="multipart"
        )
        self.assertEqual(response.status_code, 400)
        upload_file.assert_not_called()

        payload["images"] = [
            SimpleUploadedFile(
                "image.jpg",
                b"x" * (5 * 1024 * 1024 + 1),
                content_type="image/jpeg",
            )
        ]
        response = self.client.post(
            "/api/reviews/create/", payload, format="multipart"
        )
        self.assertEqual(response.status_code, 400)
        upload_file.assert_not_called()
    @patch(
        "reviews.storage.upload_file",
        side_effect=StorageError("storage down"),
    )
    def test_storage_upload_error_does_not_persist_review(self, upload_mock):
        self.client.force_authenticate(self.user)
        payload = self.review_payload()
        payload["images"] = [
            SimpleUploadedFile("image.jpg", b"image", content_type="image/jpeg")
        ]
        response = self.client.post(
            "/api/reviews/create/", payload, format="multipart"
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Review.objects.filter(booking=self.booking).exists())
        upload_mock.assert_called_once()

    @patch(
        "reviews.storage.delete_file",
        side_effect=StorageError("storage down"),
    )
    def test_storage_delete_error_prevents_review_deletion(self, delete_mock):
        review = self.create_review(status=Review.Status.APPROVED)
        review.published_at = timezone.now()
        review.save(update_fields=["published_at"])
        ReviewImage.objects.create(review=review, image_key="reviews/photo.jpg")
        self.client.force_authenticate(self.user)
        response = self.client.delete(f"/api/reviews/{review.pk}/")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(Review.objects.filter(pk=review.pk).exists())
        delete_mock.assert_called_once()

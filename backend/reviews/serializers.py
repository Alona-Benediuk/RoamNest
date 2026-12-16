from rest_framework import serializers
from django.conf import settings
from django.db import transaction

from bookings.models import Booking
from properties.storage import get_signed_url, StorageError
from .models import Review, ReviewImage


class ReviewImageSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = ReviewImage
        fields = [
            "id",
            "image_url",
            "created_at",
        ]
        read_only_fields = ["id", "image_url", "created_at"]

    def get_image_url(self, obj):
        if not obj.image_key:
            return ""

        try:
            return get_signed_url(
                obj.image_key,
                bucket_name=settings.REVIEWS_STORAGE_BUCKET_NAME,
            )
        except StorageError:
            return ""


class ReviewSerializer(serializers.ModelSerializer):

    images = ReviewImageSerializer(many=True, read_only=True)

    class Meta:
        model = Review
        fields = [
            "id",
            "booking",
            "overall_rating",
            "cleanliness",
            "location",
            "amenities",
            "comment",
            "status",
            "images",
            "created_at",
            "published_at",
        ]
        read_only_fields = [
            "id",
            "status",
            "created_at",
            "published_at",
        ]

    def validate_booking(self, booking):
        request = self.context.get("request")

        if not request or not request.user.is_authenticated:
            raise serializers.ValidationError(
                "Authentication is required."
            )

        if booking.user_id != request.user.id:
            raise serializers.ValidationError(
                "You can only review your own booking."
            )

        if booking.status != Booking.Status.COMPLETED:
            raise serializers.ValidationError(
                "You can only review completed bookings."
            )

        if Review.objects.filter(booking=booking).exists():
            raise serializers.ValidationError(
                "A review for this booking already exists."
            )

        return booking


class PublicReviewSerializer(ReviewSerializer):
    author_first_name = serializers.CharField(source="booking.user.first_name", read_only=True)
    author_last_name = serializers.CharField(source="booking.user.last_name", read_only=True)
    stay_nights = serializers.SerializerMethodField()
    stay_month = serializers.IntegerField(source="booking.check_in.month", read_only=True)
    stay_year = serializers.IntegerField(source="booking.check_in.year", read_only=True)

    class Meta(ReviewSerializer.Meta):
        fields = ReviewSerializer.Meta.fields + [
            "author_first_name", "author_last_name", "stay_nights", "stay_month", "stay_year",
        ]

    def get_stay_nights(self, review):
        booking = review.booking
        return (booking.check_out - booking.check_in).days


class ReviewWithPropertySerializer(ReviewSerializer):
    property_id = serializers.IntegerField(source="booking.rental_unit.property_id", read_only=True)
    property_title = serializers.CharField(source="booking.rental_unit.property.title", read_only=True)

    class Meta(ReviewSerializer.Meta):
        fields = ReviewSerializer.Meta.fields + ["property_id", "property_title"]


class ReviewUpdateSerializer(serializers.ModelSerializer):

    class Meta:
        model = Review
        fields = [
            "overall_rating",
            "cleanliness",
            "location",
            "amenities",
            "comment",
        ]

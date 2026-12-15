
from datetime import timedelta

from django.db import transaction, IntegrityError
from django.shortcuts import get_object_or_404
from django.utils import timezone


from rest_framework import generics, permissions, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser

from .storage import upload_review_image, delete_review_image
from .models import Review, ReviewImage
from .serializers import (
    ReviewSerializer,
    ReviewUpdateSerializer,
)
from .permissions import IsProfileAdmin



class ReviewCreateAPIView(generics.CreateAPIView):
    serializer_class = ReviewSerializer
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [
        MultiPartParser,
        FormParser,
        JSONParser,
    ]

    def perform_create(self, serializer):
        uploaded_keys = []

        try:
            with transaction.atomic():
                review = serializer.save()

                images = self.request.FILES.getlist("images")

                if len(images) > 5:
                    raise ValidationError({
                        "images": "You can upload a maximum of 5 images."
                    })

                for image in images:
                    image_key = upload_review_image(image)
                    uploaded_keys.append(image_key)

                    ReviewImage.objects.create(
                        review=review,
                        image_key=image_key,
                    )

        except IntegrityError:
            for key in uploaded_keys:
                try:
                    delete_review_image(key)
                except Exception:
                    pass

            raise ValidationError({
                "booking": "A review for this booking already exists."
            })

        except Exception:
            for key in uploaded_keys:
                try:
                    delete_review_image(key)
                except Exception:
                    pass

            raise


class ReviewListAPIView(generics.ListAPIView):
    serializer_class = ReviewSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        queryset = Review.objects.filter(
            status=Review.Status.APPROVED
        ).select_related(
            "booking",
            "booking__rental_unit",
            "booking__rental_unit__property",
            "booking__user",
        ).prefetch_related("images")

        property_id = self.request.query_params.get("property")
        if property_id is not None:
            try:
                property_id = int(property_id)
            except (TypeError, ValueError):
                raise ValidationError({
                    "property": "Property must be a positive integer ID."
                })

            if property_id < 1:
                raise ValidationError({
                    "property": "Property must be a positive integer ID."
                })

            queryset = queryset.filter(
                booking__rental_unit__property_id=property_id
            )

        return queryset


class ReviewDetailAPIView(APIView):
    parser_classes = [
        MultiPartParser,
        FormParser,
        JSONParser,
    ]

    def get_permissions(self):
        if self.request.method == "GET":
            return [permissions.AllowAny()]

        return [permissions.IsAuthenticated()]

    def get_review_for_edit(self, request, pk):
        review = get_object_or_404(
            Review.objects.prefetch_related("images"),
            pk=pk,
        )

        if review.booking.user_id != request.user.id:
            return None, Response(
                {"detail": "You can only modify your own reviews."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if (
            review.published_at is None
            or timezone.now() > review.published_at + timedelta(hours=48)
        ):
            return None, Response(
                {
                    "detail": (
                        "You can only edit or delete a review "
                        "within 48 hours after publication."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        return review, None

    def get(self, request, pk):
        review = get_object_or_404(
            Review.objects.filter(
                status=Review.Status.APPROVED
            ).prefetch_related("images"),
            pk=pk,
        )

        return Response(ReviewSerializer(review).data)

    def patch(self, request, pk):
        review, error_response = self.get_review_for_edit(
            request,
            pk,
        )

        if error_response:
            return error_response

        serializer = ReviewUpdateSerializer(
            review,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)

        images_to_add = request.FILES.getlist("images")

        remove_images = (
            request.data.getlist("remove_images")
            if hasattr(request.data, "getlist")
            else request.data.get("remove_images", [])
        )

        if isinstance(remove_images, str):
            remove_images = [remove_images]

        try:
            remove_image_ids = {int(image_id) for image_id in remove_images}
        except (TypeError, ValueError):
            return Response(
                {"remove_images": "Image IDs must be integers."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        existing_images = list(review.images.all())

        images_to_remove = [
            image for image in existing_images
            if image.id in remove_image_ids
        ]

        if len(images_to_remove) != len(remove_image_ids):
            return Response(
                {
                    "remove_images": (
                        "One or more images do not belong to this review."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        remaining_count = len(existing_images) - len(images_to_remove)
        final_count = remaining_count + len(images_to_add)

        if final_count > 5:
            return Response(
                {
                    "images": (
                        "A review can have a maximum of 5 images."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        uploaded_keys = []

        try:
            with transaction.atomic():
                serializer.save()

                for image in images_to_add:
                    image_key = upload_review_image(image)
                    uploaded_keys.append(image_key)

                    ReviewImage.objects.create(
                        review=review,
                        image_key=image_key,
                    )

                for image in images_to_remove:
                    if image.image_key:
                        delete_review_image(image.image_key)

                    image.delete()

        except Exception:
            for key in uploaded_keys:
                try:
                    delete_review_image(key)
                except Exception:
                    pass

            raise

        review.refresh_from_db()
        return Response(ReviewSerializer(review).data)

    def delete(self, request, pk):
        review, error_response = self.get_review_for_edit(
            request,
            pk,
        )

        if error_response:
            return error_response

        try:
            with transaction.atomic():
                for image in review.images.all():
                    if image.image_key:
                        delete_review_image(image.image_key)

                review.delete()

        except Exception:
            raise

        return Response(status=status.HTTP_204_NO_CONTENT)


class MyReviewListAPIView(generics.ListAPIView):
    serializer_class = ReviewSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Review.objects.filter(
            booking__user=self.request.user
        ).select_related(
            "booking",
            "booking__rental_unit",
            "booking__rental_unit__property",
        ).prefetch_related("images")


class ReviewModerationAPIView(APIView):
    permission_classes = [IsProfileAdmin]

    def patch(self, request, pk):
        review = get_object_or_404(Review, pk=pk)

        new_status = request.data.get("status")

        if new_status not in [
            Review.Status.APPROVED,
            Review.Status.REJECTED,
        ]:
            return Response(
                {"detail": "Invalid moderation status."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        review.status = new_status

        if new_status == Review.Status.APPROVED:
            if review.published_at is None:
                review.published_at = timezone.now()

        elif new_status == Review.Status.REJECTED:
            review.published_at = None

        review.save(update_fields=["status", "published_at"])

        return Response(ReviewSerializer(review).data)

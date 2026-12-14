import logging

from django.db import transaction

from rest_framework import status, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.admin_views import IsAdminUser

from .models import Property, Category, PropertyCollection, PropertyImage
from .storage import delete_file
from .serializers import (
    AmenitySerializer,
    RentalUnitSerializer,
    PropertyImageSerializer,
    CategorySerializer,
)


logger = logging.getLogger(__name__)


def _delete_unreferenced_property_images(image_keys):
    for image_key in image_keys:
        try:
            if not PropertyImage.objects.filter(image_key=image_key).exists():
                delete_file(image_key)
        except Exception:
            logger.exception(
                "Failed to clean up property image from storage: %s",
                image_key,
            )


class AdminPropertySerializer(serializers.ModelSerializer):
    owner = serializers.PrimaryKeyRelatedField(read_only=True)
    amenities = AmenitySerializer(many=True, read_only=True)
    rental_units = RentalUnitSerializer(many=True, read_only=True)
    images = PropertyImageSerializer(many=True, read_only=True)

    class Meta:
        model = Property
        fields = [
            "id",
            "owner",
            "title",
            "description",
            "property_type",
            "address",
            "city",
            "country",
            "status",
            "amenities",
            "rental_units",
            "images",
        ]


class AdminCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "image_url",
            "sort_order",
            "is_active",
        ]
        read_only_fields = ["id"]


class AdminPropertyCollectionSerializer(serializers.ModelSerializer):
    properties = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Property.objects.filter(
            status=Property.Status.PUBLISHED
        ),
        required=False,
    )

    class Meta:
        model = PropertyCollection
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "image_url",
            "sort_order",
            "is_active",
            "properties",
        ]
        read_only_fields = ["id"]


def get_admin_property_queryset():
    return (
        Property.objects
        .select_related("owner")
        .prefetch_related(
            "amenities",
            "images",
            "rental_units__amenities",
            "rental_units__images",
        )
        .order_by("id")
    )


class AdminPropertyListAPIView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        properties = get_admin_property_queryset()
        serializer = AdminPropertySerializer(properties, many=True)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )


class AdminPropertyUpdateAPIView(APIView):
    permission_classes = [IsAdminUser]

    def patch(self, request, pk):
        if not request.data:
            return Response(
                {"error": "Status is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if set(request.data.keys()) != {"status"}:
            return Response(
                {"error": "Only status can be updated."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        new_status = request.data.get("status")

        if (
            not isinstance(new_status, str)
            or new_status not in Property.Status.values
        ):
            return Response(
                {
                    "error": (
                        "Invalid status. Allowed values: "
                        "NEW, PUBLISHED, INACTIVE."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            property_obj = get_admin_property_queryset().get(pk=pk)
        except Property.DoesNotExist:
            return Response(
                {"error": "Property not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        property_obj.status = new_status
        property_obj.save(update_fields=["status", "updated_at"])

        return Response(
            AdminPropertySerializer(property_obj).data,
            status=status.HTTP_200_OK,
        )

    @transaction.atomic
    def delete(self, request, pk):
        try:
            property_obj = (
                Property.objects
                .select_for_update()
                .get(pk=pk)
            )
        except Property.DoesNotExist:
            return Response(
                {"error": "Property not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        has_bookings = property_obj.rental_units.filter(
            bookings__isnull=False
        ).exists()

        if has_bookings:
            return Response(
                {
                    "error": (
                        "Cannot delete property because it has bookings. "
                        "Set its status to INACTIVE instead."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        image_keys = list(
            PropertyImage.objects.filter(property=property_obj)
            .exclude(image_key="")
            .values_list("image_key", flat=True)
            .distinct()
        )
        property_obj.delete()
        transaction.on_commit(
            lambda image_keys=image_keys: (
                _delete_unreferenced_property_images(image_keys)
            )
        )

        return Response(status=status.HTTP_204_NO_CONTENT)


class AdminCategoryListCreateAPIView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        categories = Category.objects.all().order_by(
            "sort_order",
            "name",
        )

        serializer = AdminCategorySerializer(
            categories,
            many=True,
        )

        return Response(serializer.data)

    def post(self, request):
        serializer = AdminCategorySerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        category = serializer.save()

        return Response(
            AdminCategorySerializer(category).data,
            status=status.HTTP_201_CREATED,
        )


class AdminCategoryDetailAPIView(APIView):
    permission_classes = [IsAdminUser]

    def patch(self, request, pk):
        try:
            category = Category.objects.get(pk=pk)
        except Category.DoesNotExist:
            return Response(
                {"error": "Category not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = AdminCategorySerializer(
            category,
            data=request.data,
            partial=True,
        )

        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        category = serializer.save()

        return Response(
            AdminCategorySerializer(category).data,
            status=status.HTTP_200_OK,
        )


class AdminPropertyCollectionListCreateAPIView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        collections = PropertyCollection.objects.all().prefetch_related(
            "properties"
        ).order_by("sort_order", "name")

        serializer = AdminPropertyCollectionSerializer(
            collections,
            many=True,
        )

        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = AdminPropertyCollectionSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        collection = serializer.save()

        return Response(
            AdminPropertyCollectionSerializer(collection).data,
            status=status.HTTP_201_CREATED,
        )


class AdminPropertyCollectionDetailAPIView(APIView):
    permission_classes = [IsAdminUser]

    def patch(self, request, pk):
        try:
            collection = PropertyCollection.objects.get(pk=pk)
        except PropertyCollection.DoesNotExist:
            return Response(
                {"error": "Collection not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = AdminPropertyCollectionSerializer(
            collection,
            data=request.data,
            partial=True,
        )

        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        collection = serializer.save()

        return Response(
            AdminPropertyCollectionSerializer(collection).data,
            status=status.HTTP_200_OK,
        )

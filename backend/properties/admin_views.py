import logging

from django.db import transaction
from django.db.models import Avg, Count, Q, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404

from rest_framework import status, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.admin_views import IsAdminUser
from bookings.expiration import active_booking_condition
from bookings.models import Booking
from reviews.models import Review

from .models import Property, Category, PropertyCollection, PropertyImage
from .storage import delete_file
from .serializers import (
    AmenitySerializer,
    RentalUnitSerializer,
    PropertyImageSerializer,
    PropertyPolicySerializer,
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


class AdminPropertyReadSerializer(AdminPropertySerializer):
    owner_details = serializers.SerializerMethodField()
    average_rating = serializers.FloatField(read_only=True, allow_null=True)
    active_bookings_count = serializers.IntegerField(read_only=True)

    class Meta(AdminPropertySerializer.Meta):
        fields = AdminPropertySerializer.Meta.fields + [
            "owner_details", "created_at", "average_rating", "active_bookings_count",
        ]

    def get_owner_details(self, obj):
        owner = obj.owner
        profile = getattr(owner, "profile", None)
        return {
            "id": owner.pk,
            "first_name": owner.first_name,
            "last_name": owner.last_name,
            "email": owner.email,
            "phone": profile.phone if profile else "",
            "avatar": profile.avatar if profile else "",
        }


class AdminPropertyDetailSerializer(AdminPropertyReadSerializer):
    policy = PropertyPolicySerializer(read_only=True, allow_null=True)
    categories = CategorySerializer(many=True, read_only=True)

    class Meta(AdminPropertyReadSerializer.Meta):
        fields = AdminPropertyReadSerializer.Meta.fields + [
            "policy", "additional_information", "categories", "latitude", "longitude",
            "distance_from_city_center", "updated_at",
        ]


ORDERING_FIELDS = ("id", "title", "created_at", "status", "property_type", "country", "city", "owner")


class AdminPropertyQuerySerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Property.Status.choices, required=False)
    property_type = serializers.ChoiceField(choices=Property.PropertyType.choices, required=False)
    owner = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    search = serializers.CharField(allow_blank=True, required=False)
    ordering = serializers.ChoiceField(
        choices=[prefix + field for field in ORDERING_FIELDS for prefix in ("", "-")],
        default="id",
    )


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


def get_admin_property_read_queryset():
    active_ids = Booking.objects.filter(active_booking_condition()).values("pk")
    return get_admin_property_queryset().select_related("owner__profile").annotate(
        average_rating=Avg(
            "rental_units__bookings__review__overall_rating",
            filter=Q(rental_units__bookings__review__status=Review.Status.APPROVED),
        ),
        active_bookings_count=Count(
            "rental_units__bookings",
            filter=Q(rental_units__bookings__pk__in=active_ids),
        ),
    )


class AdminPropertyListAPIView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        query = AdminPropertyQuerySerializer(data=request.query_params.dict())
        query.is_valid(raise_exception=True)
        filters = dict(query.validated_data)
        ordering = filters.pop("ordering")
        search = filters.pop("search", "")
        properties = get_admin_property_read_queryset().filter(**filters)
        if search:
            properties = properties.alias(
                owner_name=Concat("owner__first_name", Value(" "), "owner__last_name"),
            )
            match = Q(title__icontains=search) | Q(country__icontains=search) | Q(owner_name__icontains=search)
            if search.isdecimal() and len(search) <= 19 and int(search) < 2**63:
                match |= Q(pk=int(search))
            properties = properties.filter(match)

        properties = properties.order_by(ordering, "id")
        serializer = AdminPropertyReadSerializer(properties, many=True)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )


class AdminPropertyUpdateAPIView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request, pk):
        properties = get_admin_property_read_queryset().select_related("policy").prefetch_related(
            "policy__checkout_instructions", "categories",
        )
        property_obj = get_object_or_404(properties, pk=pk)
        return Response(AdminPropertyDetailSerializer(property_obj).data)

    def patch(self, request, pk):
        if not request.data:
            return Response(
                {"error": "Status is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(request.data, dict) or set(request.data.keys()) != {"status"}:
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

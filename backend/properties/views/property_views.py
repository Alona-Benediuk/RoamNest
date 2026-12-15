from datetime import date
from decimal import Decimal, InvalidOperation
from django.db import transaction

from django.db.models import (
    Exists,
    Min,
    OuterRef,
    Prefetch,
    Q,
)
from django.utils import timezone

from bookings.models import Booking
from bookings.capacity import lock_property_booking_capacity
from bookings.availability import maximum_simultaneous_occupancy
from ..locking import lock_property_rental_unit_publication

from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import Amenity, Category, Property, RentalUnit
from ..geocoding import (
    get_city_center_coordinates,
    calculate_distance,
    AddressNotFoundError,
    GeocodingServiceError,
)
from ..serializers import PropertyListSerializer


class PropertyCreateSerializer(serializers.ModelSerializer):
    additional_information = serializers.CharField(
        required=False,
        allow_blank=True,
    )

    amenities = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Amenity.objects.all(),
        required=False,
    )

    categories = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Category.objects.filter(is_active=True),
        required=False,
    )

    latitude = serializers.DecimalField(
        max_digits=18,
        decimal_places=14,
        min_value=-90,
        max_value=90,
        required=False,
        allow_null=True,
    )

    longitude = serializers.DecimalField(
        max_digits=18,
        decimal_places=14,
        min_value=-180,
        max_value=180,
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Property
        fields = [
            "title",
            "description",
            "additional_information",
            "property_type",
            "address",
            "city",
            "country",
            "latitude",
            "longitude",
            "amenities",
            "categories",
        ]

    def validate(self, attrs):
        latitude = attrs.get("latitude")
        longitude = attrs.get("longitude")

        if (latitude is None) != (longitude is None):
            raise serializers.ValidationError({
                "coordinates": "Latitude and longitude must be provided together."
            })

        return attrs

    def calculate_property_distance(self, latitude, longitude, city, country):
        if latitude is None or longitude is None:
            return None

        try:
            center_latitude, center_longitude = get_city_center_coordinates(
                city,
                country,
            )

            return calculate_distance(
                latitude,
                longitude,
                center_latitude,
                center_longitude,
            )

        except (AddressNotFoundError, GeocodingServiceError):
            return None

    def create(self, validated_data):
        amenities = validated_data.pop("amenities", [])
        categories = validated_data.pop("categories", [])

        latitude = validated_data.pop("latitude", None)
        longitude = validated_data.pop("longitude", None)

        if latitude is None or longitude is None:
            from ..geocoding import get_coordinates

            try:
                latitude, longitude = get_coordinates(
                    address=validated_data["address"],
                    city=validated_data["city"],
                    country=validated_data["country"],
                )
            except (AddressNotFoundError, GeocodingServiceError):
                latitude = None
                longitude = None

        distance = self.calculate_property_distance(
            latitude,
            longitude,
            validated_data["city"],
            validated_data["country"],
        )

        property_obj = Property.objects.create(
            **validated_data,
            latitude=latitude,
            longitude=longitude,
            distance_from_city_center=distance,
        )

        property_obj.amenities.set(amenities)
        property_obj.categories.set(categories)

        return property_obj

    def update(self, instance, validated_data):
        amenities = validated_data.pop("amenities", None)
        categories = validated_data.pop("categories", None)

        new_property_type = validated_data.get("property_type")
        if new_property_type and new_property_type != instance.property_type:
            if Booking.objects.filter(
                rental_unit__property=instance,
                status__in=[Booking.Status.PENDING, Booking.Status.CONFIRMED],
            ).exists():
                raise serializers.ValidationError({
                    "property_type": "Cannot change property type while active bookings exist."
                })
            if new_property_type in (
                Property.PropertyType.APARTMENT,
                Property.PropertyType.HOUSE,
            ) and instance.rental_units.filter(is_published=True).count() > 1:
                raise serializers.ValidationError({
                    "property_type": (
                        "APARTMENT and HOUSE properties may have only one "
                        "published rental unit."
                    )
                })

        latitude = validated_data.pop("latitude", None)
        longitude = validated_data.pop("longitude", None)

        address_changed = any(
            field in validated_data
            and validated_data[field] != getattr(instance, field)
            for field in ("address", "city", "country")
        )

        if latitude is not None or longitude is not None:
            if latitude is None or longitude is None:
                raise serializers.ValidationError({
                    "coordinates": "Latitude and longitude must be provided together."
                })

            instance.latitude = latitude
            instance.longitude = longitude

        elif address_changed:
            from ..geocoding import get_coordinates

            # Clear coordinates for the old address before attempting geocoding.
            instance.latitude = None
            instance.longitude = None
            try:
                instance.latitude, instance.longitude = get_coordinates(
                    address=validated_data.get("address", instance.address),
                    city=validated_data.get("city", instance.city),
                    country=validated_data.get("country", instance.country),
                )
            except (AddressNotFoundError, GeocodingServiceError):
                pass

        for field, value in validated_data.items():
            setattr(instance, field, value)

        location_changed = (
            address_changed
            or latitude is not None
            or longitude is not None
        )

        if location_changed:
            instance.distance_from_city_center = (
                self.calculate_property_distance(
                    instance.latitude,
                    instance.longitude,
                    instance.city,
                    instance.country,
                )
            )

        instance.save()

        if amenities is not None:
            instance.amenities.set(amenities)

        if categories is not None:
            instance.categories.set(categories)

        return instance


def _check_owner(request):
    if not request.user.is_authenticated:
        return Response(
            {"detail": "Authentication credentials were not provided."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    profile = getattr(request.user, "profile", None)

    if profile is None:
        return Response(
            {"detail": "User profile not found."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if profile.role != "OWNER":
        return Response(
            {"detail": "Only owners can access this resource."},
            status=status.HTTP_403_FORBIDDEN,
        )

    return None


def _create_property(request):
    required_fields = [
        "title",
        "description",
        "property_type",
        "address",
        "city",
        "country",
    ]
    missing_fields = [
        field for field in required_fields if not request.data.get(field)
    ]

    if missing_fields:
        return Response(
            {
                "detail": "Required fields are missing.",
                "fields": missing_fields,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    serializer = PropertyCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST,
        )

    property_obj = serializer.save(
        owner=request.user,
        status=Property.Status.NEW,
    )
    return Response(
        PropertyListSerializer(property_obj).data,
        status=status.HTTP_201_CREATED,
    )


def _filter_available_rental_units(
    rental_unit_query,
    check_in,
    check_out,
    guests,
):
    # Активні бронювання, які перетинаються з обраним періодом.
    overlapping_bookings = Booking.objects.filter(
        rental_unit_id=OuterRef("pk"),
        status__in=[
            Booking.Status.PENDING,
            Booking.Status.CONFIRMED,
        ],
        check_in__lt=check_out,
        check_out__gt=check_in,
    )
    overlapping_property_bookings = Booking.objects.filter(
        rental_unit__property_id=OuterRef("property_id"),
        status__in=[
            Booking.Status.PENDING,
            Booking.Status.CONFIRMED,
        ],
        check_in__lt=check_out,
        check_out__gt=check_in,
    )

    hotel = Property.PropertyType.HOTEL
    hostel = Property.PropertyType.HOSTEL
    whole_property_types = [
        Property.PropertyType.APARTMENT,
        Property.PropertyType.HOUSE,
    ]

    # Score all capacity-based rental units in one booking query, then keep
    # the ORM queryset for the remaining filters, ordering and prefetching.
    capacity_units = list(
        rental_unit_query.filter(
            property__property_type__in=[hotel, hostel]
        ).values_list("pk", "property__property_type", "rooms_count")
    )
    capacity_unit_ids = [row[0] for row in capacity_units]
    bookings_by_unit = {unit_id: [] for unit_id in capacity_unit_ids}
    if capacity_unit_ids:
        active_bookings = Booking.objects.filter(
            rental_unit_id__in=capacity_unit_ids,
            status__in=[Booking.Status.PENDING, Booking.Status.CONFIRMED],
            check_in__lt=check_out,
            check_out__gt=check_in,
        ).only("rental_unit_id", "check_in", "check_out", "guests")
        for booking in active_bookings:
            bookings_by_unit[booking.rental_unit_id].append(booking)

    available_capacity_ids = []
    for unit_id, property_type, rooms_count in capacity_units:
        bookings = bookings_by_unit[unit_id]
        if property_type == hotel:
            peak = maximum_simultaneous_occupancy(
                bookings,
                check_in,
                check_out,
                lambda booking: 1,
            )
            is_available = peak < rooms_count
        else:
            peak = maximum_simultaneous_occupancy(
                bookings,
                check_in,
                check_out,
                lambda booking: booking.guests,
            )
            is_available = peak + guests <= rooms_count
        if is_available:
            available_capacity_ids.append(unit_id)

    # Apartments and houses represent one whole property even if historical
    # or unpublished rental units have separate booking rows.
    available_whole_properties = rental_unit_query.filter(
        property__property_type__in=whole_property_types,
    ).annotate(
        has_overlapping_property_bookings=Exists(
            overlapping_property_bookings
        ),
    ).filter(has_overlapping_property_bookings=False)

    # Keep the existing per-unit no-overlap rule for ROOM and VILLA.
    non_capacity_units = rental_unit_query.annotate(
        has_overlapping_bookings=Exists(overlapping_bookings),
    ).filter(
        ~Q(property__property_type__in=[hotel, hostel, *whole_property_types]),
        has_overlapping_bookings=False,
    )
    return rental_unit_query.filter(
        Q(pk__in=available_capacity_ids)
        | Q(pk__in=available_whole_properties.values("pk"))
        | Q(pk__in=non_capacity_units.values("pk"))
    )


class PropertyListAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        city = request.query_params.get("city")
        country = request.query_params.get("country")
        property_type = request.query_params.get("property_type")
        distance_from_center = request.query_params.get(
            "distance_from_center"
        )
        if distance_from_center not in (None, "1", "3", "5"):
            return Response(
                {
                    "detail": (
                        "distance_from_center must be 1, 3 or 5."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        guests = request.query_params.get("guests")
        min_price = request.query_params.get("min_price")
        max_price = request.query_params.get("max_price")
        max_guests = request.query_params.get("max_guests")
        amenities = request.query_params.getlist("amenities")
        category = request.query_params.get("category")
        ordering = request.query_params.get("ordering")

        # Отримуємо дати заїзду та виїзду.
        check_in = request.query_params.get("check_in")
        check_out = request.query_params.get("check_out")

        check_in_date = None
        check_out_date = None

        # Дати потрібно передавати тільки разом.
        if (check_in is None) != (check_out is None):
            return Response(
                {
                    "detail": (
                        "Both check_in and check_out are required."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if check_in is not None:
            try:
                check_in_date = date.fromisoformat(check_in)
                check_out_date = date.fromisoformat(check_out)

                # Перевіряємо точний формат YYYY-MM-DD.
                if (
                    check_in_date.isoformat() != check_in
                    or check_out_date.isoformat() != check_out
                ):
                    raise ValueError

            except (ValueError, TypeError):
                return Response(
                    {
                        "detail": (
                            "Dates must be in YYYY-MM-DD format."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if check_in_date < timezone.localdate():
                return Response(
                    {"detail": "Check-in cannot be in the past."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if check_out_date <= check_in_date:
                return Response(
                    {
                        "detail": (
                            "Check-out must be after check-in."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Перевіряємо числові параметри.
        try:
            guests_count = int(guests) if guests is not None else None
            max_guests_count = (
                int(max_guests) if max_guests is not None else None
            )
            minimum = Decimal(min_price) if min_price is not None else None
            maximum = Decimal(max_price) if max_price is not None else None

            if (
                (guests_count is not None and guests_count < 1)
                or (max_guests_count is not None and max_guests_count < 1)
                or (minimum is not None and minimum < 0)
                or (maximum is not None and maximum < 0)
            ):
                raise ValueError

        except (ValueError, TypeError, InvalidOperation):
            return Response(
                {"detail": "Invalid numeric filter parameter."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if (
            minimum is not None
            and maximum is not None
            and minimum > maximum
        ):
            return Response(
                {"detail": "min_price cannot exceed max_price."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if ordering not in (None, "", "price", "-price"):
            return Response(
                {"detail": "Unsupported ordering parameter."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Базовий запит до опублікованих одиниць оренди.
        rental_unit_query = RentalUnit.objects.filter(is_published=True)

        if guests_count is not None:
            rental_unit_query = rental_unit_query.filter(
                max_guests__gte=guests_count
            )

        if max_guests_count is not None:
            rental_unit_query = rental_unit_query.filter(
                max_guests__lte=max_guests_count
            )

        if minimum is not None:
            rental_unit_query = rental_unit_query.filter(
                price_per_night__gte=minimum
            )

        if maximum is not None:
            rental_unit_query = rental_unit_query.filter(
                price_per_night__lte=maximum
            )

        # Перевіряємо доступність на обрані дати.
        dates_filter_used = check_in_date is not None

        if dates_filter_used:
            rental_unit_query = _filter_available_rental_units(
                rental_unit_query,
                check_in_date,
                check_out_date,
                guests_count or 1,
            )

        properties = Property.objects.filter(
            status=Property.Status.PUBLISHED
        )

        if city:
            properties = properties.filter(city__icontains=city)

        if country:
            properties = properties.filter(country__icontains=country)

        if property_type:
            properties = properties.filter(
                property_type__iexact=property_type
            )
        if distance_from_center:
            properties = properties.filter(
                distance_from_city_center__lte=Decimal(
                    distance_from_center
                )
            )
        if category:
            properties = properties.filter(
                categories__slug=category,
                categories__is_active=True,
            )

        # Усі цінові фільтри та фільтри місткості
        # мають відповідати одній одиниці оренди.
        rental_unit_filters_used = (
            any(
                value is not None
                for value in (
                    guests_count,
                    max_guests_count,
                    minimum,
                    maximum,
                )
            )
            or dates_filter_used
        )

        if rental_unit_filters_used:
            properties = properties.filter(
                rental_units__in=rental_unit_query
            )

        # Фільтр за всіма вказаними зручностями житла.
        if amenities:
            try:
                amenity_ids = {int(value) for value in amenities}
            except ValueError:
                return Response(
                    {"detail": "amenities must contain integer IDs."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            for amenity_id in amenity_ids:
                properties = properties.filter(
                    amenities__id=amenity_id
                )

        # Сортування за мінімальною ціною одиниці оренди.
        if ordering in ("price", "-price"):
            properties = properties.annotate(
                min_rental_unit_price=Min(
                    "rental_units__price_per_night",
                    filter=Q(rental_units__in=rental_unit_query),
                )
            ).filter(min_rental_unit_price__isnull=False)

            properties = properties.order_by(
                "min_rental_unit_price"
                if ordering == "price"
                else "-min_rental_unit_price"
            )

        # У відповіді повертаємо опубліковані одиниці оренди.
        rental_unit_query = rental_unit_query.order_by("id").prefetch_related(
            "amenities",
            "images",
        )

        properties = properties.prefetch_related(
            Prefetch(
                "rental_units",
                queryset=rental_unit_query,
            ),
            "amenities",
            "images",
            "categories",
            "policy__checkout_instructions",
        ).distinct()

        serializer = PropertyListSerializer(properties, many=True)
        return Response(serializer.data)

    def post(self, request):
        error = _check_owner(request)
        if error:
            return error
        return _create_property(request)


class PropertyDetailAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, pk):
        published_units = RentalUnit.objects.filter(
            is_published=True
        ).prefetch_related("amenities", "images")

        try:
            property_obj = Property.objects.prefetch_related(
                Prefetch(
                    "rental_units",
                    queryset=published_units,
                ),
                "amenities",
                "images",
                "categories",
            ).get(
                pk=pk,
                status=Property.Status.PUBLISHED,
            )
        except Property.DoesNotExist:
            return Response(
                {"detail": "Property not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        return Response(PropertyListSerializer(property_obj).data)


    @transaction.atomic
    def patch(self, request, pk):
        error = _check_owner(request)
        if error:
            return error

        if request.data.get("property_type") in (
            Property.PropertyType.APARTMENT,
            Property.PropertyType.HOUSE,
        ):
            lock_property_rental_unit_publication(pk)

        try:
            property_obj = Property.objects.select_for_update().get(pk=pk)
        except Property.DoesNotExist:
            return Response(
                {"detail": "Property not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if property_obj.owner_id != request.user.id:
            return Response(
                {"detail": "You can only update your own properties."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if "property_type" in request.data:
            lock_property_booking_capacity(property_obj.pk)

        serializer = PropertyCreateSerializer(
            property_obj,
            data=request.data,
            partial=True,
        )

        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        property_obj = serializer.save()

        return Response(
            PropertyListSerializer(property_obj).data,
            status=status.HTTP_200_OK,
        )

    def delete(self, request, pk):
        error = _check_owner(request)
        if error:
            return error

        try:
            property_obj = Property.objects.get(pk=pk)
        except Property.DoesNotExist:
            return Response(
                {"detail": "Property not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if property_obj.owner_id != request.user.id:
            return Response(
                {"detail": "You can only delete your own properties."},
                status=status.HTTP_403_FORBIDDEN,
            )

        property_obj.status = Property.Status.INACTIVE
        property_obj.save(update_fields=["status", "updated_at"])

        return Response(
            {
                "detail": "Property deactivated successfully.",
                "id": property_obj.id,
                "status": property_obj.status,
            },
            status=status.HTTP_200_OK,
        )


class OwnerPropertyListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        error = _check_owner(request)
        if error:
            return error

        properties = (
            Property.objects.filter(owner=request.user)
            .prefetch_related(
                "amenities",
                "rental_units__amenities",
                "rental_units__images",
                "images",
                "categories",
            )
            .order_by("-created_at")
        )

        serializer = PropertyListSerializer(properties, many=True)
        return Response(serializer.data)

    def post(self, request):
        error = _check_owner(request)
        if error:
            return error
        return _create_property(request)


from django.utils import timezone

from rest_framework import serializers

from .models import Booking
from .availability import maximum_simultaneous_occupancy
from .expiration import (
    active_booking_condition,
    booking_expires_at,
    is_pending_booking_expired,
)


class BookingSerializer(serializers.ModelSerializer):
    property_id = serializers.IntegerField(
        source="rental_unit.property.id",
        read_only=True,
    )

    property_title = serializers.CharField(
        source="rental_unit.property.title",
        read_only=True,
    )

    rental_unit_title = serializers.CharField(
        source="rental_unit.title",
        read_only=True,
    )
    expires_at = serializers.SerializerMethodField()
    is_expired = serializers.SerializerMethodField()

    class Meta:
        model = Booking
        fields = [
            "id",
            "user",
            "rental_unit",
            "property_id",
            "property_title",
            "rental_unit_title",
            "check_in",
            "check_out",
            "guests",
            "contact_name",
            "contact_phone",
            "contact_email",
            "special_requests",
            "price_per_night",
            "total_price",
            "status",
            "expires_at",
            "is_expired",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "user",
            "property_id",
            "property_title",
            "rental_unit_title",
            "price_per_night",
            "total_price",
            "status",
            "expires_at",
            "is_expired",
            "created_at",
            "updated_at",
        ]

    def get_expires_at(self, booking):
        if booking.status != Booking.Status.PENDING:
            return None
        return booking_expires_at(booking)

    def get_is_expired(self, booking):
        return is_pending_booking_expired(booking)

    @staticmethod
    def has_availability(
        rental_unit,
        check_in,
        check_out,
        guests,
        exclude_booking_id=None,
    ):
        now = timezone.now()
        property_type = rental_unit.property.property_type
        if property_type in ("APARTMENT", "HOUSE"):
            overlapping_bookings = Booking.objects.filter(
                rental_unit__property_id=rental_unit.property_id,
                check_in__lt=check_out,
                check_out__gt=check_in,
            ).filter(active_booking_condition(now=now))
        else:
            overlapping_bookings = Booking.objects.filter(
                rental_unit=rental_unit,
                check_in__lt=check_out,
                check_out__gt=check_in,
            ).filter(active_booking_condition(now=now))

        if exclude_booking_id:
            overlapping_bookings = overlapping_bookings.exclude(
                pk=exclude_booking_id
            )

        # HOTEL: одне бронювання займає одну кімнату.
        if property_type == "HOTEL":
            max_occupied_rooms = maximum_simultaneous_occupancy(
                overlapping_bookings.only("check_in", "check_out"),
                check_in,
                check_out,
                lambda booking: 1,
            )
            return (
                max_occupied_rooms < rental_unit.rooms_count
            )

        # HOSTEL: кожен гість займає одне ліжко.
        if property_type == "HOSTEL":
            max_occupied_beds = maximum_simultaneous_occupancy(
                overlapping_bookings.only(
                    "check_in",
                    "check_out",
                    "guests",
                ),
                check_in,
                check_out,
                lambda booking: booking.guests,
            )
            return max_occupied_beds + guests <= rental_unit.rooms_count

        # APARTMENT, HOUSE, ROOM, VILLA:
        # одне бронювання на період.
        return not overlapping_bookings.exists()

    def validate(self, attrs):
        check_in = attrs.get(
            "check_in",
            self.instance.check_in if self.instance else None,
        )

        check_out = attrs.get(
            "check_out",
            self.instance.check_out if self.instance else None,
        )

        guests = attrs.get(
            "guests",
            self.instance.guests if self.instance else None,
        )

        rental_unit = attrs.get(
            "rental_unit",
            self.instance.rental_unit if self.instance else None,
        )

        if check_in and check_in < timezone.localdate():
            raise serializers.ValidationError({
                "check_in": "Check-in cannot be in the past."
            })

        if check_in and check_out and check_out <= check_in:
            raise serializers.ValidationError({
                "check_out": "Check-out must be after check-in."
            })

        if guests is not None and guests < 1:
            raise serializers.ValidationError({
                "guests": "Guests must be at least 1."
            })

        # Для HOSTEL max_guests не обмежує кількість гостей
        # в одному бронюванні, оскільки guests — це кількість ліжок.
        if (
            rental_unit
            and guests is not None
            and rental_unit.property.property_type != "HOSTEL"
            and guests > rental_unit.max_guests
        ):
            raise serializers.ValidationError({
                "guests": "Guest count exceeds rental unit capacity."
            })

        if rental_unit and not rental_unit.is_published:
            raise serializers.ValidationError({
                "rental_unit": (
                    "This rental unit is not available for booking."
                )
            })

        if (
            rental_unit
            and rental_unit.property.status != "PUBLISHED"
        ):
            raise serializers.ValidationError({
                "rental_unit": "This property is not published."
            })

        if (
            rental_unit
            and check_in
            and check_out
            and guests is not None
        ):
            is_available = self.has_availability(
                rental_unit=rental_unit,
                check_in=check_in,
                check_out=check_out,
                guests=guests,
                exclude_booking_id=(
                    self.instance.pk if self.instance else None
                ),
            )

            if not is_available:
                raise serializers.ValidationError({
                    "check_in": (
                        "No rental units are available for these dates."
                    )
                })

        return attrs

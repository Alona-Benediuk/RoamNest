from django.db import connection
from django.db.utils import NotSupportedError

from .availability import maximum_simultaneous_occupancy
from .models import Booking


ACTIVE_BOOKING_STATUSES = [
    Booking.Status.PENDING,
    Booking.Status.CONFIRMED,
]


def lock_property_booking_capacity(property_id):
    """Serialize whole-property booking checks for one Property."""
    if connection.vendor != "postgresql":
        raise NotSupportedError(
            "Property booking-capacity locks require PostgreSQL."
        )

    lock_key = f"roamnest:booking-property:{property_id}"
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            [lock_key],
        )


def _one_room(_booking):
    return 1


def _guest_count(booking):
    return booking.guests


def active_booking_capacity(rental_unit):
    """Return the booking limit used by current availability rules."""
    if rental_unit.property.property_type in ("HOTEL", "HOSTEL"):
        return rental_unit.rooms_count
    return 1


def maximum_active_booking_occupancy(
    rental_unit,
    *,
    exclude_booking_id=None,
    additional_booking=None,
):
    """Return peak active occupancy under the unit's availability rules."""
    property_type = rental_unit.property.property_type
    if property_type == "HOTEL":
        occupancy_per_booking = _one_room
    elif property_type == "HOSTEL":
        occupancy_per_booking = _guest_count
    else:
        occupancy_per_booking = _one_room

    active_bookings = Booking.objects.filter(
        rental_unit_id=rental_unit.pk,
        status__in=ACTIVE_BOOKING_STATUSES,
    )
    if exclude_booking_id is not None:
        active_bookings = active_bookings.exclude(pk=exclude_booking_id)

    bookings = list(
        active_bookings.only("check_in", "check_out", "guests")
    )
    if additional_booking is not None:
        bookings.append(additional_booking)

    if not bookings:
        return 0

    check_in = min(booking.check_in for booking in bookings)
    check_out = max(booking.check_out for booking in bookings)
    return maximum_simultaneous_occupancy(
        bookings,
        check_in,
        check_out,
        occupancy_per_booking,
    )

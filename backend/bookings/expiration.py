from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from .models import Booking


PENDING_BOOKING_TIMEOUT = timedelta(hours=48)


def booking_expires_at(booking):
    return booking.created_at + PENDING_BOOKING_TIMEOUT


def is_pending_booking_expired(booking, *, now=None):
    if booking.status != Booking.Status.PENDING:
        return False
    now = now or timezone.now()
    return now >= booking_expires_at(booking)


def is_booking_active(status, created_at, *, now=None):
    if status == Booking.Status.CONFIRMED:
        return True
    if status != Booking.Status.PENDING or created_at is None:
        return False
    now = now or timezone.now()
    return now < created_at + PENDING_BOOKING_TIMEOUT


def active_booking_condition(*, now=None):
    """ORM condition for bookings that currently reserve availability."""
    now = now or timezone.now()
    pending_cutoff = now - PENDING_BOOKING_TIMEOUT
    return Q(status=Booking.Status.CONFIRMED) | Q(
        status=Booking.Status.PENDING,
        created_at__gt=pending_cutoff,
    )

from collections import defaultdict


def maximum_simultaneous_occupancy(
    bookings,
    check_in,
    check_out,
    occupancy_per_booking,
):
    """Return peak occupancy over nights in [check_in, check_out)."""
    events = defaultdict(int)

    for booking in bookings:
        start = max(booking.check_in, check_in)
        end = min(booking.check_out, check_out)
        if start >= end:
            continue

        occupied = occupancy_per_booking(booking)
        events[start] += occupied
        events[end] -= occupied

    occupied = 0
    maximum = 0
    for night in sorted(events):
        occupied += events[night]
        if night < check_out:
            maximum = max(maximum, occupied)

    return maximum

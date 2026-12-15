from django.db import connection
from django.db.utils import NotSupportedError


def lock_property_rental_unit_publication(property_id):
    """Serialize RentalUnit publication checks for one Property."""
    if connection.vendor != "postgresql":
        raise NotSupportedError(
            "RentalUnit publication locks require PostgreSQL."
        )

    lock_key = f"roamnest:rental-unit-publication:{property_id}"
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            [lock_key],
        )

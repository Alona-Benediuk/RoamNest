from django.db.models import Prefetch

from .models import RentalUnit


def published_units():
    return RentalUnit.objects.filter(is_published=True)


def public_property_prefetches(units, prefix=""):
    return (
        Prefetch(
            prefix + "rental_units",
            queryset=units.order_by("id").prefetch_related("amenities", "images"),
        ),
        prefix + "amenities",
        prefix + "images",
        prefix + "categories",
        prefix + "policy__checkout_instructions",
    )

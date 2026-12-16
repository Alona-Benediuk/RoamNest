from django.db.models import Exists, OuterRef, Prefetch

from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import PropertyCollection, Property
from ..querysets import public_property_prefetches, published_units
from ..serializers import PropertyCollectionSerializer


class PropertyCollectionListAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        units = published_units()
        published_properties = Property.objects.filter(
            Exists(units.filter(property_id=OuterRef("pk"))),
            status=Property.Status.PUBLISHED,
        ).prefetch_related(*public_property_prefetches(units))

        collections = (
            PropertyCollection.objects
            .filter(is_active=True)
            .prefetch_related(
                Prefetch(
                    "properties",
                    queryset=published_properties,
                )
            )
            .order_by("sort_order", "name")
        )

        serializer = PropertyCollectionSerializer(
            collections,
            many=True,
        )

        return Response(serializer.data)

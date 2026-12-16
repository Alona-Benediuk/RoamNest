from django.db.models import Q, Value
from django.db.models.functions import Concat
from rest_framework import serializers
from rest_framework.generics import ListAPIView

from .models import Review
from .permissions import IsProfileAdmin
from .serializers import ReviewSerializer


class AdminReviewSerializer(ReviewSerializer):
    author = serializers.SerializerMethodField()
    property_id = serializers.IntegerField(source="booking.rental_unit.property_id", read_only=True)
    property_title = serializers.CharField(source="booking.rental_unit.property.title", read_only=True)

    class Meta(ReviewSerializer.Meta):
        fields = ReviewSerializer.Meta.fields + ["author", "property_id", "property_title"]

    def get_author(self, review):
        user = review.booking.user
        profile = getattr(user, "profile", None)
        return {
            "id": user.pk,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "avatar": profile.avatar if profile else "",
        }


class AdminReviewQuerySerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Review.Status.choices, required=False)
    property = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    overall_rating = serializers.IntegerField(min_value=1, max_value=10, required=False)
    search = serializers.CharField(required=False, allow_blank=True)
    ordering = serializers.ChoiceField(
        choices=[
            prefix + field
            for field in ("id", "created_at", "published_at", "overall_rating")
            for prefix in ("", "-")
        ],
        default="-created_at",
    )


class AdminReviewListAPIView(ListAPIView):
    permission_classes = [IsProfileAdmin]
    serializer_class = AdminReviewSerializer

    def get_queryset(self):
        params = self.request.query_params
        query = AdminReviewQuerySerializer(data=params.dict())
        for key, values in params.lists():
            if key not in query.fields or len(values) != 1:
                raise serializers.ValidationError({key: "Unknown or repeated parameter."})
        query.is_valid(raise_exception=True)
        filters = dict(query.validated_data)
        ordering = filters.pop("ordering")
        search = filters.pop("search", "")
        if "property" in filters:
            filters["booking__rental_unit__property_id"] = filters.pop("property")

        reviews = Review.objects.filter(**filters).select_related(
            "booking__user__profile", "booking__rental_unit__property",
        ).prefetch_related("images")
        if search:
            reviews = reviews.alias(author_name=Concat(
                "booking__user__first_name", Value(" "), "booking__user__last_name",
            ))
            match = Q(booking__rental_unit__property__title__icontains=search) | Q(author_name__icontains=search)
            if search.isdecimal() and len(search) <= 19 and int(search) < 2**63:
                match |= Q(pk=int(search))
            reviews = reviews.filter(match)
        return reviews.order_by(ordering, "-id")

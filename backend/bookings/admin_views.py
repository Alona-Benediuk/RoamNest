from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.generics import ListAPIView

from properties.models import Property
from reviews.permissions import IsProfileAdmin

from .models import Booking
from .serializers import BookingSerializer


class CalendarAdminPermission(IsProfileAdmin):
    message = "Only administrators can view the booking calendar."


class CalendarDateField(serializers.DateField):
    def to_internal_value(self, value):
        parsed = super().to_internal_value(value)
        if parsed.isoformat() != value:
            raise serializers.ValidationError("Expected YYYY-MM-DD.")
        return parsed


class CalendarQuerySerializer(serializers.Serializer):
    date_from = CalendarDateField()
    date_to = CalendarDateField()
    status = serializers.ChoiceField(choices=Booking.Status.choices, required=False)

    def validate(self, attrs):
        if attrs["date_from"] >= attrs["date_to"]:
            raise serializers.ValidationError({"date_to": "Must be later than date_from."})
        return attrs


class CalendarBookingSerializer(BookingSerializer):
    property_id = serializers.IntegerField(source="rental_unit.property_id", read_only=True)
    rental_unit_id = serializers.IntegerField(read_only=True)
    guest = serializers.SerializerMethodField()

    class Meta:
        model = Booking
        fields = [
            "id", "property_id", "rental_unit_id", "rental_unit_title", "guest",
            "check_in", "check_out", "guests", "status", "total_price",
        ]

    def get_guest(self, booking):
        user = booking.user
        return {"id": user.pk, "first_name": user.first_name, "last_name": user.last_name}


class AdminPropertyBookingListAPIView(ListAPIView):
    permission_classes = [CalendarAdminPermission]
    serializer_class = CalendarBookingSerializer
    pagination_class = None

    def get_queryset(self):
        property_obj = get_object_or_404(Property.objects.only("pk"), pk=self.kwargs["pk"])
        params = self.request.query_params
        query = CalendarQuerySerializer(data=params.dict())
        for key, values in params.lists():
            if key not in query.fields or len(values) != 1:
                raise serializers.ValidationError({key: "Unknown or repeated parameter."})
        query.is_valid(raise_exception=True)
        data = query.validated_data
        bookings = Booking.objects.filter(
            rental_unit__property_id=property_obj.pk,
            check_in__lt=data["date_to"],
            check_out__gt=data["date_from"],
        )
        if "status" in data:
            bookings = bookings.filter(status=data["status"])
        return bookings.select_related("user", "rental_unit").order_by("check_in", "id")

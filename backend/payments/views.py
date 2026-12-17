
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q, Sum
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from bookings.models import Booking

from .models import Payment, Payout, PaymentMethod
from .serializers import (
    PaymentSerializer,
    PayoutSerializer,
    PaymentMethodSerializer,
    is_default_payment_method_conflict,
)


def is_guest(user):
    profile = getattr(user, "profile", None)
    return profile is not None and profile.role == "USER"


def is_owner(user):
    profile = getattr(user, "profile", None)
    return profile is not None and profile.role == "OWNER"


class PaymentDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        payment = (
            Payment.objects
            .select_related("booking")
            .filter(pk=pk)
            .first()
        )

        if payment is None:
            return Response(
                {"detail": "Payment not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if payment.booking.user_id != request.user.id:
            return Response(
                {"detail": "You cannot view this payment."},
                status=status.HTTP_403_FORBIDDEN,
            )

        return Response(PaymentSerializer(payment).data)


class OwnerFinanceSummaryAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not is_owner(request.user):
            return Response(
                {"detail": "Only property owners can view finance data."},
                status=status.HTTP_403_FORBIDDEN,
            )

        payouts = Payout.objects.filter(
            payment__booking__rental_unit__property__owner=request.user,
            payment__currency=Payment.Currency.UAH,
            status__in=[
                Payout.Status.EXPECTED,
                Payout.Status.PAID,
            ],
        )
        historical_usd = Payout.objects.filter(
            payment__booking__rental_unit__property__owner=request.user,
            payment__currency=Payment.Currency.USD,
            status__in=[Payout.Status.EXPECTED, Payout.Status.PAID],
        )

        totals = payouts.aggregate(
            total_revenue=Sum("gross_amount"),
            total_commission=Sum("commission_amount"),
            total_taxes=Sum("taxes_amount"),
            total_net=Sum("net_amount"),
        )

        expected_amount = payouts.filter(
            status=Payout.Status.EXPECTED
        ).aggregate(total=Sum("net_amount"))["total"] or Decimal("0.00")

        paid_amount = payouts.filter(
            status=Payout.Status.PAID
        ).aggregate(total=Sum("net_amount"))["total"] or Decimal("0.00")

        properties = payouts.values(
            property_id=F("payment__booking__rental_unit__property_id"),
            property_title=F("payment__booking__rental_unit__property__title"),
        ).annotate(
            bookings_count=Count("id"),
            gross_revenue=Sum("gross_amount"),
            commission_amount=Sum("commission_amount"),
            total_net_amount=Sum("net_amount"),
            expected_amount=Sum(
                "net_amount",
                filter=Q(status=Payout.Status.EXPECTED),
                default=Decimal("0.00"),
            ),
            paid_amount=Sum(
                "net_amount",
                filter=Q(status=Payout.Status.PAID),
                default=Decimal("0.00"),
            ),
        ).order_by("-gross_revenue")

        usd_totals = historical_usd.aggregate(
            total_revenue=Sum("gross_amount"),
            total_net=Sum("net_amount"),
        )

        return Response({
            "total_revenue": totals["total_revenue"] or Decimal("0.00"),
            "total_commission": totals["total_commission"] or Decimal("0.00"),
            "total_taxes": totals["total_taxes"] or Decimal("0.00"),
            "total_net": totals["total_net"] or Decimal("0.00"),
            "expected_payouts": expected_amount,
            "paid_out": paid_amount,
            "currency": Payment.Currency.UAH,
            "historical_usd": {
                "total_revenue": usd_totals["total_revenue"] or Decimal("0.00"),
                "total_net": usd_totals["total_net"] or Decimal("0.00"),
                "currency": Payment.Currency.USD,
                "payouts_count": historical_usd.count(),
            },
            "properties": list(properties),
        })


class PaymentMethodListCreateAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not is_guest(request.user):
            return Response(
                {"detail": "Only guests can manage payment methods."},
                status=status.HTTP_403_FORBIDDEN,
            )

        payment_methods = PaymentMethod.objects.filter(
            user=request.user
        )

        serializer = PaymentMethodSerializer(
            payment_methods,
            many=True,
        )

        return Response(serializer.data)

    def post(self, request):
        if not is_guest(request.user):
            return Response(
                {"detail": "Only guests can manage payment methods."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = PaymentMethodSerializer(
            data=request.data,
            context={"request": request},
        )

        if serializer.is_valid():
            payment_method = serializer.save()
            return Response(
                PaymentMethodSerializer(payment_method).data,
                status=status.HTTP_201_CREATED,
            )

        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST,
        )


class PaymentMethodSetDefaultAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not is_guest(request.user):
            return Response(
                {"detail": "Only guests can manage payment methods."},
                status=status.HTTP_403_FORBIDDEN,
            )

        with transaction.atomic():
            get_user_model().objects.select_for_update().get(
                pk=request.user.pk
            )

            payment_method = (
                PaymentMethod.objects
                .select_for_update()
                .filter(pk=pk, user=request.user)
                .first()
            )

            if payment_method is None:
                return Response(
                    {"detail": "Payment method not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if payment_method.status != PaymentMethod.Status.VERIFIED:
                return Response(
                    {"detail": "Only verified cards can be set as default."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                with transaction.atomic():
                    PaymentMethod.objects.filter(
                        user=request.user,
                        is_default=True,
                    ).update(is_default=False)

                    payment_method.is_default = True
                    payment_method.save(update_fields=["is_default"])
            except IntegrityError as error:
                if is_default_payment_method_conflict(error):
                    return Response(
                        {
                            "detail": (
                                "A default payment method already exists. "
                                "Retry the request."
                            )
                        },
                        status=status.HTTP_409_CONFLICT,
                    )
                raise

        return Response(PaymentMethodSerializer(payment_method).data)


class PaymentMethodDeleteAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        if not is_guest(request.user):
            return Response(
                {"detail": "Only guests can manage payment methods."},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            with transaction.atomic():
                payment_method = PaymentMethod.objects.select_for_update().filter(
                    pk=pk,
                    user=request.user,
                ).first()

                if payment_method is None:
                    return Response(
                        {"detail": "Payment method not found."},
                        status=status.HTTP_404_NOT_FOUND,
                    )

                was_default = payment_method.is_default

                payment_method.delete()

                if was_default:
                    next_card = PaymentMethod.objects.select_for_update().filter(
                        user=request.user,
                        status=PaymentMethod.Status.VERIFIED,
                    ).order_by("-created_at", "-pk").first()

                    if next_card:
                        next_card.is_default = True
                        next_card.save(update_fields=["is_default"])
        except ProtectedError:
            return Response(
                {
                    "detail": (
                        "This payment method cannot be deleted because it is "
                        "used in existing payments."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        return Response(status=status.HTTP_204_NO_CONTENT)


class OwnerPayoutListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not is_owner(request.user):
            return Response(
                {"detail": "Only property owners can view payout history."},
                status=status.HTTP_403_FORBIDDEN,
            )

        payouts = (
            Payout.objects
            .filter(
                payment__booking__rental_unit__property__owner=request.user
            )
            .select_related(
                "payment",
                "payment__booking",
                "payment__booking__rental_unit",
                "payment__booking__rental_unit__property",
            )
        )

        serializer = PayoutSerializer(payouts, many=True)
        return Response(serializer.data)

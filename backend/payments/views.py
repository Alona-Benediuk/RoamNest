
import uuid
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.db import transaction
from django.db.models import Count, F, Q, Sum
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
)


def is_guest(user):
    profile = getattr(user, "profile", None)
    return profile is not None and profile.role == "USER"


def is_owner(user):
    profile = getattr(user, "profile", None)
    return profile is not None and profile.role == "OWNER"


def create_payout_for_payment(payment):
    commission_rate = Decimal("3.00")
    gross_amount = payment.amount

    commission_amount = (
        gross_amount * commission_rate / Decimal("100")
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    taxes_amount = Decimal("0.00")
    net_amount = gross_amount - commission_amount - taxes_amount

    payout, created = Payout.objects.get_or_create(
        payment=payment,
        defaults={
            "gross_amount": gross_amount,
            "commission_rate": commission_rate,
            "commission_amount": commission_amount,
            "taxes_amount": taxes_amount,
            "net_amount": net_amount,
        },
    )

    return payout


class BookingPaymentCreateAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, booking_id):
        if not is_guest(request.user):
            return Response(
                {"detail": "Only guests can create payments."},
                status=status.HTTP_403_FORBIDDEN,
            )

        with transaction.atomic():
            booking = (
                Booking.objects
                .select_for_update()
                .filter(pk=booking_id)
                .first()
            )

            if booking is None:
                return Response(
                    {"detail": "Booking not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if booking.user_id != request.user.id:
                return Response(
                    {"detail": "You can only pay for your own bookings."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            if booking.status != Booking.Status.CONFIRMED:
                return Response(
                    {
                        "detail": "Only confirmed bookings can be paid.",
                        "booking_status": booking.status,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if booking.total_price <= 0:
                return Response(
                    {"detail": "Invalid booking amount."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if Payment.objects.filter(
                booking=booking,
                status=Payment.Status.PAID,
            ).exists():
                return Response(
                    {"detail": "This booking is already paid."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Якщо є незавершена спроба оплати,
            # повертаємо її замість створення дубліката.
            pending_payment = (
                Payment.objects
                .filter(
                    booking=booking,
                    status=Payment.Status.PENDING,
                )
                .order_by("-created_at")
                .first()
            )

            if pending_payment:
                return Response(
                    PaymentSerializer(pending_payment).data,
                    status=status.HTTP_200_OK,
                )

            payment = Payment.objects.create(
                booking=booking,
                amount=booking.total_price,
            )

        return Response(
            PaymentSerializer(payment).data,
            status=status.HTTP_201_CREATED,
        )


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


class MockPaymentResultAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        # Імітація платежів доступна тільки в режимі розробки.
        if not settings.DEBUG:
            return Response(
                {"detail": "Mock payments are disabled."},
                status=status.HTTP_404_NOT_FOUND,
            )

        result = request.data.get("result")

        if result not in ("SUCCESS", "FAILED"):
            return Response(
                {"detail": "Result must be SUCCESS or FAILED."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            payment = (
                Payment.objects
                .select_for_update()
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
                    {"detail": "You cannot process this payment."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            target_status = (
                Payment.Status.PAID
                if result == "SUCCESS"
                else Payment.Status.FAILED
            )

            # Повторний однаковий запит не створює нову транзакцію.
            if payment.status == target_status:
                if result == "SUCCESS":
                    create_payout_for_payment(payment)

                return Response(PaymentSerializer(payment).data)

            if payment.status != Payment.Status.PENDING:
                return Response(
                    {
                        "detail": "Payment cannot be processed in its current status.",
                        "current_status": payment.status,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if payment.booking.status != Booking.Status.CONFIRMED:
                return Response(
                    {
                        "detail": "Booking is no longer confirmed.",
                        "booking_status": payment.booking.status,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if result == "SUCCESS":
                payment.status = Payment.Status.PAID
                payment.transaction_id = uuid.uuid4()
                payment.paid_at = timezone.now()
                payment.failure_reason = ""
            else:
                payment.status = Payment.Status.FAILED
                payment.failure_reason = "Mock payment failed."

            payment.save(
                update_fields=[
                    "status",
                    "transaction_id",
                    "paid_at",
                    "failure_reason",
                    "updated_at",
                ]
            )
            if result == "SUCCESS":
                create_payout_for_payment(payment)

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
            payment__booking__rental_unit__property__owner=request.user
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

        return Response({
            "total_revenue": totals["total_revenue"] or Decimal("0.00"),
            "total_commission": totals["total_commission"] or Decimal("0.00"),
            "total_taxes": totals["total_taxes"] or Decimal("0.00"),
            "total_net": totals["total_net"] or Decimal("0.00"),
            "expected_payouts": expected_amount,
            "paid_out": paid_amount,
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

            PaymentMethod.objects.filter(
                user=request.user,
                is_default=True,
            ).update(is_default=False)

            payment_method.is_default = True
            payment_method.save(update_fields=["is_default"])

        return Response(PaymentMethodSerializer(payment_method).data)


class PaymentMethodDeleteAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        if not is_guest(request.user):
            return Response(
                {"detail": "Only guests can manage payment methods."},
                status=status.HTTP_403_FORBIDDEN,
            )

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
                ).order_by("-created_at").first()

                if next_card:
                    next_card.is_default = True
                    next_card.save(update_fields=["is_default"])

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
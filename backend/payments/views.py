
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from bookings.models import Booking

from .models import Payment
from .serializers import PaymentSerializer


def is_guest(user):
    profile = getattr(user, "profile", None)
    return profile is not None and profile.role == "USER"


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

        return Response(PaymentSerializer(payment).data)

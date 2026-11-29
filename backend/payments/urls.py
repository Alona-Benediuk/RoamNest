
from django.urls import path

from .views import (
    BookingPaymentCreateAPIView,
    PaymentDetailAPIView,
    MockPaymentResultAPIView,
    OwnerFinanceSummaryAPIView,
    OwnerPayoutListAPIView,
)


urlpatterns = [
    path(
        "bookings/<int:booking_id>/payments/",
        BookingPaymentCreateAPIView.as_view(),
        name="booking-payment-create",
    ),
    path(
        "payments/<int:pk>/",
        PaymentDetailAPIView.as_view(),
        name="payment-detail",
    ),
    path(
        "payments/<int:pk>/mock-result/",
        MockPaymentResultAPIView.as_view(),
        name="mock-payment-result",
    ),
    path(
        "owner/finance/summary/",
        OwnerFinanceSummaryAPIView.as_view(),
        name="owner-finance-summary",
    ),
    path(
        "owner/finance/payouts/",
        OwnerPayoutListAPIView.as_view(),
        name="owner-payout-list",
    ),
]

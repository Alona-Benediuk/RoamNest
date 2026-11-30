
from django.urls import path

from .views import (
    PaymentDetailAPIView,
    OwnerFinanceSummaryAPIView,
    OwnerPayoutListAPIView,
    PaymentMethodListCreateAPIView,
    PaymentMethodSetDefaultAPIView,
    PaymentMethodDeleteAPIView,
)


urlpatterns = [
    path(
        "payments/<int:pk>/",
        PaymentDetailAPIView.as_view(),
        name="payment-detail",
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
    path(
        "payment-methods/",
        PaymentMethodListCreateAPIView.as_view(),
        name="payment-method-list-create",
    ),
    path(
        "payment-methods/<int:pk>/set-default/",
        PaymentMethodSetDefaultAPIView.as_view(),
        name="payment-method-set-default",
    ),
    path(
        "payment-methods/<int:pk>/",
        PaymentMethodDeleteAPIView.as_view(),
        name="payment-method-delete",
    ),
]

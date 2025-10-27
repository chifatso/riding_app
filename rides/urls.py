from django.urls import path
from .views import RideRequestView, AvailableRidesView, AcceptRideView, UpdateDriverLocationView, TrackRideView, CompleteRideView, CancelRideView, RiderRideHistoryView, DriverRideHistoryView, RideFeedbackView, CalculateRideFareView, RidePaymentView, DriverEarningsSummaryView, DriverAvailabilityView, NearbyDriversView, AdminRideHistoryView, TripReceiptView

urlpatterns = [
    path("request/", RideRequestView.as_view(), name = "ride_request"),
    path("available/", AvailableRidesView.as_view(), name = "ride_available"),
    path("accept/<int:ride_id>/", AcceptRideView.as_view(), name = "ride_accept"),
    path("update-location/", UpdateDriverLocationView.as_view(), name = "update_driver_location"),
    path("track/<int:ride_id>/", TrackRideView.as_view(), name = "track_ride"),
    path("complete/<int:ride_id>/", CompleteRideView.as_view(), name = "complete-ride"),
    path("cancel/<int:ride_id>/", CancelRideView.as_view(), name = "cancel-ride"),
    path("rider/history/", RiderRideHistoryView.as_view(), name = "rider-history"),
    path("driver/history/", DriverRideHistoryView.as_view(), name = "driver-history"),
    path("feedback/<int:ride_id>/", RideFeedbackView.as_view(), name = "ride-feedback"),
    path('calculate-fare/<int:ride_id>/', CalculateRideFareView.as_view(), name='calculate-fare'),
    path('payment/<int:ride_id>/', RidePaymentView.as_view(), name = "ride-payment"),
    path('driver/earnings/', DriverEarningsSummaryView.as_view(), name = "driver-earnings"),
    path('driver/availability/', DriverAvailabilityView.as_view(), name = "driver-availability"),
    path('rider/nearby-drivers/', NearbyDriversView.as_view(), name = 'nearby-drivers'),
    path('admin/ride-history/', AdminRideHistoryView.as_view(), name = "admin-ride-history"),
    path('receipt/<int:ride_id>', TripReceiptView.as_view(), name = "receipt-request"),
]
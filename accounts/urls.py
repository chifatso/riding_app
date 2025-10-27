from django.urls import path
from .views import RiderRegistrationView, DriverRegistrationView, SecureTestView
from rest_framework_simplejwt.views import (
    TokenObtainPairView, # For Login
    TokenRefreshView, # For refreshing expired access tokens
)

urlpatterns = [
    path("register/rider/", RiderRegistrationView.as_view(), name="register_rider"),
    path("register/driver/", DriverRegistrationView.as_view(), name="register_driver"),
    path("token/", TokenObtainPairView.as_view(), name="token_obtain_pair"), # Logon endpoint: returns access + refresh tokens
    path("token/refresh/", TokenRefreshView.as_view(), name="token_refresh"), # Refresh endpoint: returns new access token using refresh token
    path("secure/", SecureTestView.as_view(), name = "secure_test"),

]

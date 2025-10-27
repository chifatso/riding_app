from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from django.utils import timezone
from .models import Ride, RideFeedback
from accounts.models import Driver
from .serializers import RideRequestSerializer, RideSerializer, DriverLocationUpdateSerializer, DriverLocationSerializer, RideFeedbackSerializer, RideFareSerializer, RidePaymentSerializer, DriverEarningsSummarySerializer, DriverAvailabilitySerializer, NearbyDriverSerializer, AdminRideHistorySerializer, TripReceiptSerializer
from rest_framework.pagination import PageNumberPagination
from django.shortcuts import get_object_or_404



class RideRequestView(APIView):
    """
    POST /api/ride/request/
    Only riders may call this endpoint to create a new ride (status = REQUESTED)
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        # Ensure user is a rider
        if not hasattr(request.user, "rider_profile"):
            return Response({"detail":"Only riders may request rides."}, status = status.HTTP_403_FORBIDDEN)
        
        serializer = RideRequestSerializer(data = request.data, context = {"request":request})
        if serializer.is_valid():
            ride = serializer.save()
            return Response(RideSerializer(ride).data, status = status.HTTP_201_CREATED)
        return Response(serializer.errors, status = status.HTTP_400_BAD_REQUEST)
    
class AvailableRidesView(APIView):
    """
    GET /api/ride/available/
    Drivers call this to see unassigned REQUESTED rides.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not hasattr(request.user, "driver_profile"):
            return Response({"detail":"Only drivers may view available rides"}, status = status.HTTP_403_FORBIDDEN)
        
        #Simply listing all of the REQUESTED rides without assigned drivers
        rides = Ride.objects.filter(status = Ride.REQUESTED, driver__isnull = True)
        serializer = RideSerializer(rides, many = True)
        return Response(serializer.data)
    
class AcceptRideView(APIView):
    """
    POST /api/ride/accept/<ride_id>/
    Driver accepts existing requested ride.
    Must ensure atomicity so that two drivers cannot accept the same ride
    We'll do an atomic DB update : success only when the ride is REQUESTED and driver is null.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, ride_id):
        # Ensure the user is a driver
        if not hasattr(request.user, "driver_profile"):
            return Response({"detail":"Only drivers may accept rides"}, status = status.HTTP_403_FORBIDDEN)
        
        driver = request.user.driver_profile

        # Attempt atomic update this prevents race condition
        rows_updated = Ride.objects.filter(
            id = ride_id,
            status = Ride.REQUESTED,
            driver__isnull = True
        ).update(
            driver_id = driver.pk, #assign driver_id (atomic SQL update)
            status = Ride.ONGOING,
            updated_at = timezone.now()
        )

        if rows_updated == 0:
            # No rows updated: ride may exist, not be REQUESTED or already assigned
            return Response({"detail":"Ride already accepted or not available."}, status = status.HTTP_400_BAD_REQUEST)
        
        # fetch the updated ride to return data
        ride = Ride.objects.get(pk = ride_id)
        return Response(RideSerializer(ride).data, status = status.HTTP_200_OK)
    
class UpdateDriverLocationView(APIView):
    """
    POST /api/ride/update-location/
    Allows a logged-in driver to send in their GPS coordinates
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        # Ensure logged in user is a driver
        try:
            driver = request.user.driver_profile
        except Driver.DoesNotExist:
            return Response({"error": "Only drivers can update the location"}, status = 403)
        
        serializer = DriverLocationUpdateSerializer(data = request.data)
        if serializer.is_valid():
            serializer.update(driver, serializer.validated_data)
            return Response({"message": "Location updated succesfully"}, status = 200)
        return Response(serializer.errors, status = 400)
    
class TrackRideView(APIView):
    """
    GET /api/ride/track/<ride_id>/
    Allows a rider to track the drivers current location for ongoing ride
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, ride_id):
        try:
            ride = Ride.objects.get(id = ride_id)
        except Ride.DoesNotExist:
            return Response({"error":"Ride not found"}, status = 404)
        
        # Ensure the logged in user is the rider or the driver for this ride
        if hasattr(request.user, "rider_profile") and ride.rider.user != request.user:
            return Response({"error":"You are not allowed to view this ride."}, status = 403)
        elif hasattr(request.user, "driver_profile") and ride.driver.user != request.user:
            return Response({"error": "You are not allowed to view this ride."}, status = 403)
        
        # Ensure the ride is ongoing before sharing location
        if ride.status != Ride.ONGOING:
            return Response({"error":"Ride is not active."}, status = 400)
        
        # If the driver hasn't updated their location yet
        if not ride.driver or not ride.driver.current_latitude or not ride.driver.current_longitude:
            return Response({"error":"Driver location not available yet."}, status = 404)
        
        serializer = DriverLocationSerializer(ride)
        return Response(serializer.data, status = 200)

# DRIVER - COMPLETE RIDE
class CompleteRideView(APIView):
    """
    Allows a driver to mark a ride as completed.
    Rules:
    -Only assigned driver can complete the ride.
    -Ride must currently be ongoing.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, ride_id):
        try:
            # Get the ride by ID
            ride = Ride.objects.get(id = ride_id)
        except Ride.DoesNotExist:
            return Response({"error": "Ride not found"}, status = status.HTTP_404_NOT_FOUND)
        
        # Ensure only the assigned driver can complete the ride
        if not hasattr(request.user, "driver_profile"):
            return Response({"error": "Only drivers can complete rides."}, status = status.HTTP_403_FORBIDDEN)
        
        if ride.driver != request.user.driver_profile:
            return Response({"error": "You are not the assigned driver for this ride"}, status = status.HTTP_403_FORBIDDEN)
        
        # Ensure the ride is ONGOING before marking it completed
        if ride.status != "ONGOING":
            return Response({"error":"Only ongoing rides can be marked as completed."}, status = status.HTTP_400_BAD_REQUEST)
        
        # Mark ride as completed
        ride.status = "COMPLETED"
        ride.save()

        return Response({"message": "Ride marked as completed"}, status = status.HTTP_200_OK)
    
# RIDER -CANCEL RIDE
class CancelRideView(APIView):
    """
    Allows a rider to cancel a ride.
    Rules:
    -Only the rider who booked it can cancel.
    -Ride must still be in REQUESTED state.
    """

    permission_classes = [IsAuthenticated]
    def post(self, request, ride_id):
        try:
            # Get ride by ID
            ride = Ride.objects.get(id = ride_id)
        except Ride.DoesNotExist:
            return Response({"error": "Ride not found"}, status = status.HTTP_404_NOT_FOUND)
        
        # Ensure only the rider who booked it can cancel
        if not hasattr(request.user, "rider_profile"):
            return Response({"error": "Only riders can cancel rides."}, status = status.HTTP_403_FORBIDDEN)
        
        if ride.rider != request.user.rider_profile:
            return Response({"error": "Only rider who booked the ride can cancel it."}, status = status.HTTP_403_FORBIDDEN)
        
        # Ride must be in REQUESTED
        if ride.status != "REQUESTED":
            return Response({"error": "Ride can only be cancelled if it has been requested."}, status = status.HTTP_400_BAD_REQUEST)
        
        # Mark ride as cancelled
        ride.status = "CANCELLED"
        ride.save()
        return Response({"message": "Ride cancelled successfully."}, status = status.HTTP_200_OK)
    
# Rider Ride History View
class RiderRideHistoryView(APIView):
    """
    Returns all past rides (COMPLETED or CANCELLED) for the currently authenticated rider.
    Supports pagination (10 rides per page)
    """
    permission_classes = [IsAuthenticated]
    def get(self, request):
        # Ensure the logged in user has a rider profile
        if not hasattr(request.user, "rider_profile"):
            return Response({"error": "Only riders can view history."}, status = status.HTTP_403_FORBIDDEN)
        
        # Filter rides for rider where status is COMPLETED or CANCELLED
        rides = Ride.objects.filter(
            rider = request.user.rider_profile,
            status__in = ["COMPLETED", "CANCELLED"]
        ).order_by("-requested_at")

        # Paginate results
        paginator = PageNumberPagination()
        paginated_rides = paginator.paginate_queryset(rides, request)

        # Serialize paginated data
        serializer = RideSerializer(paginated_rides, many = True)
        return paginator.get_paginated_response(serializer.data)
    
# Driver Ride History View
class DriverRideHistoryView(APIView):
    """
    Returns all past rides (COMPLETED or CANCELLED) for the currently authenticated driver.
    Supports pagination (10 rides per page)
    """
    permission_classes = [IsAuthenticated]
    def get(self, request):
        # Ensure the logged in user has a driver profile
        if not hasattr(request.user, "driver_profile"):
            return Response({"error": "Only drivers can view history."}, status = status.HTTP_403_FORBIDDEN)
        
        # Filter rides for driver where status is COMPLETED or CANCELLED
        rides = Ride.objects.filter(
            driver = request.user.driver_profile,
            status__in = ["COMPLETED", "CANCELLED"]
        ).order_by("-requested_at")

        # Paginate results
        paginator = PageNumberPagination()
        paginated_rides = paginator.paginate_queryset(rides, request)

        # Serialize paginated data
        serializer = RideSerializer(paginated_rides, many = True)
        return paginator.get_paginated_response(serializer.data)
    
class RideFeedbackView(APIView):
    """
    API endpoint that allows riders and drivers to leave feedback on a completed ride.
    Only users involved in the ride can submit feedback.
    POST /api/ride/feedback/<ride_id>/
    """
    # JWT-protected-only logged-in users can access
    permission_classes = [IsAuthenticated]

    def post(self, request, ride_id):
        """
        Handle POST requests for submitting feedback.
        """
        # Fetch ride object or return 404 if invalid
        ride = get_object_or_404(Ride, id = ride_id)

        # Ensure the ride is completed before feedback
        if ride.status != "COMPLETED":
            return Response(
                {"error": "Ride is not completed yet."},
                status = status.HTTP_400_BAD_REQUEST
            )
        
        user = request.user

        # Determine whether the user is a driver or rider for this ride
        if hasattr(user, 'driver_profile') and ride.driver == user.driver_profile:
            is_driver = True
        elif hasattr(user, 'rider_profile') and ride.rider == user.rider_profile:
            is_driver = False
        else:
            # User not linked to this ride
            return Response(
                {"error": "You are not authorized to leave feedback for this ride."},
                status = status.HTTP_403_FORBIDDEN
            )
        
        # Check if feedback already exists from this user type
        if RideFeedback.objects.filter(ride = ride, is_driver = is_driver).exists():
            return Response(
                {"error": "You have already submitted feedback for this ride."},
                status = status.HTTP_400_BAD_REQUEST
            )
        
        # Pass context to serializer (ride + request for user info)
        serializer = RideFeedbackSerializer(
            data = request.data,
            context = {'request': request, 'ride':ride}
        )

        # Validate input
        if serializer.is_valid():
            serializer.save() # Calls create() from the serializer
            return Response(
                {"message": "Feedback submitted successfully."},
                status = status.HTTP_201_CREATED
            )
        
        # Handle validation errors (rating out of range, etc.)
        return Response(serializer.errors, status = status.HTTP_400_BAD_REQUEST)
    
# Calculate and store RideFare - View
class CalculateRideFareView(APIView):
    """
    This API endpoint calculates and stores the fare for a completed ride.
    URL: POST /api/ride/calculate-fare/<ride_id>/
    Access: Authenticated users (driver, rider, or admin)
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, ride_id):
        """
        Called when the ride is marked as COMPLETED.
        It calculates and saves the fare using the RideFareSerailizer
        """
        # Fetch the ride using ride_id, or return 404 if not found
        ride = get_object_or_404(Ride, id = ride_id)

        # Ensure only authorized users can access this ride's data
        user = request.user
        if not (user == ride.driver or user == ride.rider or user.is_staff):
            return Response(
                {"message": "You do not have permisssion to calculate fare for this ride."},
                status = status.HTTP_403_FORBIDDEN
            )
        
        # Ensure the ride is completed before calculating fare
        if ride.status != "COMPLETED":
            return Response(
                {"message": "Ride must be completed before fare calculation."},
                status = status.HTTP_400_BAD_REQUEST
            )
        
        # Prevent recalculation if fare already exists
        if ride.fare is not None:
            return Response(
                {"message": "Fare already set."},
                status = status.HTTP_400_BAD_REQUEST
            )
        
        # Use the serializer to calculate and store fare 
        serializer = RideFareSerializer(ride, context = {"request": request})
        serializer.calculate_and_save_fare()

        # Return the fare and a success message 
        return Response(
            {
                "fare": float(ride.fare),
                "message": "Fare calculated and saved."
            },
            status = status.HTTP_200_OK
        )
    

class RidePaymentView(APIView):
    """
    View to mark a ride as paid or unpaid.
    Handles secure payment status updates and ensures only the ride's driver or the rider can perform the action
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, ride_id):
        """
        POST /api/ride/payment/<ride_id>/
        """
        # Step 1: Retrieve ride or return 404 if not found
        ride = get_object_or_404(Ride, id = ride_id)

        # Step 2: Check if user is part of this ride (either driver or rider)
        user = request.user
        if not (
            hasattr(user, 'rider_profile') and ride.rider == user.rider_profile
        ) and not (
            hasattr(user, 'driver_profile') and ride.driver == user.driver_profile
        ):
            return Response(
                {"error": "You are not authorized to update payment for this ride."},
                status = status.HTTP_403_FORBIDDEN
            )
        
        # Step 3: Pass ride context to serializer for validation
        serializer = RidePaymentSerializer(
            instance = ride,
            data = request.data,
            context = {'request':request, 'ride':ride},
            partial = True
        )

        # Step 4: Validate the input
        if not serializer.is_valid():
            return Response(serializer.errors, status = status.HTTP_400_BAD_REQUEST)
        
        # Step 5: Save the changes (mark-ride as paid/ unpaid)
        serializer.save()

        # Step 6: Return user-friendly success message
        return Response(
            {
                "message": "Payment marked as complete.",
                "status": serializer.validated_data.get("payment_status"),
                "method": serializer.validated_data.get("payment_method"),
            },
            status = status.HTTP_200_OK
        )
    
class DriverEarningsSummaryView(APIView):
    """
    API endpoint for drivers to fetch their weekly earnings summary.
    URL: GET /api/driver/earnings/
    This view:
    -Uses DriverEariningsSerializer to calculate total rides, total earnings, etc
    -Ensures only authenticated drivers can access
    -Returns structured JSON data for dashboards or analytics
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user

        # Check user is a driver (If you store role info in the user model)
        if not hasattr(user, 'is_driver') or not user.is_driver:
            return Response(
                {
                    "error": "Access denied. Only drivers can view earnings summary"
                    
                }, status = status.HTTP_403_FORBIDDEN
            )
        
        # Fetch only this driver's rides that are completed and paid
        now = timezone.now()
        week_ago = now - timezone.timedelta(days = 7)

        rides = Ride.objects.filter(
            driver = user,
            status = "COMPLETED",
            payment_status = "PAID",
            completed_at__gte = week_ago
        )

        # Serialize earnings summary using the serializer
        serializer = DriverEarningsSummarySerializer(rides, many = True)

        summary = DriverEarningsSummarySerializer.get_summary(rides)

        return Response(summary, status = status.HTTP_200_OK)
    
class DriverAvailabilityView(APIView):
    """
    API endpoint that allows drivers toggle their availability.

    URL: POST /api/driver/availability/
    Permissions: Authenticated Drivers Only.
    """
    permissions_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user

        # Ensure this user is a driver
        if not hasattr(user, "driver_profile"):
            return Response(
                {"error": "You must have a drivers profile to update availabilty."},
                status = status.HTTP_403_FORBIDDEN
            )
        
        # Get the driver instance linked to the user
        driver = user.driver_profile

        # Pass the driver instance and data to the serializer
        serializer = DriverAvailabilitySerializer(
            driver,
            data = request.data,
            partial = True,
            context = {"request": request}

        )

        # Validate data
        if serializer.is_valid():
            serializer.save() # Updates the is_available field
            return Response(
                {
                    "message": "Availabilty updated succesfully.",
                    "is_available": serializer.data["is_available"]
                },
                status = status.HTTP_200_OK
            )
        
        # If data invalid, return validation errors
        return Response(serializer.errors, status = status.HTTP_400_BAD_REQUEST)
    
class NearbyDriversView(APIView):
    """
    API endpoint for fetching nearby available drivers according to riders pickup location.
    POST /api/rider/nearby-drivers/
    """
    permission_classes = [IsAuthenticated] # Only logged in users can access it

    def post(self, request):
        """ Handles POST request for finding near available drivers according to riders pickup location"""

        # Validate incoming latitude and longitude
        serializer = NearbyDriverSerializer(data = request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status = status.HTTP_400_BAD_REQUEST)
        
        # Ensuring the requesting user is a rider (not a driver)
        user = request.user
        if hasattr(user, "driver"):
            return Response(
                {"error": "Only riders can access this endpoint."},
                status = status.HTTP_403_FORBIDDEN
            )
        
        # Call serializer logic to find nearby available drivers
        nearby_drivers = serializer.find_nearby_drivers()

        # Handle when no drivers are found
        if not nearby_drivers:
            return Response(
                {"message": "No available drivers nearby at this moment."},
                status = status.HTTP_200_OK
            )
        
        # Return the list of nearby drivers
        return Response(nearby_drivers, status=status.HTTP_200_OK)
    
class AdminRideHistoryView(APIView):
    """
    API endpoint for fetching ride history with filters for admin users.
    GET /api/admin/ride-history/
    """
    permission_classes = [IsAuthenticated, IsAdminUser] # Only admin users can access

    def get(self, request):
        """ Handles get requests to retrieve filtered ride history for admin."""

        # Extract query parameters from request
        query_params = {
            "start_date": request.query_params.get("start_date"),
            "end_date": request.query_params.get("end_date"),
            "status": request.query_params.get("status"),
            "driver_id": request.query_params.get("driver_id"),
        }

        # Pass them in the serializer for validation
        serializer = AdminRideHistorySerializer(data = query_params)

        if not serializer.is_valid():
            return Response(serializer.errors, status = status.HTTP_400_BAD_REQUEST)
        
        # Use the serializer method to get filtered rides
        ride_data = serializer.get_filtered_rides()

        # Handle no results found
        if not ride_data:
            return Response(
                {"message": "No rides found for given response."},
                status = status.HTTP_200_OK
            )
        
        # Return succesful response
        return Response(ride_data, status = status.HTTP_200_OK)
    
class TripReceiptView(APIView):
    """
    API View for retrieving trip receipt for a specific completed ride.
    Accessible to the rider who booked the ride and assigned driver only.
    """
    permission_classes = [IsAuthenticated] # Only logged in users can have access

    def get(self, request, ride_id):

        # Try fetching the ride by Id
        try:
            ride = Ride.objects.get(id = ride_id)
        except Ride.DoesNotExist:
            return Response(
                {"error": "Ride not found."},
                status = status.HTTP_404_NOT_FOUND
            )
        
        # Restrict access to only rider or driver associated with the ride
        user = request.user
        if not(
            (hasattr(user, "rider") and ride.rider == user.rider) or (hasattr(user, "driver") and ride.driver == user.driver)
        ):
            return Response(
                {"error": "You do not have permission to view this receipt."},
                status = status.HTTP_403_FORBIDDEN
            )
        
        # Ensure ride is completed before generating a receipt
        if ride.status != "COMPLETED":
            return Response(
                {"error": "You do not have permission to view this receipt."},
                status = status.HTTP_400_BAD_REQUEST
            )
        
        # Use serializers logic to generate structured receipt
        receipt_data = TripReceiptSerializer.generate_receipt(ride.id)

        # Return the receipt as a clean JSOn response
        return Response(receipt_data, status = status.HTTP_200_OK)

            


    
    

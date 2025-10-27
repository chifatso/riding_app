from rest_framework import serializers
from .models import Ride, RideFeedback
from math import radians, sin, cos, sqrt, atan2
from decimal import Decimal
from django.utils import timezone
from datetime import timedelta
from django.db.models import Sum, Count, Avg
from accounts.models import Driver
from datetime import datetime


class RideRequestSerializer(serializers.ModelSerializer):
    """
    Serializer used by Riders to request a ride.
    rider is populated from request.user in the view (not from input).
    """
    class Meta:
        model = Ride
        fields = [
            "id",
            "pickup_address",
            "dropoff_address",
            "pickup_lat",
            "pickup_lng",
            "dropoff_lat",
            "dropoff_lng",
        ]

    def create(self, validated_data):
        # Rider is set in the view via context
        rider = self.context["request"].user.rider_profile
        return Ride.objects.create(rider = rider, **validated_data)
    
class RideSerializer(serializers.ModelSerializer):
    """Full read serializer for rides (returned to drivers or riders)"""
    rider_username = serializers.CharField(source = "rider.user.username", read_only = True)
    driver_username = serializers.CharField(source = "driver.user.username", read_only = True)

    class Meta:
        model = Ride
        fields = [
            "id", "rider_username", "driver_username", "pickup_address", "dropoff_address", "pickup_lat", "pickup_lng", "dropoff_lat", "dropoff_lng", "status", "requested_at", "updated_at",
        ]
        read_only_fields = ["status", "requested_at", "updated_at", "rider_username", "driver_username"]

class DriverLocationUpdateSerializer(serializers.Serializer):
    """Serializer for updating driver's live location"""
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()

    def update(self, instance, validated_data):
        instance.current_latitude = validated_data["latitude"]
        instance.current_longitude = validated_data["longitude"]
        instance.save()
        return instance
    
class DriverLocationSerializer(serializers.Serializer):
    """Serializer for tracking driver's current location"""
    driver_latitude = serializers.FloatField(source = "driver.current_latitude")
    driver_longitude = serializers.FloatField(source = "driver.current_longitude")

class RideFeedbackSerializer(serializers.ModelSerializer):
    """
    Serializer for submitting ride feedback.
    Validates that the ride is completed, belongs to the user, and that feedback hasn't already been submitted.
    """
    class Meta:
        model = RideFeedback
        fields = ['id', 'ride', 'rating', 'comment', 'is_driver', 'submitted_at']
        read_only_fields = ['id', 'is_driver', 'submitted_at', 'ride']

    # Define rating field validation explicitly for clear messages
    rating = serializers.IntegerField(
        min_value = 1,
        max_value = 5,
        error_messages = {
            "min_value": "Rating must be atleast 1.",
            "max_value": "Rating cannot exceed 5."
        }
    )

    def validate(self, attrs):
        """
        Custom Validation ensures:
        -Ride exists and is completed.
        -User belongs to that ride.
        -User hasn't already submitted feedback
        """
        # Get ride ID from serializer context (provided in the view)
        ride = self.context.get('ride')
        user = self.context.get('request').user

        if not ride:
            raise serializers.ValidationError("Ride not provided in context.")
        
        # Check if ride is completed
        if ride.status != "COMPLETED":
            raise serializers.ValidatedError({"error": "Ride is not completed yet."})
        
        # Determine if user is a driver or rider for this ride
        is_driver = False
        if hasattr(user, 'driver_profile') and ride.driver == user.driver_profile:
            is_driver = True
        elif hasattr(user, 'rider_profile') and ride.rider == user.rider_profile:
            is_driver = False
        else:
            raise serializers.ValidationError({"error": "You are not part of this ride."})
        
        # Check for duplicate feedback
        existing = RideFeedback.objects.filter(ride = ride, is_driver = is_driver).exists()
        if existing:
            raise serializers.ValidationError({"error": "Feedback already submitted."})
        
        # Attach role info for use in create()
        attrs['is_driver'] = is_driver
        return attrs
    
    def create(self, validated_data):
        """
        Create and return a RideFeedback instance.
        We pull ride and user from context to ensure security.
        """
        ride = self.context.get('ride')
        user = self.context.get('request').user
        is_driver = validated_data['is_driver']

        # Create feedback
        feedback = RideFeedback.objects.create(
            ride = ride,
            submitted_by = user,
            rating = validated_data['rating'],
            comment = validated_data.get('comment'),
            is_driver = is_driver,
        )
        return feedback
    
class RideFareSerializer(serializers.ModelSerializer):
    """
    Serializer to calculate and store the fare for a completed ride.
    Uses the Haversine formula for distance calculation and applies base fare, per km rate and surge multiplier.
    """
    # Allows surge_multiplier to be optionally passed to frontend or default to 1.0
    surge_multiplier = serializers.FloatField(default=1.0, required = False)

    class Meta:
        model = Ride
        fields = ['id', 'fare', 'surge_multiplier']
        read_only_fields = ['id', 'fare']

    def calculate_distance(self, lat1, lon1, lat2, lon2):
        """
        Calculate great-circle distance (in km) between two coordinates using the Haversine formula.
        """
        R = 6371 # Radius of Earth in km

        # Convert lat/lng from degrees to radius
        lat1_rad, lon1_rad = radians(lat1), radians(lon1)
        lat2_rad, lon2_rad = radians(lat2), radians(lon2)

        # Haversine formula
        dlat = lat2_rad - lat1_rad
        dlon = lon2_rad = lon1_rad

        a = sin(dlat/2)**2 + cos(lat1_rad) * cos(lat2_rad) * sin(dlon/2)**2
        c = 2 * atan2(sqrt(a), sqrt(1-a))

        distance = R * c
        return round(distance, 2)
        
    def validate(self, attrs):
        """
        Custom validation before fare calculation.
        """
        ride = self.context.get('ride')

        if not ride:
            raise serializers.ValidationError("Ride context not provided.")
            
        # Only completed rides can have fare calculated
        if ride.status != "COMPLETED":
            raise serializers.ValidationError("Cannot calculate fare for incomplete rides.")
            
        # Prevent re-calculation if fare already exists
        if ride.fare is not None:
            raise serializers.ValidationError("Fare has already been calculated from this ride.")
            
        return attrs
        
    def create(self, validated_data):
        """
        Perform the fare calculation and store it in the ride instance.
        """
        ride = self.context['ride']
        surge_multiplier = validated_data.get('surge_multiplier', 1.0)

        # Define constants
        base_fare = Decimal('50.00')
        per_km_rate = Decimal('10.00')

        # Calculate distance between pickup and drop points
        distance = Decimal(str(self.calculate_distance(
            ride.pickup_lat, ride.pickup_lng,
            ride.dropoff_lat, ride.dropoff_lng
        )))

        # Apply fare formula
        fare = base_fare + (distance * per_km_rate) * surge_multiplier

        # Round fare to 2 decimal places
        ride.fare = round(fare, 2)
        ride.save()

        return ride
    
class RidePaymentSerializer(serializers.ModelSerializer):
    """
    Serializer for marking a ride as paid or unpaid.
    This simulates the payment confirmation flow that would normally
    be triggered by a payment gateway like Stripe or RazorPay.
    """

    class Meta:
        model = Ride
        fields = ['id', 'payment_method', 'payment_status', 'paid_at']
        read_only_fields = ['id', 'paid_at']

    def validate(self, attrs):
        """
        Validation ensures:
        -Ride exists in context
        -Payment can only be marked paid if ride is completed.
        -Cannot remark a ride thats already paid
        -Payment method is required if marking as paid.
        """
        ride = self.context.get('ride')

        if not ride:
            raise serializers.ValidationError("Ride context not provided")
        
        new_status = attrs.get('payment_status')
        payment_method = attrs.get('payment_method')

        # Prevent changing payment after its already paid
        if ride.payment_status == "PAID":
            raise serializers.ValidationError("This ride has already been paid for.")
    
        # Ensure ride is completed before accepting payment
        if new_status == "PAID" and ride.status != "COMPLETED":
            raise serializers.ValidationError("Ride must be completed before marked as paid.")
        
        # Payment method is required if marking as paid
        if new_status == "PAID" and not payment_method:
            raise serializers.ValidationError("Payment method is required when marking as PAID.")
        
        # Allow method to be optional if still UNPAID
        return attrs
    
    def update(self, instance, validated_data):
        """
        Updates payment status and method.
        Automatically sets 'paid_at' timestamp when marking as PAID.
        """
        payment_status = validated_data.get('payment_status', instance.payment_status)
        payment_method = validated_data.get('payment_method', instance.payment_method)

        instance.payment_method = payment_method
        instance.payment_status = payment_status

        # If payment is being marked as paid, record timestamp
        if payment_status == "PAID":
            instance.paid_at = timezone.now()

        instance.save()
        return instance
    
class DriverEarningsSummarySerializer(serializers.Serializer):
    """
    Serializer to compute 7 day summary of a driver's completed and paid rides.
    Returns:
    -Total rides completed (in last 7 days)
    -Total earnings (sum of fares)
    -Payment method breakdown
    -Average fare per ride (optional)
    """
    total_rides = serializers.IntegerField(read_only = True)
    total_earnings = serializers.DecimalField(max_digits = 10, decimal_places = 2, read_only = True)
    payment_breakdown = serializers.DictField(child = serializers.IntegerField(), read_only = True)
    average_fare = serializers.DecimalField(max_digits = 10, decimal_places = 2, read_only = True)

    def to_representation(self, driver):
        """
        Customizes the serialized data for the given driver.
        Instead of using a model instance, we accept the driver object and compute the earnings dynamically using queryset aggregation.
        """
        # Define timeframe (past 7 days)
        seven_days_ago = timezone.now() - timedelta(days = 7)

        # Filter eligible rides for the driver
        rides_qs = Ride.objects.filter(
            driver = driver,
            status = 'COMPLETED',
            payment_status = 'PAID',
            completed_at__gte = seven_days_ago
        )

        # Compute aggregates
        total_rides = rides_qs.count()
        total_earnings = rides_qs.aggregate(total = Sum('fare'))['total'] or Decimal('0.0')
        average_fare = rides_qs.aggregate(avg = Avg('fare'))['avg'] or Decimal('0.0')

        # Compute breakdown by payment method
        breakdown_qs = rides_qs.values('payment_method').annotate(count = Count('id'))
        payment_breakdown = {
            entry['payment_method']: entry['count'] for entry in breakdown_qs
        }

        # Prepare final response dictionary
        data = {
            "total_rides": total_rides,
            "total_earnings": round(total_earnings, 2),
            "payment_breakdown": payment_breakdown,
            "average_fare": round(average_fare, 2)
        }
        return data
    
class DriverAvailabilitySerializer(serializers.ModelSerializer):
    """
    Serializer for allowing drivers to toggle their availability.
    Rules:
    -Only is_available can be updated
    -Only drivers can use this
    """
    class Meta:
        model = Driver
        fields = ["is_available"] # Limit updates to this single field

    def validate(self, attrs):
        user = self.context['request'].user

        # Ensure user has a linked driver profile
        if not hasattr(user, "driver_profile"):
            raise serializers.ValidationError(
                {"error": "You must have a drivers profile to set availability."}
            )
        
        return attrs
    
    def update(self, instance, validated_data):
        """
        Update the driver's availability status
        """
        is_available = validated_data.get("is_available", instance.is_available)

        instance.is_available = is_available
        instance.save()

        return instance
    
class NearbyDriverSerializer(serializers.Serializer):
    """
    Serializer for finding available drivers near a rider's pickup location.
    Accepts a pickup latitude and longitude and returns nearby drivers ordered by distance.
    """

    latitude = serializers.FloatField()
    longitude = serializers.FloatField()

    def calculate_distance(self, lat1, lon1, lat2, lon2):
        """
        Calculate great circle distance between two coordinates using the Haversine formula.
        Returns distance in km (rounded to 2 decimal places)
        """
        R = 6371 # Radius of the earth in km

        # Convert lat/lon from degrees to radians
        lat1_rad , lon1_rad = radians(lat1), radians(lon1)
        lat2_rad, lon2_rad = radians(lat2), radians(lon2)

        # Differences
        dlat = lat2_rad - lat1_rad
        dlon = lon2_rad - lon1_rad

        # Haversine formula
        a = sin(dlat/2)**2 + cos(lat1_rad) * cos(lat2_rad) * sin(dlon/2)**2
        c = 2 * atan2(sqrt(a), sqrt(1-a))

        distance = R*c
        return round(distance, 2)
    
    def to_representation(self, instance):
        """
        Override default representation.
        instance -> dictionary of {driver, distance}
        """
        return {
            "driver_id": instance["driver"].id,
            "name": instance["driver"].user.username,
            "distance_km": instance["distance"]
        }
    
    def find_nearby_drivers(self):
        """
        Main logic to find and return a sorted list of nearby available drivers.
        """
        lat = self.validated_data["latitude"]
        lon = self.validated_data["longitude"]

        # Step 1: Filter only available drivers
        available_drivers = Driver.objects.filter(is_available = True)

        nearby_list = []

        # Step 2: Calculate distance for each driver 
        for driver in available_drivers:
            if driver.current_latitude and driver.current_longitude:
                distance = self.calculate_distance(lat, lon, driver.current_latitude, driver.current_longitude)
                nearby_list.append({"driver": driver, "distance": distance})

        # Step 3: Sort drivers by distance (closest first)
        nearby_list.sort(key = lambda x: x["distance"])

        # Step 4: Return serialized data
        return [self.to_representation(item) for item in nearby_list]
    
class AdminRideHistorySerializer(serializers.Serializer):
    """
    Serializer for admin ride history and reporting.
    Enables filtering rides by date range, status and driver.
    Returns summarized ride information for admin dashboards.
    """
    # Input fields for filtering
    start_date = serializers.DateField(required = False)
    end_date = serializers.DateField(required = False)
    status = serializers.CharField(required = False)
    driver_id = serializers.IntegerField(required = False)

    def get_filtered_rides(self):
        """
        Core logic for filtering and returning ride history.
        """
        # Extract validated filtered parameters
        start_date = self.validated_data.get("start_date")
        end_date = self.validated_data.get("end_date")
        status = self.validated_data.get("status")
        driver_id = self.validated_data.get("driver_id")

        # Start with all rides
        queryset = Ride.objects.all()

        # Apply filters dynamically based on provided fields
        if start_date:
            queryset = queryset.filter(created_at__date__gte = start_date)
        if end_date:
            queryset = queryset.filter(created_at__date__lte = end_date)
        if status:
            queryset = queryset.filter(status__iexact = status)
        if driver_id:
            queryset = queryset.filetr(driver__id = driver_id)

        # Order by most recent rides first
        queryset = queryset.order_by("-created_at")

        # Build a structured output for each ride
        ride_list = []
        for ride in queryset:
            ride_list.append({
                "ride_id": ride.id,
                "rider": ride.rider.user.username if ride.rider else None,
                "driver": ride.driver.user.username if ride.driver else None,
                "status": ride.status,
                "fare": float(ride.fare) if ride.fare else 0.0,
                "payment_method": ride.payment_method,
                "completed_at": (
                    ride.completed_at.isoformat() if ride.completed_at else None
                )
            })

        return ride_list
    
class TripReceiptSerializer(serializers.Serializer):
    """
    Serializer for generating a structured trip receipt after ride completeion.
    Provides detailed summary including rider, driver, trip route, fare, payment details and timestamps.
    """
    ride_id = serializers.IntegerField()
    rider = serializers.CharField()
    driver = serializers.CharField()
    origin = serializers.CharField()
    destination = serializers.CharField()
    fare = serializers.FloatField()
    payment_method = serializers.CharField()
    status = serializers.CharField()
    completed_at = serializers.DateTimeField()

    @staticmethod
    def generate_receipt(ride_id):
        """
        Generates a structured trip receipt for a given ride.
        """
        # Retrieve the object safely
        try:
            ride = Ride.objects.get(id = ride_id)
        except Ride.DoesNotExist:
            raise serializers.ValidationError({"error": "Ride not found."})
        
        # Validate if the ride is completed
        if ride.status != "COMPLETED":
            raise serializers.ValidationError({"error": "Receipt is available for only completed rides."})
        
        # Build the receipt dictionary
        receipt_data = {
            "ride_id": ride.id,
            "rider": ride.rider.user.username if ride.rider and ride.rider.user else None,
            "driver": ride.driver.user.username if ride.driver and ride.driver.user else None,
            "origin": ride.origin if hasattr(ride, "origin") else "N/A",
            "destination": ride.destination if hasattr(ride, "destination") else "N/A",
            "fare": float(ride.fare) if ride.fare else 0.0,
            "payment_method": ride.payment_method,
            "status": ride.status,
            "completed_at": ride.completed_at.isoformat() if ride.completed_at else None,
        }

        # Return structured data ready for rendering or emailing
        return receipt_data
from django.db import models
from django.utils import timezone
from accounts.models import Rider, Driver
from django.core.validators import MinValueValidator, MaxValueValidator
from django.conf import settings

class Ride(models.Model):
    # Status constants
    REQUESTED = "REQUESTED"
    ONGOING = "ONGOING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"

    STATUS_CHOICES = [
        (REQUESTED, "Requested"),
        (ONGOING, "Ongoing"),
        (COMPLETED, "Completed"),
        (CANCELLED, "Cancelled"),
    ]
    # Store fare
    fare = models.DecimalField(max_digits = 10, decimal_places = 2, null = True, blank = True)

    # Who requested the ride
    rider = models.ForeignKey(Rider, on_delete = models.CASCADE, related_name = "rides")

    # Assigned driver (null until a driver accepts)
    driver = models.ForeignKey(Driver, on_delete = models.SET_NULL, blank = True, null = True, related_name = "rides" )

    # Addresses and coordinates
    pickup_address = models.CharField(max_length = 255)
    dropoff_address = models.CharField(max_length = 255)

    pickup_lat = models.FloatField()
    pickup_lng = models.FloatField()
    dropoff_lat = models.FloatField()
    dropoff_lng = models.FloatField()

    # Payment status and methods
    payment_status = models.CharField(
        choices = [('PAID', 'Paid'), ('UNPAID', 'Unpaid')],
        default = 'UNPAID'
    )

    payment_method = models.CharField(
        choices = [('CASH', 'Cash'), ('UPI', 'UPI'), ('CARD', 'Card')],
        null = True, blank = True
    )

    paid_at = models.DateTimeField(null = True, blank = True)

    # Workflow fields
    status = models.CharField(max_length = 20, choices = STATUS_CHOICES, default = REQUESTED)
    requested_at = models.DateTimeField(default = timezone.now)
    updated_at = models.DateTimeField(auto_now = True)

    class Meta:
        ordering = ["-requested_at"]

    def __str__(self):
        return f"Ride {self.pk} ({self.status}) - Rider : {self.rider.user.username}"
    
class RideFeedback(models.Model):
    """
    Stores rating and feedback for a completed ride.
    Both driver and rider can leave feedback independently.
    """
    ride = models.ForeignKey('Ride', on_delete = models.CASCADE)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete = models.CASCADE)
    rating = models.IntegerField(validators = [MinValueValidator(1), MaxValueValidator(5)])
    comment = models.TextField(blank = True)
    is_driver = models.BooleanField(help_text = "True if feedback is left by driver")
    submitted_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        # Prevent duplicate feedback from the same user role on a ride
        unique_together = ('ride', 'is_driver')

    def __str__(self):
        return f"Feedback from {'Driver' if self.is_driver else 'Rider'} for Ride {self.ride_id}"

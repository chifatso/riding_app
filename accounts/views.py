from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from .serializers import RiderRegistrationSerializer, DriverRegistrationSerializer
from rest_framework.permissions import IsAuthenticated

#Rider Registration API
class RiderRegistrationView(APIView):
    def post(self, request):
        serializer = RiderRegistrationSerializer(data = request.data)
        if serializer.is_valid():
            user = serializer.save()
            return Response({
                "message": "Rider registered successfully",
                "username": user.username,
                "email": user.email
            }, status = status.HTTP_201_CREATED)
            return Response(serializer.errors, status = status.HTTP_400_BAD_REQUEST)
        
#Driver Registration API
class DriverRegistrationView(APIView):
    def post(self, request):
        serializer = DriverRegistrationSerializer(data = request.data)
        if serializer.is_valid():
            user = serializer.save()
            return Response({
                "message":"Driver registered successfully",
                "username": user.username,
                "email": user.email
            }, status = status.HTTP_201_CREATED)
        return Response(serializer.errors, status = status.HTTP_400_BAD_REQUEST)
    
#Protected view endpoint
class SecureTestView(APIView):
    permission_classes = [IsAuthenticated] #Only authenticated users can access

    def get(self, request):
        user = request.user
        return Response({
            "message": "You are authenticated!",
            "user": user.username,
            "email": user.email
        })

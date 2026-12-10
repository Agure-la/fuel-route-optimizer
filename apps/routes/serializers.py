from decimal import Decimal

from django.conf import settings
from rest_framework import serializers

_CAPACITY = Decimal(str(settings.FUEL_CAPACITY_GALLONS))


class LocationField(serializers.Field):
    """Accepts either a free-text location string or {latitude, longitude}."""

    default_error_messages = {
        "invalid": "Location must be a string or an object with latitude and longitude.",
        "missing_keys": "Location object must include both latitude and longitude.",
        "invalid_coordinates": "Latitude and longitude must be numeric.",
    }

    def to_internal_value(self, data):
        if isinstance(data, str):
            if not data.strip():
                self.fail("invalid")
            return {"query": data.strip()}
        if isinstance(data, dict):
            lat = data.get("latitude")
            lon = data.get("longitude")
            if lat is None or lon is None:
                self.fail("missing_keys")
            try:
                return {"latitude": float(lat), "longitude": float(lon)}
            except (TypeError, ValueError):
                self.fail("invalid_coordinates")
        self.fail("invalid")

    def to_representation(self, value):
        return value


class RouteOptimizeRequestSerializer(serializers.Serializer):
    start_location = LocationField(required=True)
    finish_location = LocationField(required=True)
    initial_fuel_gallons = serializers.DecimalField(
        required=False,
        min_value=0,
        max_value=_CAPACITY,
        decimal_places=3,
        max_digits=6,
    )

    def validate_initial_fuel_gallons(self, value):
        if value is None:
            return Decimal(str(settings.FUEL_DEFAULT_INITIAL_GALLONS))
        return value

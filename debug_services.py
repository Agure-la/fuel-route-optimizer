import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')

import django
django.setup()

from apps.routes.services import GeocodingService, RoutingService
from apps.fuel_stations.models import FuelStation

geocoder = GeocodingService()
print(f"User Agent: {geocoder.client.session.headers}")
print(f"Base URL: {geocoder.client.base_url}")
print(f"Timeout: {geocoder.client.timeout}")

result = geocoder.geocode('Big Cabin, OK')
print(f"Result: {result}")

# Also test routing
router = RoutingService()
print(f"Router base URL: {router.client.base_url}")

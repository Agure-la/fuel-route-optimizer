"""Routing and geocoding services with caching, connection pooling and retries.

Providers:
- Routing: OSRM (Open Source Routing Machine) - /route/v1/driving/{lon},{lat};{lon2},{lat2}
- Geocoding: Nominatim (OpenStreetMap) - /search

Both providers are free-tier friendly. Endpoints and keys are configurable via
settings. External calls are cached (normalized origin/destination key) and
retried only for transient errors. No provider call is ever made inside a loop.
"""

from __future__ import annotations

import hashlib
import logging
import math
import time
from dataclasses import dataclass
from time import sleep

import requests
from django.conf import settings
from django.core.cache import caches
from requests.adapters import HTTPAdapter
from rest_framework import status
from urllib3.util.retry import Retry

from apps.routes.exceptions import RoutingError

logger = logging.getLogger("fuel_route_optimizer")

# Earth mean radius in miles (great-circle / haversine computations).
EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points in miles."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def is_within_usa(lat: float, lon: float) -> bool:
    """Coarse bounding-box check that a point lies within the USA."""
    return (
        settings.USA_MIN_LAT <= lat <= settings.USA_MAX_LAT
        and settings.USA_MIN_LON <= lon <= settings.USA_MAX_LON
    )


@dataclass
class RouteResult:
    distance_miles: float
    duration_minutes: float
    geometry: dict  # GeoJSON LineString with [lat, lon] coordinates
    provider: str
    cached: bool = False


class _HttpClient:
    """requests.Session with connection pooling and retry for transient errors."""

    def __init__(self, base_url: str, timeout: float, user_agent: str, verify: bool = True):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.verify = verify
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent})
        if not self.verify:
            import urllib3

            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        retry = Retry(
            total=3,
            backoff_factor=1.0,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(
            pool_connections=10, pool_maxsize=20, max_retries=retry
        )
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

    def get(self, path: str, params: dict):
        url = f"{self.base_url}{path}"
        response = self.session.get(url, params=params, timeout=self.timeout, verify=self.verify)
        return response


class RoutingService:
    """OSRM driving route client with response caching."""

    def __init__(self):
        self.cache = caches["routes"]
        self.api_calls = 0
        self.client = _HttpClient(
            settings.ROUTING_API_BASE_URL,
            settings.ROUTING_API_TIMEOUT,
            "fuel-route-optimizer/1.0 (routing)",
            verify=settings.HTTP_CLIENT_VERIFY_SSL,
        )

    def _cache_key(self, origin_lat, origin_lon, dest_lat, dest_lon) -> str:
        # Round to 6 decimals (~0.1 m) so equivalent requests share a key.
        key = (
            f"route:v1:{float(origin_lat):.6f},{float(origin_lon):.6f}:"
            f"{float(dest_lat):.6f},{float(dest_lon):.6f}:{settings.ROUTING_PROFILE}"
        )
        return "routing:" + hashlib.sha256(key.encode()).hexdigest()

    def get_route(self, origin_lat, origin_lon, dest_lat, dest_lon):
        """Return a RouteResult, using the cache when available."""
        origin_lat = float(origin_lat)
        origin_lon = float(origin_lon)
        dest_lat = float(dest_lat)
        dest_lon = float(dest_lon)

        key = self._cache_key(origin_lat, origin_lon, dest_lat, dest_lon)
        cached = self.cache.get(key)
        if cached is not None:
            logger.debug("Routing cache hit: %s", key)
            cached = dict(cached)
            cached["cached"] = True
            return RouteResult(**cached)

        logger.info("Routing API call: %s,%s -> %s,%s", origin_lat, origin_lon, dest_lat, dest_lon)
        self.api_calls += 1
        # OSRM expects coordinates as {longitude},{latitude}.
        path = f"/route/v1/driving/{origin_lon},{origin_lat};{dest_lon},{dest_lat}"
        params = {
            "overview": "full",
            "geometries": "geojson",
            "steps": "false",
        }
        response = self.client.get(path, params)

        if response.status_code != 200:
            raise RoutingError(
                f"Routing provider returned HTTP {response.status_code}",
                status.HTTP_502_BAD_GATEWAY,
                provider="osrm",
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise RoutingError("Routing provider returned invalid JSON", provider="osrm") from exc

        if data.get("code") != "Ok" or not data.get("routes"):
            message = data.get("message", "no route found")
            raise RoutingError(f"Routing provider: {message}", provider="osrm")

        route = data["routes"][0]
        # OSRM distance is meters, duration is seconds.
        distance_miles = route["distance"] / 1609.344
        duration_minutes = route["duration"] / 60.0
        # OSRM geometry coordinates are [lon, lat]; convert to [lat, lon].
        raw_coords = route["geometry"]["coordinates"]
        coordinates = [[float(lat), float(lon)] for lon, lat in raw_coords]
        geometry = {"type": "LineString", "coordinates": coordinates}

        result = RouteResult(
            distance_miles=round(distance_miles, 3),
            duration_minutes=round(duration_minutes, 1),
            geometry=geometry,
            provider="osrm",
            cached=False,
        )

        self.cache.set(
            key,
            {**result.__dict__, "cached": False},
            timeout=settings.ROUTING_CACHE_TTL,
        )
        return result


class GeocodingService:
    """Nominatim geocoding client (OpenStreetMap).

    Usage policy: maximum 1 request per second. Results are cached in the
    station record itself (latitude/longitude + geocoding_status), so each
    station is geocoded at most once.
    """

    def __init__(self):
        self.client = _HttpClient(
            settings.GEOCODING_API_BASE_URL,
            settings.GEOCODING_API_TIMEOUT,
            settings.GEOCODING_USER_AGENT,
            verify=settings.HTTP_CLIENT_VERIFY_SSL,
        )
        self.last_request_time = 0.0
        self.api_calls = 0

    def _rate_limit(self):
        elapsed = time.monotonic() - self.last_request_time
        delay = settings.GEOCODING_REQUEST_DELAY
        if elapsed < delay:
            sleep(delay - elapsed)

    def geocode(self, query: str):
        """Geocode a free-text query. Returns (lat, lon, display_name) or None.

        Only results inside the USA bounding box are accepted.
        """
        self._rate_limit()
        self.last_request_time = time.monotonic()
        self.api_calls += 1
        params = {
            "q": query,
            "format": "json",
            "limit": 5,
            "countrycodes": "us",
            "addressdetails": 1,
        }
        try:
            response = self.client.get("/search", params)
        except requests.RequestException as exc:
            logger.warning("Nominatim request failed: %s", exc)
            return None

        if response.status_code != 200:
            logger.warning("Nominatim returned HTTP %s", response.status_code)
            return None

        try:
            results = response.json()
        except ValueError:
            return None

        for result in results:
            try:
                lat = float(result["lat"])
                lon = float(result["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if is_within_usa(lat, lon):
                return lat, lon, result.get("display_name", query)
        return None


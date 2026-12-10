"""Views for the routes API (optimization + health)."""

from __future__ import annotations

import logging
import time
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.fuel_stations.models import FuelStation
from apps.optimization.services import FuelOptimizer
from apps.routes.exceptions import (
    OptimizationError,
    RouteUnreachable,
    RoutingError,
)
from apps.routes.serializers import RouteOptimizeRequestSerializer
from apps.routes.services import GeocodingService, RoutingService

logger = logging.getLogger("fuel_route_optimizer")

MILES_PER_DEGREE_PLACE = 2  # rounding for distances in response
PRICE_QUANT = Decimal("0.01")


def _money(value) -> str:
    return str(Decimal(str(value)).quantize(PRICE_QUANT, rounding=ROUND_HALF_UP))


def _round(value, places=2):
    return round(float(value), places)


class OptimizeRouteView(APIView):
    """POST /api/v1/routes/optimize/

    Calculates the driving route between two USA locations and recommends
    cost-optimal fuel stops.
    """

    serializer_class = RouteOptimizeRequestSerializer

    def post(self, request):
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        total_start = time.perf_counter()

        routing_service = RoutingService()
        geocoding_service = GeocodingService()

        # --- 1. Resolve and validate locations -----------------------------
        origin = self._resolve_location(
            validated["start_location"], "start_location", geocoding_service
        )
        destination = self._resolve_location(
            validated["finish_location"], "finish_location", geocoding_service
        )

        initial_fuel = validated.get(
            "initial_fuel_gallons", settings.FUEL_DEFAULT_INITIAL_GALLONS
        )
        initial_fuel = Decimal(str(initial_fuel))

        # --- 2. Route (one external call per uncached route) ---------------
        route_start = time.perf_counter()
        try:
            route = routing_service.get_route(
                origin["latitude"], origin["longitude"],
                destination["latitude"], destination["longitude"],
            )
        except RoutingError as exc:
            logger.warning("Routing failed: %s", exc.message)
            return Response(
                {
                    "success": False,
                    "error": {
                        "code": "routing_failed",
                        "message": exc.message,
                        "provider": exc.provider,
                    },
                },
                status=exc.status_code,
            )
        route_time_ms = (time.perf_counter() - route_start) * 1000

        if route.distance_miles <= 0:
            return Response(
                {
                    "success": False,
                    "error": {
                        "code": "empty_route",
                        "message": "The routing provider returned an empty route.",
                    },
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --- 3. Fuel-stop optimization -------------------------------------
        db_start = time.perf_counter()
        geocoded_stations = list(
            FuelStation.objects.filter(
                geocoding_status=FuelStation.GeocodingStatus.GEOCODED,
                latitude__isnull=False,
                longitude__isnull=False,
            ).only(
                "id",
                "opis_truckstop_id",
                "station_name",
                "address",
                "city",
                "state",
                "latitude",
                "longitude",
            ).prefetch_related("prices")
        )
        db_time_ms = (time.perf_counter() - db_start) * 1000

        opt_start = time.perf_counter()
        optimizer = FuelOptimizer(
            max_range_miles=settings.FUEL_MAX_RANGE_MILES,
            mpg=settings.FUEL_EFFICIENCY_MPG,
            capacity_gallons=settings.FUEL_CAPACITY_GALLONS,
            consumption_gallons_per_mile=settings.FUEL_CONSUMPTION_GALLONS_PER_MILE,
            max_deviation_miles=settings.MAX_ROUTE_DEVIATION_MILES,
        )
        try:
            plan = optimizer.plan(route, geocoded_stations, initial_fuel)
        except RouteUnreachable as exc:
            logger.warning("Route unreachable: %s", exc.message)
            return Response(
                {
                    "success": False,
                    "error": {
                        "code": "route_unreachable",
                        "message": exc.message,
                    },
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        except OptimizationError as exc:
            logger.warning("Optimization failed: %s", exc.message)
            return Response(
                {
                    "success": False,
                    "error": {
                        "code": "optimization_failed",
                        "message": exc.message,
                    },
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        opt_time_ms = (time.perf_counter() - opt_start) * 1000

        external_api_calls = routing_service.api_calls + geocoding_service.api_calls
        total_time_ms = (time.perf_counter() - total_start) * 1000

        # --- 4. Build response ---------------------------------------------
        data = self._build_response(
            origin=origin,
            destination=destination,
            route=route,
            plan=plan,
            initial_fuel=initial_fuel,
        )
        response = Response(
            {
                "success": True,
                "message": "Route optimized successfully",
                "data": data,
            },
            status=status.HTTP_200_OK,
        )
        response["X-External-API-Calls"] = str(external_api_calls)
        response["X-Routing-Time-Ms"] = f"{route_time_ms:.1f}"
        response["X-Optimization-Time-Ms"] = f"{opt_time_ms:.1f}"
        response["X-Db-Time-Ms"] = f"{db_time_ms:.1f}"
        response["X-Total-Time-Ms"] = f"{total_time_ms:.1f}"
        return response

    def _resolve_location(self, location, field_name, geocoding_service):
        if "latitude" in location:
            lat, lon = location["latitude"], location["longitude"]
            from apps.routes.services import is_within_usa

            if not is_within_usa(lat, lon):
                from rest_framework.exceptions import ValidationError

                raise ValidationError(
                    {
                        field_name: "Coordinates are outside the United States."
                    }
                )
            return {
                "latitude": lat,
                "longitude": lon,
                "name": f"{lat}, {lon}",
            }

        query = location["query"]
        result = geocoding_service.geocode(query)
        if result is None:
            from rest_framework.exceptions import ValidationError

            raise ValidationError(
                {field_name: f"Could not geocode '{query}' within the United States."}
            )
        lat, lon, display_name = result
        return {"latitude": lat, "longitude": lon, "name": display_name}

    def _build_response(self, origin, destination, route, plan, initial_fuel):
        stops = []
        previous_mile = 0.0
        for sequence, stop in enumerate(plan.stops, start=1):
            distance_from_previous = stop.distance_from_start_miles - previous_mile
            previous_mile = stop.distance_from_start_miles
            stops.append(
                {
                    "sequence": sequence,
                    "station_id": stop.station.id,
                    "station_name": stop.station.station_name,
                    "location": {
                        "latitude": float(stop.station.latitude),
                        "longitude": float(stop.station.longitude),
                    },
                    "distance_from_start_miles": _round(
                        stop.distance_from_start_miles
                    ),
                    "distance_from_previous_stop_miles": _round(
                        distance_from_previous
                    ),
                    "fuel_price_per_gallon": str(stop.fuel_price_per_gallon),
                    "gallons_to_purchase": round(stop.gallons_to_purchase, 3),
                    "fuel_cost": _money(stop.fuel_cost),
                    "detour_distance_miles": round(stop.detour_distance_miles, 2),
                }
            )

        return {
            "origin": {
                "name": origin["name"],
                "latitude": origin["latitude"],
                "longitude": origin["longitude"],
            },
            "destination": {
                "name": destination["name"],
                "latitude": destination["latitude"],
                "longitude": destination["longitude"],
            },
            "route": {
                "distance_miles": route.distance_miles,
                "duration_minutes": route.duration_minutes,
                "geometry": route.geometry,
            },
            "vehicle": {
                "maximum_range_miles": settings.FUEL_MAX_RANGE_MILES,
                "fuel_capacity_gallons": settings.FUEL_CAPACITY_GALLONS,
                "fuel_efficiency_mpg": settings.FUEL_EFFICIENCY_MPG,
                "initial_fuel_gallons": float(initial_fuel),
            },
            "fuel_summary": {
                "total_gallons_consumed": round(plan.total_gallons_consumed, 2),
                "total_gallons_purchased": round(plan.total_gallons_purchased, 2),
                "total_fuel_cost": _money(plan.total_cost),
                "number_of_stops": plan.number_of_stops,
                "currency": settings.CURRENCY,
            },
            "fuel_stops": stops,
            "assumptions": {
                "initial_fuel_gallons": float(initial_fuel),
                "initial_fuel_is_purchased_during_trip": False,
                "partial_purchases_allowed": True,
                "tank_may_end_with_leftover_fuel": True,
                "price_selection_policy": settings.FUEL_PRICE_SELECTION_POLICY,
                "price_note": (
                    "The source file has no price timestamps, so no observation "
                    "is the 'latest' price. Prices are the representative "
                    f"{settings.FUEL_PRICE_SELECTION_POLICY} of all observations "
                    "per station and may not reflect current pump prices."
                ),
                "detour_model_miles": (
                    "Detour = round trip from the nearest route point to the "
                    "station (2 x straight-line distance)."
                ),
                "max_route_deviation_miles": settings.MAX_ROUTE_DEVIATION_MILES,
            },
        }


class HealthView(APIView):
    """GET /api/v1/health/"""

    def get(self, request):
        from django.db import connections

        db_ok = True
        db_error = None
        try:
            connections["default"].ensure_connection()
        except Exception as exc:  # noqa: BLE001
            db_ok = False
            db_error = str(exc)

        cache_ok = True
        try:
            from django.core.cache import caches

            caches["routes"].set("health-check", "ok", 5)
            caches["routes"].get("health-check")
        except Exception as exc:  # noqa: BLE001
            cache_ok = False
            db_error = str(exc)

        status_code = (
            status.HTTP_200_OK if (db_ok and cache_ok) else status.HTTP_503_SERVICE_UNAVAILABLE
        )
        return Response(
            {
                "success": db_ok and cache_ok,
                "database": "ok" if db_ok else {"error": db_error},
                "cache": "ok" if cache_ok else {"error": db_error},
            },
            status=status_code,
        )


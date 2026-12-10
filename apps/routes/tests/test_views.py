"""Tests for the route optimization API views (external APIs mocked)."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from rest_framework import status
from rest_framework.test import APIRequestFactory

from apps.routes.exceptions import RouteUnreachable
from apps.routes.views import OptimizeRouteView


@pytest.fixture
def factory():
    return APIRequestFactory()


class StubStation:
    def __init__(self, station_id, name, lat, lon, price="3.00"):
        self.id = station_id
        self.station_name = name
        self.latitude = lat
        self.longitude = lon
        self.representative_price = Decimal(price)


def _plan(stops=None, consumed=60.0, purchased=40.0, cost=Decimal("120.00"), n=1):
    return SimpleNamespace(
        stops=stops or [],
        total_gallons_consumed=consumed,
        total_gallons_purchased=purchased,
        total_cost=cost,
        number_of_stops=n,
    )


def _post_view(factory, monkeypatch, payload, route_mock=None, plan_mock=None, geocode_results=None):
    if route_mock is None:
        route_mock = SimpleNamespace(
            distance_miles=600.0,
            duration_minutes=600.0,
            geometry={"type": "LineString", "coordinates": [[0.0, 0.0], [1.0, 0.0]]},
            cached=False,
            provider="osrm",
        )
    if plan_mock is None:
        plan_mock = _plan()

    class FakeRoutingService:
        def __init__(self):
            self.api_calls = 0

        def get_route(self, *a, **k):
            self.api_calls += 1
            return route_mock

    class FakeGeocodingService:
        def __init__(self):
            self.api_calls = 0

        def geocode(self, q):
            self.api_calls += 1
            if geocode_results is not None:
                return geocode_results.get(q)
            return (40.7128, -74.0060, "New York, NY, USA")

    class FakeFuelOptimizer:
        def __init__(self, **kwargs):
            pass

        def plan(self, *a, **k):
            return plan_mock

    monkeypatch.setattr("apps.routes.views.RoutingService", FakeRoutingService)
    monkeypatch.setattr("apps.routes.views.GeocodingService", FakeGeocodingService)
    monkeypatch.setattr("apps.routes.views.FuelOptimizer", FakeFuelOptimizer)

    view = OptimizeRouteView.as_view()
    request = factory.post("/api/v1/routes/optimize/", payload, format="json")
    return view(request)


@pytest.mark.django_db
class TestOptimizeView:
    def test_success_coordinates_input(self, factory, monkeypatch):
        stop = SimpleNamespace(
            station=StubStation(1, "Mid Stop", 40.0, -100.0, "2.999"),
            distance_from_start_miles=300.0,
            gallons_to_purchase=10.0,
            fuel_price_per_gallon=Decimal("2.999"),
            fuel_cost=Decimal("29.99"),
            detour_distance_miles=2.0,
        )
        plan = _plan(stops=[stop], consumed=60.0, purchased=10.0, cost=Decimal("29.99"), n=1)

        response = _post_view(
            factory,
            monkeypatch,
            {
                "start_location": {"latitude": 40.7128, "longitude": -74.0060},
                "finish_location": {"latitude": 34.0522, "longitude": -118.2437},
                "initial_fuel_gallons": 50,
            },
            plan_mock=plan,
        )

        assert response.status_code == status.HTTP_200_OK
        body = response.data
        assert body["success"] is True
        assert body["message"] == "Route optimized successfully"
        assert body["data"]["origin"]["latitude"] == 40.7128
        assert body["data"]["origin"]["name"] == "40.7128, -74.006"
        assert body["data"]["destination"]["longitude"] == -118.2437
        assert body["data"]["route"]["distance_miles"] == 600.0
        assert body["data"]["route"]["duration_minutes"] == 600.0
        assert body["data"]["route"]["geometry"]["type"] == "LineString"
        assert body["data"]["vehicle"]["maximum_range_miles"] == 500
        assert body["data"]["vehicle"]["fuel_capacity_gallons"] == 50
        assert body["data"]["vehicle"]["fuel_efficiency_mpg"] == 10
        assert body["data"]["vehicle"]["initial_fuel_gallons"] == 50
        assert body["data"]["fuel_summary"]["total_gallons_consumed"] == 60.0
        assert body["data"]["fuel_summary"]["total_gallons_purchased"] == 10.0
        assert body["data"]["fuel_summary"]["total_fuel_cost"] == "29.99"
        assert body["data"]["fuel_summary"]["number_of_stops"] == 1
        assert body["data"]["fuel_summary"]["currency"] == "USD"
        assert body["data"]["fuel_stops"][0]["sequence"] == 1
        assert body["data"]["fuel_stops"][0]["station_id"] == 1
        assert body["data"]["fuel_stops"][0]["station_name"] == "Mid Stop"
        assert body["data"]["fuel_stops"][0]["gallons_to_purchase"] == 10.0
        assert body["data"]["fuel_stops"][0]["fuel_cost"] == "29.99"
        assert body["data"]["fuel_stops"][0]["detour_distance_miles"] == 2.0
        assert body["data"]["assumptions"]["price_selection_policy"] == "median"
        assert response.get("X-External-API-Calls") == "1"

    def test_success_address_input_geocoded(self, factory, monkeypatch):
        geocode_results = {
            "New York, NY, USA": (40.7128, -74.0060, "New York, NY, USA"),
            "Los Angeles, CA, USA": (34.0522, -118.2437, "Los Angeles, CA, USA"),
        }
        response = _post_view(
            factory,
            monkeypatch,
            {
                "start_location": "New York, NY, USA",
                "finish_location": "Los Angeles, CA, USA",
            },
            geocode_results=geocode_results,
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["data"]["origin"]["name"] == "New York, NY, USA"
        assert response.data["data"]["destination"]["name"] == "Los Angeles, CA, USA"

    def test_default_initial_fuel(self, factory, monkeypatch):
        response = _post_view(
            factory,
            monkeypatch,
            {
                "start_location": {"latitude": 40.7128, "longitude": -74.0060},
                "finish_location": {"latitude": 34.0522, "longitude": -118.2437},
            },
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["data"]["vehicle"]["initial_fuel_gallons"] == 50

    def test_coordinates_outside_usa_rejected(self, factory, monkeypatch):
        response = _post_view(
            factory,
            monkeypatch,
            {
                "start_location": {"latitude": 51.5074, "longitude": -0.1278},
                "finish_location": {"latitude": 34.0522, "longitude": -118.2437},
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["success"] is False
        assert "start_location" in response.data["error"]

    def test_missing_locations_rejected(self, factory, monkeypatch):
        response = _post_view(factory, monkeypatch, {})
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["success"] is False

    def test_invalid_initial_fuel_rejected(self, factory, monkeypatch):
        response = _post_view(
            factory,
            monkeypatch,
            {
                "start_location": {"latitude": 40.7128, "longitude": -74.0060},
                "finish_location": {"latitude": 34.0522, "longitude": -118.2437},
                "initial_fuel_gallons": 999,
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["success"] is False

    def test_geocoding_failure_rejected(self, factory, monkeypatch):
        response = _post_view(
            factory,
            monkeypatch,
            {
                "start_location": "Nowhere Invalid, XX",
                "finish_location": "Los Angeles, CA, USA",
            },
            geocode_results={},
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["success"] is False

    def test_unreachable_route_rejected(self, factory, monkeypatch):
        route_mock = SimpleNamespace(
            distance_miles=600.0,
            duration_minutes=600.0,
            geometry={"type": "LineString", "coordinates": [[0.0, 0.0], [1.0, 0.0]]},
        )

        class FakeRoutingService:
            def __init__(self):
                self.api_calls = 0

            def get_route(self, *a, **k):
                self.api_calls += 1
                return route_mock

        class FakeFuelOptimizer:
            def __init__(self, **kwargs):
                pass

            def plan(self, *a, **k):
                raise RouteUnreachable("too far")

        monkeypatch.setattr("apps.routes.views.RoutingService", FakeRoutingService)
        monkeypatch.setattr("apps.routes.views.FuelOptimizer", FakeFuelOptimizer)
        view = OptimizeRouteView.as_view()
        request = factory.post(
            "/api/v1/routes/optimize/",
            {
                "start_location": {"latitude": 40.7128, "longitude": -74.0060},
                "finish_location": {"latitude": 34.0522, "longitude": -118.2437},
            },
            format="json",
        )
        response = view(request)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["error"]["code"] == "route_unreachable"


@pytest.mark.django_db
class TestHealthView:
    def test_health(self, factory):
        from apps.routes.views import HealthView

        view = HealthView.as_view()
        request = factory.get("/api/v1/health/")
        response = view(request)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["success"] is True

"""Tests for the routing service (external API calls are mocked)."""

import pytest

from apps.routes.services import GeocodingService, RoutingService, is_within_usa


class FakeResponse:
    def __init__(self, status_code, json_data=None, text=""):
        self.status_code = status_code
        self._json = json_data or {}
        self.text = text

    def json(self):
        return self._json


@pytest.fixture
def osrm_route_payload():
    return {
        "code": "Ok",
        "routes": [
            {
                "distance": 4506000,  # meters -> ~2800 miles
                "duration": 150000,  # seconds -> 2500 minutes
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [-74.0060, 40.7128],
                        [-118.2437, 34.0522],
                    ],
                },
            }
        ],
    }


@pytest.mark.django_db
class TestRoutingService:
    def test_get_route_calls_provider_once_and_converts_units(
        self, monkeypatch, osrm_route_payload
    ):
        calls = []

        def fake_get(self, url, params=None, **kwargs):
            calls.append((url, params))
            return FakeResponse(200, osrm_route_payload)

        monkeypatch.setattr("requests.Session.get", fake_get)
        service = RoutingService()
        service.cache.clear()

        result = service.get_route(40.7128, -74.0060, 34.0522, -118.2437)

        assert len(calls) == 1
        assert "router.project-osrm.org" in calls[0][0]
        assert result.distance_miles == pytest.approx(2798.3, rel=1e-2)
        assert result.duration_minutes == 2500.0
        assert result.geometry["type"] == "LineString"
        assert result.geometry["coordinates"][0] == [40.7128, -74.0060]
        assert result.cached is False
        assert service.api_calls == 1

    def test_get_route_uses_cache(self, monkeypatch, osrm_route_payload):
        call_count = {"n": 0}

        def fake_get(self, url, params=None, **kwargs):
            call_count["n"] += 1
            if call_count["n"] > 1:
                raise AssertionError("provider must not be called again")
            return FakeResponse(200, osrm_route_payload)

        monkeypatch.setattr("requests.Session.get", fake_get)
        service = RoutingService()
        service.cache.clear()

        service.get_route(40.7128, -74.0060, 34.0522, -118.2437)
        result = service.get_route(40.7128, -74.0060, 34.0522, -118.2437)

        assert call_count["n"] == 1
        assert result.cached is True
        assert result.distance_miles == pytest.approx(2798.3, rel=1e-2)

    def test_get_route_provider_error(self, monkeypatch):
        def fake_get(self, url, params=None, **kwargs):
            return FakeResponse(200, {"code": "NoRoute", "message": "no route"})

        monkeypatch.setattr("requests.Session.get", fake_get)
        service = RoutingService()
        service.cache.clear()

        from apps.routes.exceptions import RoutingError

        with pytest.raises(RoutingError):
            service.get_route(40.7128, -74.0060, 34.0522, -118.2437)

    def test_is_within_usa(self):
        assert is_within_usa(40.7128, -74.0060) is True  # New York
        assert is_within_usa(34.0522, -118.2437) is True  # Los Angeles
        assert is_within_usa(51.5074, -0.1278) is False  # London
        assert is_within_usa(0.0, 0.0) is False


@pytest.mark.django_db
class TestGeocodingService:
    def test_geocode_returns_first_usa_result(self, monkeypatch):
        payload = [
            {"lat": "51.5", "lon": "-0.1", "display_name": "London, UK"},
            {
                "lat": "40.7128",
                "lon": "-74.0060",
                "display_name": "New York, NY, USA",
            },
        ]

        def fake_get(self, url, params=None, **kwargs):
            return FakeResponse(200, payload)

        monkeypatch.setattr("requests.Session.get", fake_get)
        service = GeocodingService()

        result = service.geocode("New York, NY, USA")
        assert result is not None
        lat, lon, name = result
        assert pytest.approx(lat) == 40.7128
        assert pytest.approx(lon) == -74.0060

    def test_geocode_rejects_non_usa_results(self, monkeypatch):
        def fake_get(self, url, params=None, **kwargs):
            return FakeResponse(
                200, [{"lat": "51.5", "lon": "-0.1", "display_name": "London, UK"}]
            )

        monkeypatch.setattr("requests.Session.get", fake_get)
        service = GeocodingService()

        assert service.geocode("London") is None


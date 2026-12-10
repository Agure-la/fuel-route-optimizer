import pytest
from rest_framework import status
from rest_framework.test import APIRequestFactory

from apps.fuel_stations.models import FuelStation
from apps.fuel_stations.views import FuelStationListCreateView


@pytest.fixture
def factory():
    return APIRequestFactory()


@pytest.mark.django_db
class TestFuelStationViews:
    def test_list_endpoint_returns_page(self, factory):
        FuelStation.objects.create(
            opis_truckstop_id=7,
            station_name="WOODSHED OF BIG CABIN",
            address="I-44, EXIT 283 & US-69",
            city="Big Cabin",
            state="OK",
            latitude=36.0,
            longitude=-95.0,
            geocoding_status=FuelStation.GeocodingStatus.GEOCODED,
        )
        FuelStation.objects.create(
            opis_truckstop_id=9,
            station_name="KWIK TRIP #796",
            address="I-94, EXIT 143 & US-12 & SR-21",
            city="Tomah",
            state="WI",
            geocoding_status=FuelStation.GeocodingStatus.PENDING,
        )

        view = FuelStationListCreateView.as_view()
        request = factory.get("/api/v1/fuel-stations/?state=OK")
        response = view(request)
        assert response.status_code == status.HTTP_200_OK
        results = response.data.get("results", [])
        assert len(results) == 1
        assert results[0]["opis_truckstop_id"] == 7


import os
from decimal import Decimal

import pytest

from apps.fuel_stations.models import FuelPrice, FuelStation
from apps.fuel_stations.services import import_csv, representative_price

SAMPLE_CSV = os.path.join(os.path.dirname(__file__), "data", "fuel_sample.csv")


@pytest.mark.django_db
class TestImport:
    def test_import_sample(self):
        summary = import_csv(SAMPLE_CSV, source_file="sample.csv", policy="median")

        assert summary.total_rows == 9
        assert summary.invalid_records_skipped == 4  # bad price, empty state, negative, zero
        assert summary.stations_created == 3
        assert summary.prices_imported == 5
        assert summary.duplicates_identified == 2  # second rows for IDs 20 and 105
        assert summary.conflicting_price_stations == 2  # IDs 20 and 105

        assert FuelStation.objects.count() == 3
        assert FuelPrice.objects.count() == 5

        # Station identity from first occurrence.
        station = FuelStation.objects.get(opis_truckstop_id=20)
        assert station.station_name == "PILOT TRAVEL CENTER #1243"
        assert station.address == "I-8, EXIT 119 & SR-85"
        assert station.city == "Gila Bend"
        assert station.state == "AZ"
        assert station.geocoding_status == FuelStation.GeocodingStatus.PENDING

    def test_reimport_preserves_observations(self):
        import_csv(SAMPLE_CSV, source_file="sample.csv", policy="median")
        summary = import_csv(SAMPLE_CSV, source_file="sample.csv", policy="median")

        assert summary.stations_created == 0
        # Identity fields already present, so nothing to update.
        assert summary.stations_updated == 0
        # All price observations are preserved on every import.
        assert summary.prices_imported == 5
        assert FuelStation.objects.count() == 3
        assert FuelPrice.objects.count() == 10


@pytest.mark.django_db
class TestPricePolicy:
    def _station(self, opis_id, prices):
        station = FuelStation.objects.create(
            opis_truckstop_id=opis_id,
            station_name="Test",
            address="Addr",
            city="City",
            state="CA",
        )
        for price in prices:
            FuelPrice.objects.create(
                station=station,
                rack_id="R",
                retail_price=price,
                source_file="f.csv",
                source_row_number=1,
            )
        return station

    def test_median_policy(self):
        station = self._station(1, [Decimal("3.00"), Decimal("4.00"), Decimal("5.00")])
        assert representative_price(station, "median") == Decimal("4.00")

    def test_median_even_count(self):
        station = self._station(2, [Decimal("3.00"), Decimal("5.00")])
        assert representative_price(station, "median") == Decimal("4.00")

    def test_mean_policy(self):
        station = self._station(3, [Decimal("3.00"), Decimal("4.00"), Decimal("5.00")])
        assert representative_price(station, "mean") == Decimal("4.00")

    def test_min_max_first_last(self):
        station = self._station(4, [Decimal("3.00"), Decimal("4.00"), Decimal("5.00")])
        assert representative_price(station, "min") == Decimal("3.00")
        assert representative_price(station, "max") == Decimal("5.00")
        assert representative_price(station, "first") == Decimal("3.00")
        assert representative_price(station, "last") == Decimal("5.00")

    def test_no_prices(self):
        station = FuelStation.objects.create(
            opis_truckstop_id=5,
            station_name="Test",
            address="Addr",
            city="City",
            state="CA",
        )
        assert representative_price(station) is None

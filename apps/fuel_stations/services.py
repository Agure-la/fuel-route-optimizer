"""Import and pricing services for fuel stations.

Responsibilities:
- Parsing the source CSV and persisting stations + price observations in bulk.
- Selecting a deterministic representative price per station from potentially
  conflicting historical observations (no timestamps exist in the source file).
"""

from __future__ import annotations

import csv
import logging
import statistics
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.db import transaction

from apps.fuel_stations.models import FuelPrice, FuelStation

logger = logging.getLogger("fuel_route_optimizer")

REQUIRED_COLUMNS = (
    "OPIS Truckstop ID",
    "Truckstop Name",
    "Address",
    "City",
    "State",
    "Retail Price",
)

OPTIONAL_COLUMNS = ("Rack ID",)

VALID_POLICIES = {"median", "mean", "min", "max", "first", "last"}

BATCH_SIZE = 1000


@dataclass
class ImportSummary:
    total_rows: int = 0
    stations_created: int = 0
    stations_updated: int = 0
    prices_imported: int = 0
    duplicates_identified: int = 0
    conflicting_price_stations: int = 0
    invalid_records_skipped: int = 0
    stations_requiring_geocoding: int = 0

    def as_dict(self):
        return {field: getattr(self, field) for field in self.__dataclass_fields__}


class ImportError(Exception):
    pass


def _parse_int(value, row_number, field):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise ImportError(f"row {row_number}: invalid {field} '{value}'")


def _parse_decimal(value, row_number, field):
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ImportError(f"row {row_number}: invalid {field} '{value}'")


def _parse_state(value, row_number):
    state = str(value).strip().upper()
    if len(state) != 2 or not state.isalpha():
        raise ImportError(f"row {row_number}: invalid state '{value}'")
    return state


def iter_valid_rows(reader: csv.DictReader, source_file: str) -> Iterable[dict]:
    """Yield validated, normalized row dicts; skip invalid rows."""
    missing = [c for c in REQUIRED_COLUMNS if c not in reader.fieldnames]
    if missing:
        raise ImportError(f"missing required columns: {', '.join(missing)}")

    for row_number, row in enumerate(reader, start=2):  # header is row 1
        try:
            opis_id = _parse_int(row.get("OPIS Truckstop ID"), row_number, "OPIS Truckstop ID")
            name = str(row.get("Truckstop Name") or "").strip()
            address = str(row.get("Address") or "").strip()
            city = str(row.get("City") or "").strip()
            state = _parse_state(row.get("State"), row_number)
            rack_id = str(row.get("Rack ID") or "").strip() or None
            price = _parse_decimal(row.get("Retail Price"), row_number, "Retail Price")

            if not name:
                raise ImportError("missing station name")
            if not address:
                raise ImportError("missing address")
            if not city:
                raise ImportError("missing city")
            if price <= 0:
                raise ImportError("price must be positive")

            yield {
                "opis_truckstop_id": opis_id,
                "station_name": name,
                "address": address,
                "city": city,
                "state": state,
                "rack_id": rack_id,
                "retail_price": price,
                "source_file": source_file,
                "source_row_number": row_number,
            }
        except ImportError as exc:
            logger.warning("Skipping row %d: %s", row_number, exc)
            yield None  # sentinel for an invalid record


def _group_rows(rows):
    """Group valid rows by OPIS ID, preserving first-seen identity fields."""
    groups = {}
    order = []
    for row in rows:
        if row is None:
            continue
        oid = row["opis_truckstop_id"]
        if oid not in groups:
            groups[oid] = {"identity": row, "prices": []}
            order.append(oid)
        groups[oid]["prices"].append(row)
    return groups, order


def representative_price(station, policy=None):
    """Return the representative retail price for a station under *policy*.

    The source file has no price timestamps, so no observation can be claimed
    to be the "latest". The policy is therefore deterministic and disclosed to
    API consumers. Default policy comes from settings.
    """
    from django.conf import settings

    policy = policy or getattr(settings, "FUEL_PRICE_SELECTION_POLICY", "median")
    prices = list(
        station.prices.values_list("retail_price", flat=True).order_by(
            "source_file", "source_row_number", "id"
        )
    )
    if not prices:
        return None
    if policy == "median":
        return Decimal(statistics.median(prices))
    if policy == "mean":
        return sum(prices, Decimal("0")) / len(prices)
    if policy == "min":
        return min(prices)
    if policy == "max":
        return max(prices)
    if policy == "first":
        return prices[0]
    if policy == "last":
        return prices[-1]
    raise ValueError(f"unknown price selection policy: {policy}")


def import_csv(file_path, source_file=None, policy=None):
    """Import the source CSV file into FuelStation / FuelPrice.

    Uses bulk operations: one query to fetch existing stations, bulk_create for
    new stations/prices, bulk_update for existing stations whose identity
    fields were blank. All price observations are preserved (no deduplication
    by price).
    """
    from django.conf import settings

    policy = policy or getattr(settings, "FUEL_PRICE_SELECTION_POLICY", "median")
    if policy not in VALID_POLICIES:
        raise ValueError(f"unknown price selection policy: {policy}")
    if source_file is None:
        source_file = str(file_path)

    summary = ImportSummary()

    with open(file_path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows = list(iter_valid_rows(reader, source_file))

    summary.total_rows = len(rows)
    invalid_count = sum(1 for row in rows if row is None)
    summary.invalid_records_skipped = invalid_count

    groups, order = _group_rows([row for row in rows if row is not None])

    # Existing stations fetched in a single query (no per-row queries).
    existing_objects = {s.opis_truckstop_id: s for s in FuelStation.objects.filter(
        opis_truckstop_id__in=[oid for oid in order]
    )}

    stations_to_create = []
    stations_to_update = []
    price_rows = []  # (opis_id, price dict) - resolved to station PKs after creation
    seen_opis = set()

    for oid in order:
        group = groups[oid]
        identity = group["identity"]
        prices = group["prices"]

        distinct_prices = {p["retail_price"] for p in prices}
        if len(distinct_prices) > 1:
            summary.conflicting_price_stations += 1
        if len(prices) > 1:
            summary.duplicates_identified += len(prices) - 1

        station = existing_objects.get(oid)
        if station is None:
            stations_to_create.append(
                FuelStation(
                    opis_truckstop_id=oid,
                    station_name=identity["station_name"],
                    address=identity["address"],
                    city=identity["city"],
                    state=identity["state"],
                    geocoding_status=FuelStation.GeocodingStatus.PENDING,
                )
            )
            summary.stations_created += 1
        else:
            dirty = False
            if not station.station_name:
                station.station_name = identity["station_name"]
                dirty = True
            if not station.address:
                station.address = identity["address"]
                dirty = True
            if not station.city:
                station.city = identity["city"]
                dirty = True
            if not station.state:
                station.state = identity["state"]
                dirty = True
            if dirty:
                stations_to_update.append(station)
                summary.stations_updated += 1

        for price_row in prices:
            price_rows.append((oid, price_row))
        summary.prices_imported += len(prices)

    with transaction.atomic():
        if stations_to_create:
            FuelStation.objects.bulk_create(stations_to_create, batch_size=BATCH_SIZE)
        if stations_to_update:
            FuelStation.objects.bulk_update(
                stations_to_update,
                ["station_name", "address", "city", "state"],
                batch_size=BATCH_SIZE,
            )

        # Map OPIS ID -> database PK for every station touched by this import
        # (newly created and pre-existing) so price rows get the correct FK.
        station_pks = {
            opis_id: pk
            for opis_id, pk in FuelStation.objects.filter(
                opis_truckstop_id__in=order
            ).values_list("opis_truckstop_id", "pk")
        }

        prices_to_create = [
            FuelPrice(
                station_id=station_pks[oid],
                rack_id=price_row["rack_id"],
                retail_price=price_row["retail_price"],
                source_file=price_row["source_file"],
                source_row_number=price_row["source_row_number"],
            )
            for oid, price_row in price_rows
        ]
        if prices_to_create:
            FuelPrice.objects.bulk_create(prices_to_create, batch_size=BATCH_SIZE)

    # Stations imported from this file that still lack coordinates need
    # geocoding before they can participate in route optimization.
    summary.stations_requiring_geocoding = FuelStation.objects.filter(
        opis_truckstop_id__in=order,
        geocoding_status=FuelStation.GeocodingStatus.PENDING,
        latitude__isnull=True,
        longitude__isnull=True,
    ).count()

    logger.info("Import complete: %s", summary.as_dict())
    return summary


"""Geocode fuel stations that lack coordinates.

Usage:
    python manage.py geocode_fuel_stations --limit 50 --delay 1.1

Uses Nominatim/OpenStreetMap. Respects the 1 request/second usage policy by
sleeping GEOCODING_REQUEST_DELAY between requests. Resumable: only stations
with geocoding_status=PENDING are processed. Manually supplied coordinates
(status=MANUAL) are never overwritten.
"""

import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.fuel_stations.models import FuelStation

logger = logging.getLogger("fuel_route_optimizer")


class Command(BaseCommand):
    help = "Geocode pending fuel stations via Nominatim (OpenStreetMap)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=50,
            help="Maximum number of stations to geocode in this run.",
        )
        parser.add_argument(
            "--delay",
            type=float,
            default=None,
            help="Delay in seconds between requests (overrides settings).",
        )

    def handle(self, *args, **options):
        limit = options["limit"]
        delay = options["delay"]
        if delay is None:
            delay = settings.GEOCODING_REQUEST_DELAY

        from apps.routes.services import GeocodingService

        geocoder = GeocodingService()

        queryset = (
            FuelStation.objects.filter(
                geocoding_status=FuelStation.GeocodingStatus.PENDING
            )
            .exclude(latitude__isnull=False, longitude__isnull=False)
            .order_by("id")
        )
        total = queryset.count()
        self.stdout.write(
            f"{total} station(s) pending geocoding; processing up to {limit}"
        )

        geocoded = failed = skipped = 0
        processed = 0

        for station in queryset[:limit]:
            # Manually supplied coordinates take precedence.
            if station.geocoding_status == FuelStation.GeocodingStatus.MANUAL:
                skipped += 1
                continue

            query = self._build_query(station)
            self.stdout.write(f"[station {station.opis_truckstop_id}] {query}")
            result = geocoder.geocode(query)
            processed += 1
            if result is None:
                station.geocoding_status = FuelStation.GeocodingStatus.FAILED
                station.save(update_fields=["geocoding_status", "updated_at"])
                failed += 1
                self.stdout.write(self.style.WARNING("  -> geocoding failed"))
            else:
                lat, lon, display_name = result
                station.latitude = lat
                station.longitude = lon
                station.geocoding_status = FuelStation.GeocodingStatus.GEOCODED
                station.save(
                    update_fields=[
                        "latitude",
                        "longitude",
                        "geocoding_status",
                        "updated_at",
                    ]
                )
                geocoded += 1
                self.stdout.write(
                    self.style.SUCCESS(f"  -> {lat:.6f}, {lon:.6f} ({display_name})")
                )
            # Nominatim usage policy: max 1 request per second.
            if processed < min(limit, total):
                time.sleep(delay)

        self.stdout.write(self.style.SUCCESS(
            f"Geocoding run complete: processed={processed}, "
            f"geocoded={geocoded}, failed={failed}, skipped={skipped}"
        ))

    @staticmethod
    def _build_query(station):
        """Build a geocoding query from address, city, state.

        Addresses are highway intersections (e.g. "I-44, EXIT 283 & US-69");
        including city and state improves Nominatim accuracy.
        """
        import re

        # Extract highway identifiers (I-XX, US-XX, etc.) from the address
        # to simplify the query for Nominatim
        highways = re.findall(r'\b(?:I|US|SR|SH|HWY|HIGHWAY|ROUTE)-\d+\b', station.address, re.IGNORECASE)
        
        # If we found highways, use them instead of the full intersection description
        if highways:
            # Deduplicate while preserving order
            seen = set()
            unique_highways = []
            for h in highways:
                h_upper = h.upper()
                if h_upper not in seen:
                    seen.add(h_upper)
                    unique_highways.append(h_upper)
            address_part = ", ".join(unique_highways)
        else:
            address_part = station.address

        parts = [address_part, station.city, station.state, "USA"]
        return ", ".join(part for part in parts if part)


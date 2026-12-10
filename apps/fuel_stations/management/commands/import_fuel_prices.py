"""Import fuel prices from the source CSV file.

Usage:
    python manage.py import_fuel_prices --file data/fuel-prices/fuel-prices-for-be-assessment.csv
    python manage.py import_fuel_prices --file /path/to/file.csv --source-file assessment_v1 --policy median
"""

import logging

from django.core.management.base import BaseCommand, CommandError

from apps.fuel_stations.services import VALID_POLICIES, import_csv

logger = logging.getLogger("fuel_route_optimizer")


class Command(BaseCommand):
    help = "Import fuel prices from the OPIS CSV assessment dataset."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            required=True,
            help="Path to the source CSV file.",
        )
        parser.add_argument(
            "--source-file",
            default=None,
            help="Source file label stored with each price record.",
        )
        parser.add_argument(
            "--policy",
            default="median",
            choices=sorted(VALID_POLICIES),
            help="Representative price selection policy (default: median).",
        )

    def handle(self, *args, **options):
        file_path = options["file"]
        source_file = options["source_file"]
        policy = options["policy"]

        try:
            summary = import_csv(file_path, source_file=source_file, policy=policy)
        except FileNotFoundError:
            raise CommandError(f"File not found: {file_path}")
        except Exception as exc:  # noqa: BLE001
            logger.exception("Import failed")
            raise CommandError(f"Import failed: {exc}")

        self.stdout.write(self.style.SUCCESS("Fuel price import complete:"))
        for key, value in summary.as_dict().items():
            label = key.replace("_", " ").title()
            self.stdout.write(f"  {label}: {value}")


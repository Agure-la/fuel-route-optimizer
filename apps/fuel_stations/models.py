from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _


class FuelStation(models.Model):
    """A fuel station identity observed in the source price file.

    The OPIS Truckstop ID identifies a physical truckstop. The source file may
    contain several price observations for the same station (same ID, possibly
    different prices), which is why FuelPrice is a separate model without any
    uniqueness constraint on the OPIS ID.
    """

    class GeocodingStatus(models.TextChoices):
        PENDING = "pending", _("Pending")
        GEOCODED = "geocoded", _("Geocoded")
        FAILED = "failed", _("Failed")
        MANUAL = "manual", _("Manual")

    opis_truckstop_id = models.IntegerField(
        db_index=True,
        unique=True,
        help_text="OPIS Truckstop ID from the source file (station identity).",
    )
    station_name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, db_index=True)
    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="Geocoded or manually supplied latitude.",
    )
    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="Geocoded or manually supplied longitude.",
    )
    geocoding_status = models.CharField(
        max_length=10,
        choices=GeocodingStatus.choices,
        default=GeocodingStatus.PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["state", "geocoding_status"]),
            models.Index(fields=["latitude", "longitude"]),
        ]
        ordering = ["opis_truckstop_id"]

    def __str__(self):
        return f"{self.station_name} ({self.city}, {self.state})"

    @property
    def has_coordinates(self):
        return self.latitude is not None and self.longitude is not None

    @property
    def representative_price(self):
        """Current representative retail price according to the configured policy.

        Returns None when the station has no price observations.
        """
        from apps.fuel_stations.services import representative_price

        return representative_price(self)


class FuelPrice(models.Model):
    """A single fuel-price observation for a station.

    No uniqueness constraint is imposed: the source file legitimately contains
    multiple price observations for the same station (same OPIS ID), and all of
    them are preserved.
    """

    station = models.ForeignKey(
        FuelStation,
        on_delete=models.CASCADE,
        related_name="prices",
        db_index=True,
    )
    rack_id = models.CharField(
        max_length=50,
        blank=True,
        default="",
        db_index=True,
        help_text="OPIS Rack ID associated with this price observation.",
    )
    retail_price = models.DecimalField(
        max_digits=9,
        decimal_places=4,
        validators=[MinValueValidator(0)],
        help_text="Retail price per gallon in USD.",
    )
    source_file = models.CharField(max_length=255)
    imported_at = models.DateTimeField(auto_now_add=True, db_index=True)
    source_row_number = models.PositiveIntegerField(
        help_text="1-based row number within the source file."
    )

    class Meta:
        indexes = [
            models.Index(fields=["station", "-imported_at"]),
            models.Index(fields=["retail_price"]),
        ]
        ordering = ["-imported_at", "-id"]

    def __str__(self):
        return f"{self.station} @ {self.retail_price} ({self.imported_at})"


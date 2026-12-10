from django.contrib import admin

from apps.fuel_stations.models import FuelPrice, FuelStation


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = [
        "opis_truckstop_id",
        "station_name",
        "city",
        "state",
        "geocoding_status",
        "created_at",
    ]
    list_filter = ["state", "geocoding_status"]
    search_fields = ["station_name", "city", "address", "opis_truckstop_id"]
    ordering = ["opis_truckstop_id"]
    readonly_fields = ["created_at", "updated_at"]


@admin.register(FuelPrice)
class FuelPriceAdmin(admin.ModelAdmin):
    list_display = ["station", "rack_id", "retail_price", "imported_at", "source_row_number"]
    list_filter = ["imported_at"]
    search_fields = ["station__station_name", "station__city", "station__state"]
    ordering = ["-imported_at", "-id"]
    readonly_fields = ["imported_at"]


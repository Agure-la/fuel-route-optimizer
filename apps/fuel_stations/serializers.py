from rest_framework import serializers

from apps.fuel_stations.models import FuelPrice, FuelStation


class FuelPriceSerializer(serializers.ModelSerializer):
    station_id = serializers.IntegerField(source="station.opis_truckstop_id", read_only=True)

    class Meta:
        model = FuelPrice
        fields = [
            "id",
            "station_id",
            "rack_id",
            "retail_price",
            "source_file",
            "imported_at",
            "source_row_number",
        ]


class FuelStationSerializer(serializers.ModelSerializer):
    representative_price = serializers.SerializerMethodField()
    price_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = FuelStation
        fields = [
            "id",
            "opis_truckstop_id",
            "station_name",
            "address",
            "city",
            "state",
            "latitude",
            "longitude",
            "geocoding_status",
            "representative_price",
            "price_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_representative_price(self, station):
        price = station.representative_price
        return None if price is None else str(price)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Eagerly annotated price_count may be missing; fall back gracefully.
        if "price_count" not in data or data["price_count"] is None:
            data["price_count"] = instance.prices.count()
        return data


class FuelStationListSerializer(serializers.ModelSerializer):
    class Meta:
        model = FuelStation
        fields = [
            "id",
            "opis_truckstop_id",
            "station_name",
            "address",
            "city",
            "state",
            "latitude",
            "longitude",
            "geocoding_status",
        ]



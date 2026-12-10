from rest_framework import filters, generics

from apps.fuel_stations.models import FuelStation
from apps.fuel_stations.serializers import FuelStationSerializer


class FuelStationListCreateView(generics.ListCreateAPIView):
    """List fuel stations with pagination and filtering.

    Query parameters: state, city, geocoding_status, opis_truckstop_id,
    min_lat/max_lat/min_lon/max_lon (bounding box), search, ordering.
    """

    serializer_class = FuelStationSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["station_name", "city", "address"]
    ordering_fields = ["opis_truckstop_id", "station_name", "city", "state", "created_at"]
    ordering = ["opis_truckstop_id"]

    def get_queryset(self):
        queryset = FuelStation.objects.all()
        params = self.request.query_params

        state = params.get("state")
        if state:
            queryset = queryset.filter(state__iexact=state)
        city = params.get("city")
        if city:
            queryset = queryset.filter(city__icontains=city)
        status_param = params.get("geocoding_status")
        if status_param:
            queryset = queryset.filter(geocoding_status=status_param)
        opis_id = params.get("opis_truckstop_id")
        if opis_id:
            queryset = queryset.filter(opis_truckstop_id=opis_id)

        min_lat = params.get("min_lat")
        max_lat = params.get("max_lat")
        min_lon = params.get("min_lon")
        max_lon = params.get("max_lon")
        if min_lat:
            queryset = queryset.filter(latitude__gte=min_lat)
        if max_lat:
            queryset = queryset.filter(latitude__lte=max_lat)
        if min_lon:
            queryset = queryset.filter(longitude__gte=min_lon)
        if max_lon:
            queryset = queryset.filter(longitude__lte=max_lon)
        return queryset


class FuelStationDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = FuelStation.objects.all()
    serializer_class = FuelStationSerializer
    lookup_field = "id"

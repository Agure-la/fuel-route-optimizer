from django.urls import path

from apps.fuel_stations.views import FuelStationDetailView, FuelStationListCreateView

app_name = "fuel_stations"

urlpatterns = [
    path("", FuelStationListCreateView.as_view(), name="list"),
    path("<int:id>/", FuelStationDetailView.as_view(), name="detail"),
]


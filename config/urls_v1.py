from django.urls import include, path

urlpatterns = [
    path("fuel-stations/", include("apps.fuel_stations.urls")),
    path("routes/", include("apps.routes.urls")),
]

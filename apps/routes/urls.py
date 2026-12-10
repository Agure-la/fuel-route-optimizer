from django.urls import path

from apps.routes.views import HealthView, OptimizeRouteView

app_name = "routes"

urlpatterns = [
    path("optimize/", OptimizeRouteView.as_view(), name="optimize"),
    path("health/", HealthView.as_view(), name="health"),
]


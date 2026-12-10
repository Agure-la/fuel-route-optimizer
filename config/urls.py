from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("config.urls_v1")),
    path("api/schema/", include("config.urls_schema")),
]

if settings.DEBUG:  # pragma: no cover - development only
    urlpatterns += [
        path("api-auth/", include("rest_framework.urls")),
    ]

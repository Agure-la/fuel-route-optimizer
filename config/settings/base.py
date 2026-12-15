import os
from pathlib import Path

import dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # project root
APPS_DIR = BASE_DIR / "apps"

dotenv.load_dotenv(BASE_DIR / ".env", override=False)

from django.core.exceptions import ImproperlyConfigured  # noqa: E402


def env(key, default=None):
    return os.environ.get(key, default)


def env_bool(key, default=False):
    value = os.environ.get(key)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(key, default=()):
    value = os.environ.get(key)
    if not value:
        return list(default)
    return [item.strip() for item in value.split(",") if item.strip()]


def env_float(key, default):
    return float(os.environ.get(key, default))


SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-insecure-secret-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", ["*"])

# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "apps.fuel_stations",
    "apps.routes",
    "apps.optimization",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Database: MySQL 8.0. Credentials must be provided via environment variables.
# .env.example documents the expected variables (never commit real values).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": env("MYSQL_DATABASE", "fuel_route_optimizer"),
        "USER": env("MYSQL_USER", "root"),
        "PASSWORD": env("MYSQL_PASSWORD", "CHANGE_ME"),
        "HOST": env("MYSQL_HOST", "localhost"),
        "PORT": env("MYSQL_PORT", "3306"),
        "OPTIONS": {
            "charset": "utf8mb4",
            "sql_mode": "STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION",
        },
    }
}

# Cache: Redis when REDIS_URL is provided (with django-redis), otherwise a
# process-local cache. DatabaseCache is the documented production fallback.
if env("REDIS_URL"):
    try:
        import django_redis  # noqa: F401  (optional dependency)

        CACHES = {
            "default": {
                "BACKEND": "django_redis.cache.RedisCache",
                "LOCATION": env("REDIS_URL"),
                "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
            },
            "routes": {
                "BACKEND": "django_redis.cache.RedisCache",
                "LOCATION": env("REDIS_URL"),
                "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
            },
        }
    except ImportError:  # pragma: no cover - django-redis not installed
        CACHES = {
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": "fuel-route-optimizer-default",
            },
            "routes": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": "fuel-route-optimizer-routes",
            },
        }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "fuel-route-optimizer-default",
        },
        "routes": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "fuel-route-optimizer-routes",
        },
    }

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internationalization
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Django REST Framework
REST_FRAMEWORK = {
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_RENDERER_CLASSES": ("rest_framework.renderers.JSONRenderer",),
    "DEFAULT_PARSER_CLASSES": ("rest_framework.parsers.JSONParser",),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.routes.exceptions.custom_exception_handler",
}

# drf-spectacular / OpenAPI
SPECTACULAR_SETTINGS = {
    "TITLE": "USA Fuel Route Optimizer API",
    "DESCRIPTION": (
        "Calculates driving routes between USA locations and recommends "
        "cost-optimal fuel stops for a 500-mile range, 10 MPG vehicle."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
}

# Logging
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[%(asctime)s] %(levelname)s %(name)s %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": env("DJANGO_LOG_LEVEL", "INFO"),
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": env("DJANGO_LOG_LEVEL", "INFO"),
            "propagate": False,
        },
        "fuel_route_optimizer": {
            "handlers": ["console"],
            "level": env("DJANGO_LOG_LEVEL", "INFO"),
            "propagate": False,
        },
    },
}

# ---------------------------------------------------------------------------
# Application-specific configuration
# ---------------------------------------------------------------------------

# Vehicle constraints
FUEL_MAX_RANGE_MILES = env_float("FUEL_MAX_RANGE_MILES", 500)
FUEL_EFFICIENCY_MPG = env_float("FUEL_EFFICIENCY_MPG", 10)
FUEL_CAPACITY_GALLONS = env_float("FUEL_CAPACITY_GALLONS", 50)
FUEL_DEFAULT_INITIAL_GALLONS = env_float("FUEL_DEFAULT_INITIAL_GALLONS", 50)
# Gallons consumed per mile = 1 / MPG
FUEL_CONSUMPTION_GALLONS_PER_MILE = 1.0 / FUEL_EFFICIENCY_MPG
# Maximum range implied by capacity and efficiency is validated below.
FUEL_MAX_RANGE_CALCULATED_MILES = FUEL_CAPACITY_GALLONS * FUEL_EFFICIENCY_MPG

# Routing API
ROUTING_API_BASE_URL = env("ROUTING_API_BASE_URL", "https://router.project-osrm.org")
ROUTING_API_TIMEOUT = env_float("ROUTING_API_TIMEOUT", 15)
GEOCODING_API_TIMEOUT = env_float("GEOCODING_API_TIMEOUT", 15)
ROUTING_CACHE_TTL = int(env("ROUTING_CACHE_TTL", 86400))
ROUTING_PROFILE = "driving"

# Geocoding API (Nominatim/OpenStreetMap)
GEOCODING_API_BASE_URL = env("GEOCODING_API_BASE_URL", "https://nominatim.openstreetmap.org")
GEOCODING_USER_AGENT = env("GEOCODING_USER_AGENT", "fuel-route-optimizer/1.0")
GEOCODING_REQUEST_DELAY = env_float("GEOCODING_REQUEST_DELAY", 1.1)

# HTTP client TLS verification. Set to False when the environment's CA bundle
# is missing or broken (e.g. corporate SSL intercept, no certifi installed).
HTTP_CLIENT_VERIFY_SSL = env_bool("HTTP_CLIENT_VERIFY_SSL", True)

# Optimization
MAX_ROUTE_DEVIATION_MILES = env_float("MAX_ROUTE_DEVIATION_MILES", 5.0)
FUEL_PRICE_SELECTION_POLICY = env("FUEL_PRICE_SELECTION_POLICY", "median")
VALID_PRICE_SELECTION_POLICIES = {"median", "mean", "min", "max", "first", "last"}

# USA bounds (coarse pre-check for lat/lon inputs; geocode results are checked
# against the country code as well). Covers continental USA, Alaska, Hawaii.
USA_MIN_LAT = env_float("USA_MIN_LAT", 17.0)
USA_MAX_LAT = env_float("USA_MAX_LAT", 72.0)
USA_MIN_LON = env_float("USA_MIN_LON", -180.0)
USA_MAX_LON = env_float("USA_MAX_LON", -65.0)

CURRENCY = "USD"

# Derived validation
if FUEL_MAX_RANGE_CALCULATED_MILES != FUEL_MAX_RANGE_MILES:
    raise ImproperlyConfigured(
        "FUEL_MAX_RANGE_MILES must equal FUEL_CAPACITY_GALLONS * "
        "FUEL_EFFICIENCY_MPG "
        f"({FUEL_MAX_RANGE_CALCULATED_MILES}), got {FUEL_MAX_RANGE_MILES}."
    )
if FUEL_PRICE_SELECTION_POLICY not in VALID_PRICE_SELECTION_POLICIES:
    raise ImproperlyConfigured(
        f"FUEL_PRICE_SELECTION_POLICY must be one of "
        f"{sorted(VALID_PRICE_SELECTION_POLICIES)}, "
        f"got {FUEL_PRICE_SELECTION_POLICY!r}."
    )

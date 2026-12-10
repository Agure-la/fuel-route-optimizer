from .base import *  # noqa: F401,F403

DEBUG = True
ALLOWED_HOSTS = ["*"]
INTERNAL_IPS = ["127.0.0.1", "localhost"]

# Email backend for local development (console output)
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Allow insecure cookies/sessions during local development
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False

# More verbose logging in development
LOGGING["root"]["level"] = "DEBUG"  # noqa: F405
LOGGING["loggers"]["fuel_route_optimizer"]["level"] = "DEBUG"  # noqa: F405

from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.views import exception_handler as drf_exception_handler


class RoutingError(Exception):
    """Raised when the routing provider fails."""

    def __init__(self, message, status_code=status.HTTP_502_BAD_GATEWAY, provider=None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.provider = provider


class RouteUnreachable(Exception):
    """Raised when the journey cannot be completed within vehicle constraints."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


class OptimizationError(Exception):
    """Raised when the optimization cannot produce a plan."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def custom_exception_handler(exc, context):
    """Envelope all error responses consistently."""
    response = drf_exception_handler(exc, context)
    if response is not None:
        error_payload = {"success": False, "error": response.data}
        if isinstance(exc, APIException) and getattr(exc, "error_code", None):
            error_payload["error_code"] = exc.error_code
        response.data = error_payload
    return response

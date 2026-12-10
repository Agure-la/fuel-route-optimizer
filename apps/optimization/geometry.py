"""Geospatial helpers for route geometry and station projection.

The route geometry is a GeoJSON LineString of [lat, lon] vertices. Station
positions are projected onto the route so that every distance is measured
along the actual driving path, not as the crow flies.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1, lon1, lat2, lon2):
    """Great-circle distance between two points in miles."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


@dataclass(frozen=True)
class RoutePoint:
    lat: float
    lon: float


def decode_geometry(coordinates: Iterable[Sequence[float]]) -> list[RoutePoint]:
    """Decode GeoJSON [lat, lon] coordinates into route points."""
    points = []
    for coord in coordinates:
        lat, lon = float(coord[0]), float(coord[1])
        points.append(RoutePoint(lat=lat, lon=lon))
    return points


def cumulative_distances(points: list[RoutePoint]) -> list[float]:
    """Cumulative driving distance (miles) at each route vertex."""
    cumulative = [0.0]
    for i in range(1, len(points)):
        segment = haversine_miles(
            points[i - 1].lat, points[i - 1].lon, points[i].lat, points[i].lon
        )
        cumulative.append(cumulative[-1] + segment)
    return cumulative


def project_point_on_route(
    station_lat: float,
    station_lon: float,
    points: list[RoutePoint],
    cumulative: list[float],
):
    """Project a station onto the route.

    Returns (along_mile, nearest_lat, nearest_lon, off_route_miles) where
    along_mile is the cumulative distance from the route start to the nearest
    route point, and off_route_miles is the straight-line distance from the
    station to that route point.
    """
    best = None
    for i in range(len(points) - 1):
        p1, p2 = points[i], points[i + 1]
        seg_len = cumulative[i + 1] - cumulative[i]
        if seg_len <= 0:
            continue
        # Projection parameter t of the station onto segment p1->p2
        # (equirectangular approximation for the projection math).
        lat1, lon1 = math.radians(p1.lat), math.radians(p1.lon)
        lat2, lon2 = math.radians(p2.lat), math.radians(p2.lon)
        lat, lon = math.radians(station_lat), math.radians(station_lon)

        dx = (lon2 - lon1) * math.cos((lat1 + lat2) / 2)
        dy = lat2 - lat1
        seg_dx = dx
        seg_dy = dy
        seg_len2 = seg_dx * seg_dx + seg_dy * seg_dy
        if seg_len2 <= 0:
            continue
        t = ((lat - lat1) * seg_dy + (lon - lon1) * seg_dx) / seg_len2
        t = max(0.0, min(1.0, t))
        nearest_lat = math.degrees(lat1 + t * seg_dy)
        nearest_lon = math.degrees(lon1 + t * seg_dx)
        dist = haversine_miles(station_lat, station_lon, nearest_lat, nearest_lon)
        along = cumulative[i] + t * seg_len
        if best is None or dist < best[3]:
            best = (along, nearest_lat, nearest_lon, dist)
    if best is None:
        best = (0.0, points[0].lat, points[0].lon, haversine_miles(station_lat, station_lon, points[0].lat, points[0].lon))
    return best

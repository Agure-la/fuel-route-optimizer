"""Fuel-stop optimization.

Algorithm: constrained minimum-cost refueling solved with a priority-queue
greedy (the classic "gas station" / minimum-cost refueling algorithm).

Why this algorithm is appropriate:
- Fuel is divisible and partial purchases are allowed, so the problem has the
  greedy-choice property: at any point, burning the cheapest fuel available in
  the tank is never worse than burning costlier fuel (exchange argument).
- Stations are processed in along-route order; a min-heap of stations already
  passed holds the fuel we could have bought there. When the tank would go
  empty before the next decision point, we retroactively buy the cheapest
  available fuel just enough to cover the deficit.
- Tank capacity limits how much fuel could have been bought at each passed
  station (avail = capacity - fuel in tank when passing).
- This yields the globally optimal total expenditure for the continuous,
  divisible-fuel model, considering the entire trip rather than local choices.
- Every recommended stop is provably reachable: the tank level is kept >= 0 at
  all times and every leg (route miles + station detour) is checked against the
  500-mile maximum range.

Fuel accounting assumptions (documented and configurable):
- The vehicle starts with `initial_fuel_gallons` in the tank (default 50 =
  full tank). Initial fuel is NOT counted as purchased during the trip.
- Partial purchases are allowed; the tank may end the trip with leftover fuel.
- Detour to a station consumes fuel from the tank (round trip to the nearest
  route point), charged against the leg arriving at that station.
- The destination must be reachable; otherwise the request is rejected.
"""

from __future__ import annotations

import heapq
import logging
import time
from dataclasses import dataclass, field
from decimal import Decimal

from apps.optimization.geometry import (
    cumulative_distances,
    decode_geometry,
    project_point_on_route,
)

logger = logging.getLogger("fuel_route_optimizer")

EPS = 1e-6


class RouteUnreachable(Exception):
    pass


@dataclass
class StationInfo:
    station: object
    mile: float  # cumulative distance from route start (miles)
    price: Decimal  # representative price per gallon
    detour_miles: float  # round-trip detour distance (miles)


@dataclass
class Stop:
    station: object
    distance_from_start_miles: float
    gallons_to_purchase: float
    fuel_price_per_gallon: Decimal
    fuel_cost: Decimal
    detour_distance_miles: float


@dataclass
class PlanResult:
    stops: list[Stop] = field(default_factory=list)
    total_gallons_consumed: float = 0.0
    total_gallons_purchased: float = 0.0
    total_cost: Decimal = Decimal("0")
    number_of_stops: int = 0
    execution_time_seconds: float = 0.0
    stations_considered: int = 0
    stations_filtered_out: int = 0


class FuelOptimizer:
    def __init__(
        self,
        max_range_miles,
        mpg,
        capacity_gallons,
        consumption_gallons_per_mile,
        max_deviation_miles,
    ):
        self.max_range_miles = float(max_range_miles)
        self.mpg = float(mpg)
        self.capacity_gallons = float(capacity_gallons)
        self.consumption = float(consumption_gallons_per_mile)
        self.max_deviation_miles = float(max_deviation_miles)
        # Sanity: capacity * mpg must equal max range (validated in settings).
        if abs(self.capacity_gallons * self.mpg - self.max_range_miles) > EPS:
            raise ValueError(
                "capacity_gallons * mpg must equal max_range_miles"
            )

    def plan(self, route, stations, initial_fuel):
        start = time.perf_counter()
        initial_fuel = float(initial_fuel)
        if initial_fuel < 0 or initial_fuel > self.capacity_gallons:
            raise ValueError("initial fuel out of range")

        points = decode_geometry(route.geometry["coordinates"])
        cumulative = cumulative_distances(points)
        total_distance = cumulative[-1] if cumulative else 0.0

        result = PlanResult()

        # Origin == destination: nothing to do.
        if total_distance <= EPS:
            result.execution_time_seconds = time.perf_counter() - start
            return result

        # --- Geospatial filtering ---------------------------------------
        candidates = []
        for station in stations:
            lat = float(station.latitude)
            lon = float(station.longitude)
            along, nearest_lat, nearest_lon, off_route = project_point_on_route(
                lat, lon, points, cumulative
            )
            # Station must project onto the route within the trip and within
            # the configured maximum deviation from the route.
            if along < -EPS or along > total_distance + EPS:
                continue
            if off_route > self.max_deviation_miles:
                continue
            price = self._station_price(station)
            if price is None:
                continue
            # Detour: station-supplied value when available (stubs/tests),
            # otherwise round trip from the nearest route point (real stations).
            detour_miles = float(
                getattr(station, "detour_miles", 2.0 * off_route) or 0.0
            )
            candidates.append(
                StationInfo(
                    station=station,
                    mile=max(0.0, min(total_distance, along)),
                    price=price,
                    detour_miles=detour_miles,
                )
            )

        candidates.sort(key=lambda s: (s.mile, s.station.id))
        result.stations_considered = len(stations)
        result.stations_filtered_out = len(stations) - len(candidates)

        # --- Minimum-cost refueling (priority queue) --------------------
        tank = initial_fuel
        prev_mile = 0.0
        heap = []  # (price, index, available gallons at passing time)
        purchases = [0.0] * len(candidates)
        total_cost = Decimal("0")
        total_purchased = Decimal("0")

        for index, info in enumerate(candidates):
            leg_miles = (info.mile - prev_mile) + info.detour_miles
            fuel_needed = leg_miles * self.consumption
            tank -= fuel_needed

            if tank < 0 and -tank <= 1e-3:
                tank = 0.0  # floating-point noise, not a real deficit
            while tank < -EPS and heap:
                price, idx, avail = heapq.heappop(heap)
                if avail <= 0:
                    continue  # station's tank space was already exhausted
                need = -tank
                if need <= 1e-3:
                    tank = 0.0
                    break
                buy = min(avail, need)
                tank += buy
                purchases[idx] += buy
                total_cost += Decimal(str(buy)) * price
                total_purchased += Decimal(str(buy))

            if tank < -EPS:
                raise RouteUnreachable(
                    f"Cannot reach '{info.station.station_name}' at "
                    f"mile {info.mile:.1f}: no fuel available within "
                    f"{self.max_range_miles}-mile range."
                )
            if tank < 0:
                tank = 0.0

            # Fuel that could have been bought at this station is limited by
            # tank space available when passing it.
            heapq.heappush(heap, (info.price, index, self.capacity_gallons - tank))
            prev_mile = info.mile

        # Final leg to the destination (no detour).
        fuel_needed = (total_distance - prev_mile) * self.consumption
        tank -= fuel_needed
        while tank < -EPS and heap:
            price, idx, avail = heapq.heappop(heap)
            if avail <= 0:
                continue
            need = -tank
            if need <= 1e-3:
                tank = 0.0
                break
            buy = min(avail, need)
            tank += buy
            purchases[idx] += buy
            total_cost += Decimal(str(buy)) * price
            total_purchased += Decimal(str(buy))

        if tank < -EPS:
            raise RouteUnreachable(
                f"Destination is {total_distance:.1f} miles away and cannot be "
                f"reached within the {self.max_range_miles}-mile range."
            )

        # --- Build stop list --------------------------------------------
        previous_stop_mile = 0.0
        for info, bought in zip(candidates, purchases):
            if bought <= max(EPS, 1e-3):
                continue  # ignore floating-point noise purchases
            fuel_cost = Decimal(str(bought)) * info.price
            result.stops.append(
                Stop(
                    station=info.station,
                    distance_from_start_miles=info.mile,
                    gallons_to_purchase=bought,
                    fuel_price_per_gallon=info.price,
                    fuel_cost=fuel_cost,
                    detour_distance_miles=info.detour_miles,
                )
            )

        detours_made = sum(s.detour_distance_miles for s in result.stops)
        result.total_gallons_consumed = (
            total_distance + detours_made
        ) * self.consumption
        result.total_gallons_purchased = float(total_purchased)
        result.total_cost = total_cost
        result.number_of_stops = len(result.stops)
        result.execution_time_seconds = time.perf_counter() - start
        logger.info(
            "Optimization complete: %d stops, %.2f gallons purchased, $%s cost",
            result.number_of_stops,
            result.total_gallons_purchased,
            result.total_cost,
        )
        return result

    def _station_price(self, station):
        price = station.representative_price
        if price is None:
            return None
        return Decimal(str(price))



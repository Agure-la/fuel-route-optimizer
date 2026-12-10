"""Tests for the fuel-stop optimization algorithm.

Stubs are used instead of Django model instances so the algorithm can be
tested in isolation without database access.
"""

from decimal import Decimal

import pytest

from apps.optimization.services import FuelOptimizer, RouteUnreachable


class StubStation:
    def __init__(self, station_id, name, mile, price, detour_miles=0.0):
        self.id = station_id
        self.station_name = name
        # Place the station essentially on the route (equator-ish line) at the
        # given along-route mile so projections land at the intended mile.
        self.latitude = 0.0
        self.longitude = mile * DEGREES_PER_MILE
        self._price = price
        self._detour = detour_miles
        self.representative_price = Decimal(str(price))

    @property
    def detour_miles(self):
        return self._detour


# Miles per degree of longitude at the equator, so haversine(route) == spec miles exactly.
DEGREES_PER_MILE = 1.0 / 69.0933


def _route(distance_miles, coordinates=None):
    coordinates = coordinates or [
        [0.0, 0.0],
        [0.0, distance_miles * DEGREES_PER_MILE],
    ]

    class Route:
        pass

    Route.distance_miles = float(distance_miles)
    Route.duration_minutes = distance_miles / 60.0 * 60.0
    Route.geometry = {"type": "LineString", "coordinates": coordinates}
    return Route()


def _stations(specs):
    """specs: list of (id, name, mile, price[, detour])."""
    stations = []
    for spec in specs:
        sid, name, mile, price = spec[:4]
        detour = spec[4] if len(spec) > 4 else 0.0
        stations.append(StubStation(sid, name, mile, price, detour))
    return stations


OPTIMIZER_KWARGS = dict(
    max_range_miles=500,
    mpg=10,
    capacity_gallons=50,
    consumption_gallons_per_mile=0.1,
    max_deviation_miles=5.0,
)


@pytest.mark.django_db
class TestOptimizer:
    def test_short_trip_no_stops(self):
        """Trip within range on initial fuel: no stops, no purchases."""
        plan = FuelOptimizer(**OPTIMIZER_KWARGS).plan(
            _route(300), _stations([]), initial_fuel=50
        )
        assert plan.number_of_stops == 0
        assert plan.total_gallons_purchased == 0
        assert plan.total_cost == Decimal("0")
        assert plan.total_gallons_consumed == pytest.approx(30.0, rel=1e-2)

    def test_origin_equals_destination(self):
        plan = FuelOptimizer(**OPTIMIZER_KWARGS).plan(
            _route(0), _stations([]), initial_fuel=50
        )
        assert plan.number_of_stops == 0
        assert plan.total_gallons_consumed == 0.0

    def test_one_stop_partial_purchase(self):
        """600-mile trip, one station at 300 mi. Buy only what is needed."""
        plan = FuelOptimizer(**OPTIMIZER_KWARGS).plan(
            _route(600), _stations([(1, "Mid", 300, 3.00)]), initial_fuel=50
        )
        assert plan.number_of_stops == 1
        stop = plan.stops[0]
        assert stop.distance_from_start_miles == pytest.approx(300.0, rel=1e-2)
        # Arrive with 20 gal, need 30 more -> buy 10.
        assert stop.gallons_to_purchase == pytest.approx(10.0, rel=1e-2)
        assert float(stop.fuel_cost) == pytest.approx(30.00, rel=1e-2)
        assert plan.total_gallons_purchased == pytest.approx(10.0, rel=1e-2)
        assert float(plan.total_cost) == pytest.approx(30.00, rel=1e-2)

    def test_cheaper_later_station_wins(self):
        """Global optimum: defer purchase to cheaper station later."""
        plan = FuelOptimizer(**OPTIMIZER_KWARGS).plan(
            _route(800),
            _stations([(1, "Expensive", 200, 4.00), (2, "Cheap", 500, 2.00)]),
            initial_fuel=50,
        )
        assert plan.number_of_stops == 1
        stop = plan.stops[0]
        assert stop.station.station_name == "Cheap"
        assert stop.gallons_to_purchase == pytest.approx(30.0, rel=1e-2)
        assert float(plan.total_cost) == pytest.approx(60.00, rel=1e-2)

    def test_station_at_exactly_max_range(self):
        """Station exactly 500 miles away is reachable."""
        plan = FuelOptimizer(**OPTIMIZER_KWARGS).plan(
            _route(750),
            _stations([(1, "Far", 500, 3.00)]),
            initial_fuel=50,
        )
        assert plan.number_of_stops == 1
        assert plan.stops[0].distance_from_start_miles == pytest.approx(500.0, rel=1e-2)
        assert plan.stops[0].gallons_to_purchase == pytest.approx(25.0, rel=1e-2)
        assert float(plan.total_cost) == pytest.approx(75.00, rel=1e-2)

    def test_no_station_within_range_unreachable(self):
        """600-mile trip with no stations: exceeds 500-mile range."""
        with pytest.raises(RouteUnreachable):
            FuelOptimizer(**OPTIMIZER_KWARGS).plan(
                _route(600), _stations([]), initial_fuel=50
            )

    def test_station_beyond_range_unreachable(self):
        """The only station is beyond the 500-mile range."""
        with pytest.raises(RouteUnreachable):
            FuelOptimizer(**OPTIMIZER_KWARGS).plan(
                _route(600), _stations([(1, "Far", 600, 1.00)]), initial_fuel=50
            )

    def test_cheap_unreachable_station_skipped(self):
        """Cheap station at 550 mi can only be reached via an expensive stop."""
        plan = FuelOptimizer(**OPTIMIZER_KWARGS).plan(
            _route(600),
            _stations([(1, "Expensive", 100, 5.00), (2, "Cheap", 550, 1.00)]),
            initial_fuel=50,
        )
        assert plan.number_of_stops == 2
        assert plan.stops[0].station.station_name == "Expensive"
        assert plan.stops[1].station.station_name == "Cheap"
        assert plan.stops[1].distance_from_start_miles == pytest.approx(550.0, rel=1e-2)

    def test_initial_fuel_accounting(self):
        """Initial fuel is consumed but not purchased."""
        plan = FuelOptimizer(**OPTIMIZER_KWARGS).plan(
            _route(300),
            _stations([(1, "Mid", 150, 4.00)]),
            initial_fuel=20,
        )
        assert plan.number_of_stops == 1
        # Start 20 gal, drive 150 mi (15 gal) -> 5 left. Need 15 more -> buy 10.
        assert plan.stops[0].gallons_to_purchase == pytest.approx(10.0, rel=1e-2)
        assert plan.total_gallons_purchased == pytest.approx(10.0, rel=1e-2)
        assert plan.total_gallons_consumed == pytest.approx(30.0, rel=1e-2)
        assert float(plan.total_cost) == pytest.approx(40.00, rel=1e-2)

    def test_identical_prices_deterministic(self):
        plan = FuelOptimizer(**OPTIMIZER_KWARGS).plan(
            _route(600),
            _stations([(1, "A", 300, 3.00), (2, "B", 400, 3.00)]),
            initial_fuel=50,
        )
        assert plan.number_of_stops == 1
        # Both identical: earliest station used.
        assert plan.stops[0].station.station_name == "A"

    def test_detour_counts_toward_range(self):
        """A large detour consumes range and can make a trip infeasible."""
        with pytest.raises(RouteUnreachable):
            FuelOptimizer(**OPTIMIZER_KWARGS).plan(
                _route(510),
                _stations([(1, "Far", 500, 3.00, 60.0)]),
                initial_fuel=50,
            )

    def test_max_range_is_capacity_times_mpg(self):
        optimizer = FuelOptimizer(**OPTIMIZER_KWARGS)
        assert optimizer.max_range_miles == optimizer.capacity_gallons * optimizer.mpg



"""When the car charges. Worked out before the battery plan, where the car is part of the load.

Pure functions: no I/O and no clock.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from .models import SLOT_HOURS, SLOT_MINUTES, EvRequest, PlanRequest, Settings

EXTERNAL_SLOTS = 4  # a car that something else controls is expected to go on for this long
DONE_WH = 1e-6  # less than this left is rounding, and must not use another quarter-hour


class HouseWithCar(Protocol):
    """What the car's schedule depends on: a plan request or a finished session."""

    start: datetime
    prediction_horizon: int
    slot_hours: list[float]
    load_power_forecast: list[float]  # without the car
    pv_power_forecast: list[float]
    load_cost_forecast: list[float]
    prod_price_forecast: list[float]
    ev: EvRequest


@dataclass(frozen=True)
class EvSchedule:
    ev_w: list[float]  # average power in each quarter-hour
    limit_w: list[float | None]  # the power to run at, None when WattPlan sets no limit
    shortfall_wh: float = 0  # missing at ready_by
    waiting_wh: float = 0  # waits for prices that are not published yet
    skipped_wh: float = 0  # extra energy that was too expensive or did not fit


@dataclass(frozen=True)
class _Level:
    """A step in the car's power in one quarter-hour, and what the energy in it costs."""

    slot: int
    up_to_w: float
    price: float  # per kWh, without the margin


def ev_schedule(request: HouseWithCar, settings: Settings) -> EvSchedule:
    """The car's power in each quarter-hour. `request.ev` must be set."""
    if request.ev.mode == "external":
        return _external(request, request.ev, settings)
    return _planned(request, request.ev, settings)


def add_car(request: PlanRequest, settings: Settings) -> tuple[PlanRequest, EvSchedule | None]:
    """The request with the car as part of the load, for a plan or a price. No car: unchanged."""
    if request.ev is None:
        return request, None
    car = ev_schedule(request, settings)
    load = [w + ev for w, ev in zip(request.load_power_forecast, car.ev_w, strict=True)]
    available = request.battery_discharge_availability
    if not request.ev.battery_may_supply:
        available = [0 if ev > 0 else a for a, ev in zip(available, car.ev_w, strict=True)]
    changes = {"load_power_forecast": load, "battery_discharge_availability": available, "ev": None}
    return request.model_copy(update=changes), car


def _room(request: HouseWithCar, settings: Settings, t: int) -> float:
    """What the import limit leaves for the car when the battery rests."""
    return settings.max_import_w - request.load_power_forecast[t] + request.pv_power_forecast[t]


def _external(request: HouseWithCar, ev: EvRequest, settings: Settings) -> EvSchedule:
    """The caller asks for a new plan when the car starts or stops, so there is no guessing."""
    ev_w = [0.0] * request.prediction_horizon
    if ev.charging_now:
        for t in range(EXTERNAL_SLOTS):
            ev_w[t] = max(min(ev.power_now_w, _room(request, settings, t)), 0.0)
    return EvSchedule(ev_w, limit_w=[None] * request.prediction_horizon)


def _whole_slots(start: datetime, end: datetime) -> int:
    """Quarter-hours that end at `end` or earlier. In UTC, to be right when the clocks change."""
    return (end.astimezone(UTC) - start.astimezone(UTC)) // timedelta(minutes=SLOT_MINUTES)


def _planned(request: HouseWithCar, ev: EvRequest, settings: Settings) -> EvSchedule:
    """First what is wanted at once, then the needed energy where it is cheapest, then the extra."""
    slots = request.prediction_horizon
    slots_to_deadline = _whole_slots(request.start, ev.ready_by)
    # The car may stay connected after ready_by. Only the extra energy may use that time.
    slots_to_extra = _whole_slots(request.start, ev.extra_ready_by or ev.ready_by)

    needed, extra, waiting = ev.energy_needed_wh, ev.energy_extra_wh, 0.0
    if slots_to_deadline > slots:  # past the last known price: only plan what cannot wait
        later = (slots_to_deadline - slots) * settings.ev_max_power_w * SLOT_HOURS
        needed = max(needed - later, ev.energy_now_wh)
        waiting = ev.energy_needed_wh - needed + extra
        extra = 0.0

    cap = [min(settings.ev_max_power_w, _room(request, settings, t)) for t in range(slots)]
    least = max(settings.ev_min_power_w, 1)
    possible = [t for t in range(min(slots, slots_to_extra)) if cap[t] >= least]

    levels = []
    for t in possible:
        surplus = request.pv_power_forecast[t] - request.load_power_forecast[t]
        sun = min(max(surplus, 0), cap[t])
        buy, sell = request.load_cost_forecast[t], request.prod_price_forecast[t]
        # Follow the sun, or go as low as the car can, before any more is bought.
        low = cap[t]
        if ev.power_adjustable and sun > 0 and sell < buy:
            low = max(sun, settings.ev_min_power_w)
        # Solar surplus would otherwise be sold, so it costs the sell price.
        share = sun / low
        levels.append(_Level(t, low, share * sell + (1 - share) * buy))
        if low < cap[t]:
            levels.append(_Level(t, cap[t], buy))

    def order(level: _Level) -> tuple[float, int, float]:
        """A car that already charges should not stop to save next to nothing."""
        keep_going = level.slot == 0 and ev.charging_now
        margin = settings.ev_keep_charging_margin if keep_going else 0
        return level.price - margin, level.slot, level.up_to_w

    ev_w = [0.0] * slots
    hours = request.slot_hours

    def fill(steps: Iterable[tuple[int, float]], energy: float) -> float:
        """Raise each quarter-hour to a power, in this order. Returns what did not fit."""
        for t, up_to_w in steps:
            if energy <= DONE_WH:
                break
            power = min(max(up_to_w - ev_w[t], 0), energy / hours[t])
            ev_w[t] += power
            energy -= power * hours[t]
        return energy if energy > DONE_WH else 0.0

    levels.sort(key=order)
    in_time = [(level.slot, level.up_to_w) for level in levels if level.slot < slots_to_deadline]
    # At once means at full power, whatever the levels say.
    shortfall = fill([(t, cap[t]) for t in possible if t < slots_to_deadline], ev.energy_now_wh)
    shortfall += fill(in_time, needed - ev.energy_now_wh)
    # The limit is for the real price: the margin only changes the order.
    skipped = 0.0
    if extra:
        cheap = [level for level in levels if level.price <= ev.extra_price_limit]
        skipped = fill([(level.slot, level.up_to_w) for level in cheap], extra)

    limit_w: list[float | None] = [None] * slots
    if ev.power_adjustable:
        limit_w = [max(power, settings.ev_min_power_w) if power > 0 else None for power in ev_w]
    return EvSchedule(ev_w, limit_w, shortfall_wh=shortfall, waiting_wh=waiting, skipped_wh=skipped)

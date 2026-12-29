"""Price a battery schedule and list the limits it breaks.

This is the only place that calculates costs. The solver uses it for its own plan too, so
every schedule is priced by the same code, whoever made it.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from math import isfinite
from zoneinfo import ZoneInfo

from .ev import EvSchedule, HouseWithCar, add_car, ev_schedule
from .models import (
    SLOT_HOURS,
    SLOT_MINUTES,
    Evaluation,
    EvComparison,
    EvSession,
    PlanRequest,
    Settings,
    Slot,
    Violation,
)

POWER_TOLERANCE_W = 1.0
SOC_TOLERANCE = 1e-4


def slot_starts(request: PlanRequest, settings: Settings) -> list[datetime]:
    """Local start times. Stepping in UTC keeps them right when the clocks change."""
    zone, first = ZoneInfo(settings.timezone), request.start.astimezone(UTC)
    step = timedelta(minutes=SLOT_MINUTES)
    return [(first + t * step).astimezone(zone) for t in range(request.prediction_horizon)]


def price_schedule(
    request: PlanRequest, battery_w: Sequence[float], settings: Settings
) -> list[Slot]:
    """Follow the battery level and the cost through a schedule, without checking limits."""
    slots = []
    soc = request.soc_init
    starts = slot_starts(request, settings)
    for t, (start, hours) in enumerate(zip(starts, request.slot_hours, strict=True)):
        power = battery_w[t]
        charge, discharge = max(-power, 0.0), max(power, 0.0)
        stored_w = charge * settings.charge_efficiency - discharge / settings.discharge_efficiency
        soc += stored_w * hours / settings.battery_capacity_wh
        grid = request.load_power_forecast[t] - request.pv_power_forecast[t] - power
        price = request.load_cost_forecast[t] if grid > 0 else request.prod_price_forecast[t]
        cost = (grid * price + discharge * settings.wear_cost_per_kwh) * hours / 1000
        slots.append(Slot(start=start, battery_w=power, grid_w=grid, soc=soc, cost=cost))
    return slots


def car_sun(house: HouseWithCar, ev_w: Sequence[float]) -> list[float]:
    """The part of the car's power that comes from solar surplus, in each quarter-hour."""
    forecast = zip(house.pv_power_forecast, house.load_power_forecast, ev_w, strict=True)
    return [min(max(pv - load, 0), power) for pv, load, power in forecast]


def _energy_wh(house: HouseWithCar, powers_w: Sequence[float]) -> float:
    return sum(w * hours for w, hours in zip(powers_w, house.slot_hours, strict=True))


def car_cost(house: HouseWithCar, ev_w: Sequence[float]) -> float:
    """What the car's energy costs. Solar surplus would otherwise be sold, so it costs that."""
    cost = 0.0
    powers = zip(ev_w, car_sun(house, ev_w), house.slot_hours, strict=True)
    for t, (power, sun, hours) in enumerate(powers):
        value = sun * house.prod_price_forecast[t] + (power - sun) * house.load_cost_forecast[t]
        cost += value * hours / 1000
    return cost


def compare_session(session: EvSession, settings: Settings) -> EvComparison:
    """A finished session against the same energy in planned mode."""
    energy = sum(session.ev_energy_wh)
    actual = car_cost(session, [wh / SLOT_HOURS for wh in session.ev_energy_wh])
    car = ev_schedule(session, settings)
    planned = car_cost(session, car.ev_w)
    if car.shortfall_wh:  # so that both costs cover the same energy
        planned += car.shortfall_wh * actual / energy
    return EvComparison(
        energy_wh=energy,
        actual_cost=actual,
        planned_cost=planned,
        difference=actual - planned,
        shortfall_wh=car.shortfall_wh,
    )


def ev_figures(house: PlanRequest, car: EvSchedule | None) -> dict:
    """What the result says about the car. `house` is the request without the car in the load."""
    if car is None:
        return {}
    return {
        "ev_mode": house.ev.mode,
        "ev_energy_wh": _energy_wh(house, car.ev_w),
        "ev_sun_wh": _energy_wh(house, car_sun(house, car.ev_w)),
        "ev_cost": car_cost(house, car.ev_w),
        "ev_shortfall_wh": car.shortfall_wh,
        "ev_waiting_wh": car.waiting_wh,
        "ev_skipped_wh": car.skipped_wh,
    }


def show_car(slots: list[Slot], car: EvSchedule | None) -> list[Slot]:
    if car is None:
        return slots
    return [
        slot.model_copy(update={"ev_w": power, "ev_limit_w": limit})
        for slot, power, limit in zip(slots, car.ev_w, car.limit_w, strict=True)
    ]


def baseline_cost(request: PlanRequest, settings: Settings) -> float:
    """Cost of the same house with an idle battery."""
    idle = [0.0] * request.prediction_horizon
    return sum(slot.cost for slot in price_schedule(request, idle, settings))


def savings(request: PlanRequest, slots: list[Slot], settings: Settings) -> float:
    """Saved against an idle battery. The idle battery ends at soc_init, so the difference in end
    level is valued at what it costs to refill at the lowest buy price."""
    saved = baseline_cost(request, settings) - sum(slot.cost for slot in slots)
    extra_kwh = (slots[-1].soc - request.soc_init) * settings.battery_capacity_wh / 1000
    return saved + extra_kwh * min(request.load_cost_forecast) / settings.charge_efficiency


def find_violations(request: PlanRequest, slots: list[Slot], settings: Settings) -> list[Violation]:
    found = []

    def at_most(limit: str, slot: Slot, value: float, bound: float, tolerance: float) -> None:
        if value > bound + tolerance:
            found.append(Violation(limit=limit, start=slot.start, value=value, bound=bound))

    watt = POWER_TOLERANCE_W
    charge_limits = request.charge_limits_w
    discharge_limits = settings.discharge_limits_house_w(request)
    for t, slot in enumerate(slots):
        power = slot.battery_w
        at_most("battery_charge_power_max", slot, -power, charge_limits[t], watt)
        if request.battery_discharge_availability[t]:
            at_most("max_discharge_w", slot, power, discharge_limits[t], watt)
        else:
            at_most("battery_discharge_availability", slot, power, 0, watt)
        at_most("max_import_w", slot, slot.grid_w, settings.max_import_w, watt)
        at_most("max_export_w", slot, -slot.grid_w, settings.max_export_w, watt)
        inverter = abs(request.pv_power_forecast[t] + power)
        at_most("inverter_max_w", slot, inverter, settings.inverter_max_w, watt)
        reserve = request.reserve[t]
        if slot.soc < reserve - SOC_TOLERANCE:
            found.append(
                Violation(limit="soc_min", start=slot.start, value=slot.soc, bound=reserve)
            )
        if power < -watt:  # a battery that started above soc_max may stay there, idle
            at_most("soc_max", slot, slot.soc, settings.soc_max, SOC_TOLERANCE)
    last = slots[-1]
    if last.soc < request.soc_final - SOC_TOLERANCE:  # it is a minimum
        found.append(
            Violation(limit="soc_final", start=last.start, value=last.soc, bound=request.soc_final)
        )
    return found


def evaluate(request: PlanRequest, battery_w: Sequence[float], settings: Settings) -> Evaluation:
    """Cost of any schedule, and the limits it breaks."""
    if len(battery_w) != request.prediction_horizon:
        raise ValueError(
            f"battery_w has {len(battery_w)} items, expected {request.prediction_horizon}"
        )
    if not all(isfinite(power) for power in battery_w):
        raise ValueError("battery_w must only contain finite numbers")
    house = request
    request, car = add_car(house, settings)
    slots = price_schedule(request, battery_w, settings)
    return Evaluation(
        total_cost=sum(slot.cost for slot in slots),
        baseline_cost=baseline_cost(request, settings),
        savings=savings(request, slots, settings),
        **ev_figures(house, car),
        schedule=show_car(slots, car),
        violations=find_violations(request, slots, settings),
    )

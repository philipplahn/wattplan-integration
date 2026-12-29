"""Find the cheapest battery schedule with HiGHS. No I/O: `plan(request, settings) -> result`.

Inside the model, power is in kW and energy in kWh, which keeps the numbers well scaled.
"""

import time
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import product

import highspy

from .ev import add_car
from .evaluate import baseline_cost, ev_figures, price_schedule, savings, show_car
from .models import PlanRequest, PlanResult, Settings

NOISE_KW = 1e-5  # powers below this are solver rounding
EXACT_MISS_KWH = 1e-6  # gap when looking for the closest possible final level
MISS_SLACK_KWH = 1e-5  # room left when the closest possible final level is locked in
REPORTED_SOC = 1e-5  # shortfalls below this are rounding
# In kW and kWh. Smaller numbers are rounding, and HiGHS refuses the smallest ones in a constraint.
SMALLEST = 1e-6


@dataclass(frozen=True)
class _Solution:
    battery_kw: list[float]
    final_miss_kwh: float
    optimal: bool


class _TimeoutError(Exception):
    """Time ran out before any valid plan was found."""


def _no_rounding(value: float) -> float:
    """The value, or 0 when it is only rounding."""
    return 0.0 if abs(value) < SMALLEST else value


def _room(value: float) -> float:
    """An upper limit that follows from other limits. Rounded up, so that it never adds one."""
    return max(value, SMALLEST) if value > 0 else 0.0


def _least_powers(
    need: float, least: float, charge_max: float, discharge_max: float
) -> tuple[float, float]:
    """The least charge and discharge power in one quarter-hour, for a battery that runs.

    `need` is load - pv. The battery is never forced to buy when the sun gives a little, nor to
    sell when the house needs a little.
    """
    charge = min(least, charge_max)
    if need < 0:
        charge = min(charge, -need)
    return charge, min(least, discharge_max, max(need, 0))


class _Model:
    """The house and the battery. `solve` returns None when no plan satisfies the limits."""

    def __init__(
        self, req: PlanRequest, cfg: Settings, *, soft_reserve: bool, min_power_w: float
    ) -> None:
        self.cfg = cfg
        self.h = h = highspy.Highs()
        h.setOptionValue("output_flag", False)
        slots = range(req.prediction_horizon)
        capacity = cfg.battery_capacity_wh / 1000
        least_power = _no_rounding(min_power_w / 1000)
        max_import, max_export = cfg.max_import_w / 1000, cfg.max_export_w / 1000
        inverter = cfg.inverter_max_w / 1000
        charge_limits, discharge_limits = req.charge_limits_w, cfg.discharge_limits_house_w(req)
        level_max = cfg.soc_max * capacity
        # A battery that starts above soc_max may stay there, but not charge.
        above_max = _no_rounding(max(req.soc_init * capacity - level_max, 0))
        level_top = level_max + above_max

        self.charge, self.discharge = [], []
        real_cost, penalty = [], []
        previous = min(req.soc_init * capacity, level_top)
        for t, hours in zip(slots, req.slot_hours, strict=True):
            pv = req.pv_power_forecast[t] / 1000
            # A car that follows the sun makes load and solar equal, except for rounding.
            need = _no_rounding(req.load_power_forecast[t] / 1000 - pv)
            reserve = _no_rounding(req.reserve[t] * capacity)
            available = req.battery_discharge_availability[t]
            charge_max = _no_rounding(charge_limits[t] / 1000)
            discharge_max = _no_rounding(discharge_limits[t] / 1000 * available)
            import_max = _room(min(max_import, need + charge_max))
            export_max = _room(min(max_export, discharge_max - need))

            charge = h.addVariable(0, charge_max)
            discharge = h.addVariable(0, discharge_max)
            imported = h.addVariable(0, import_max)
            exported = h.addVariable(0, export_max)
            level = h.addVariable(0, level_top)
            charging = h.addBinary()
            least_charge, least_discharge = _least_powers(
                need, least_power, charge_max, discharge_max
            )
            if least_charge or least_discharge:
                discharging = h.addBinary()  # so that resting is a choice of its own
                h.addConstr(charging + discharging <= 1)
                h.addConstr(charge >= least_charge * charging)
                h.addConstr(discharge >= least_discharge * discharging)
            else:
                discharging = 1 - charging

            h.addConstr(charge <= charge_max * charging)
            h.addConstr(discharge <= discharge_max * discharging)
            # Importing and exporting at once can only pay when selling beats buying. Otherwise
            # the yes/no choice changes nothing (the plan uses the net value) but costs time.
            if req.prod_price_forecast[t] > req.load_cost_forecast[t]:
                may_import = h.addBinary()
                h.addConstr(imported <= import_max * may_import)
                h.addConstr(exported <= export_max * (1 - may_import))
            h.addConstr(imported - exported - charge + discharge == need)
            h.addConstr(
                level
                == previous
                + hours * cfg.charge_efficiency * charge
                - hours / cfg.discharge_efficiency * discharge
            )
            h.addConstr(discharge - charge <= inverter - pv)
            h.addConstr(discharge - charge >= -inverter - pv)
            # Discharging must never end below the reserve, nor charging above soc_max.
            h.addConstr(level >= reserve * discharging)
            h.addConstr(level <= level_top - above_max * charging)
            if soft_reserve:
                missing = h.addVariable(0, reserve)
                h.addConstr(level + missing >= reserve)
                penalty.append(cfg.reserve_shortfall_cost * hours * missing)
            else:
                h.addConstr(level >= reserve)

            real_cost.append(hours * req.load_cost_forecast[t] * imported)
            real_cost.append(-hours * req.prod_price_forecast[t] * exported)
            real_cost.append(hours * cfg.wear_cost_per_kwh * discharge)
            self.charge.append(charge)
            self.discharge.append(discharge)
            previous = level

        # soc_final is a minimum, the plan may end above it.
        self.below = h.addVariable(0, 0)
        h.addConstr(previous + self.below >= req.soc_final * capacity)

        if cfg.power_change_cost > 0:
            penalty += self._power_changes(req.battery_power_now)
        self.has_penalty = bool(penalty)
        self.objective = h.qsum(real_cost + penalty)

    def _power_changes(self, power_now_w: float | None) -> list:
        """The cost of changing battery power. Without a power now, the first step is free."""
        terms = []
        before = None if power_now_w is None else power_now_w / 1000
        for charge, discharge in zip(self.charge, self.discharge, strict=True):
            power = discharge - charge
            if before is not None:
                change = self.h.addVariable(0, highspy.kHighsInf)
                self.h.addConstr(change >= power - before)
                self.h.addConstr(change >= before - power)
                terms.append(self.cfg.power_change_cost * change)
            before = power
        return terms

    def solve(self, deadline: float) -> _Solution | None:
        """Cheapest plan that ends at soc_final or above, or else as close to it as possible."""
        solution = self._cheapest(deadline)
        if solution is not None:
            return solution
        # Out of reach. Find the smallest miss, lock it in, then find the cheapest plan.
        self.h.changeColBounds(self.below.index, 0, highspy.kHighsInf)
        closest = self._minimise(self.below, deadline, 0, EXACT_MISS_KWH)
        if closest is None or not closest.optimal:
            return closest
        self.h.addConstr(self.below <= closest.final_miss_kwh + MISS_SLACK_KWH)
        try:
            return self._cheapest(deadline) or closest
        except _TimeoutError:
            return _Solution(closest.battery_kw, closest.final_miss_kwh, optimal=False)

    def _cheapest(self, deadline: float) -> _Solution | None:
        """Penalties inflate the total, so with them only the absolute gap is used."""
        relative_gap = 0 if self.has_penalty else self.cfg.mip_gap
        return self._minimise(self.objective, deadline, relative_gap, self.cfg.mip_gap_abs)

    def _minimise(
        self, objective, deadline: float, relative_gap: float, absolute_gap: float
    ) -> _Solution | None:
        h = self.h
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            raise _TimeoutError
        h.setOptionValue("time_limit", remaining)
        h.setOptionValue("mip_rel_gap", float(relative_gap))
        h.setOptionValue("mip_abs_gap", absolute_gap)
        h.minimize(objective)

        status, info = h.getModelStatus(), h.getInfo()
        done = status == highspy.HighsModelStatus.kOptimal
        if status in (
            highspy.HighsModelStatus.kInfeasible,
            highspy.HighsModelStatus.kUnboundedOrInfeasible,  # every variable is bounded
        ):
            return None
        feasible = info.primal_solution_status == highspy.SolutionStatus.kSolutionStatusFeasible
        if not feasible:
            if status == highspy.HighsModelStatus.kTimeLimit:
                raise _TimeoutError
            raise RuntimeError(f"HiGHS stopped with {h.modelStatusToString(status)}")
        values = h.getSolution().col_value
        battery = [
            values[d.index] - values[c.index]
            for c, d in zip(self.charge, self.discharge, strict=True)
        ]
        battery = [0.0 if abs(power) < NOISE_KW else power for power in battery]
        return _Solution(battery, values[self.below.index], done)


def _explain_infeasible(req: PlanRequest, cfg: Settings) -> str:
    """Name a limit that no battery schedule could respect, if a single one can be found."""
    if any(reserve > cfg.soc_max for reserve in req.reserve):
        return "The reserve is higher than soc_max"
    charge_limits, discharge_limits = req.charge_limits_w, cfg.discharge_limits_house_w(req)
    for t in range(req.prediction_horizon):
        load, pv = req.load_power_forecast[t], req.pv_power_forecast[t]
        discharge = discharge_limits[t] * req.battery_discharge_availability[t]
        charge = charge_limits[t]
        where = f"in quarter-hour {t + 1} of {req.prediction_horizon}"
        if load - pv - discharge > cfg.max_import_w:
            return f"The load needs more than max_import_w {where}"
        if pv - load - charge > cfg.max_export_w:
            return f"The solar surplus is more than max_export_w {where}"
        if pv - charge > cfg.inverter_max_w:
            return f"The solar production is more than inverter_max_w {where}"
    return "The battery cannot keep the house within the import, export and inverter limits"


def _find(
    request: PlanRequest, settings: Settings, deadline: float
) -> tuple[_Solution | None, float]:
    """The cheapest solution, and the least power that it was made with. None if there is none."""
    # The reserve is a hard limit unless the plan starts below it, or cannot meet a rising one.
    reserve_modes = (True,) if request.soc_init < request.reserve[0] else (False, True)
    # Without any plan, for example because a full battery only has room for a little of the sun
    # that cannot be exported, a plan below the least power is better than none.
    least_powers = (settings.min_battery_power_w, 0) if settings.min_battery_power_w else (0,)
    for min_power_w, soft_reserve in product(least_powers, reserve_modes):
        model = _Model(request, settings, soft_reserve=soft_reserve, min_power_w=min_power_w)
        solution = model.solve(deadline)
        if solution is not None:
            return solution, min_power_w
    return None, 0


def plan(
    request: PlanRequest, settings: Settings, readings: Mapping[str, str] | None = None
) -> PlanResult:
    """The cheapest schedule for the battery. Never raises for a problem without a solution.

    `readings` is the lists of limits in the request that come from entities, and which. When no
    plan is possible with them, it is made without.
    """
    began = time.perf_counter()
    deadline = began + settings.solver_timeout_s

    def failed(message: str) -> PlanResult:
        solve_ms = (time.perf_counter() - began) * 1000
        return PlanResult(status="error", message=message, solve_ms=solve_ms)

    # From here on the car is part of the load.
    house = request
    request, car = add_car(house, settings)
    messages = []
    try:
        solution, min_power_w = _find(request, settings, deadline)
        if solution is None and readings:
            messages.append(
                f"The power now from {' and '.join(readings.values())} was not used, because no "
                f"plan is possible with it ({_explain_infeasible(request, settings)})"
            )
            request = request.model_copy(update=dict.fromkeys(readings))
            solution, min_power_w = _find(request, settings, deadline)
    except _TimeoutError:
        return failed(f"No plan found within {settings.solver_timeout_s:g} s")
    except RuntimeError as err:
        return failed(str(err))
    if solution is None:
        return failed(_explain_infeasible(request, settings))

    slots = price_schedule(request, [kw * 1000 for kw in solution.battery_kw], settings)
    reserve_shortfall = max(r - s.soc for r, s in zip(request.reserve, slots, strict=True))
    final_shortfall = request.soc_final - slots[-1].soc
    if not solution.optimal:
        messages.append("Stopped at the time limit, the plan may not be the cheapest")
    if min_power_w < settings.min_battery_power_w:
        messages.append("No plan is possible with min_battery_power_w, so it was not used")
    if reserve_shortfall > REPORTED_SOC:
        messages.append(f"Up to {reserve_shortfall:.1%} below the reserve")
    if final_shortfall > REPORTED_SOC:
        messages.append(f"Ends {final_shortfall:.1%} below soc_final")
    if car is not None and car.shortfall_wh:
        messages.append(f"The car is {car.shortfall_wh / 1000:.1f} kWh short at ready_by")
    if car is not None and car.waiting_wh:
        waiting = car.waiting_wh / 1000
        messages.append(f"{waiting:.1f} kWh for the car waits for prices not published yet")
    return PlanResult(
        status="optimal" if solution.optimal else "feasible",
        message=". ".join(messages),
        total_cost=sum(slot.cost for slot in slots),
        baseline_cost=baseline_cost(request, settings),
        savings=savings(request, slots, settings),
        solve_ms=(time.perf_counter() - began) * 1000,
        reserve_shortfall=reserve_shortfall if reserve_shortfall > REPORTED_SOC else 0,
        soc_final_shortfall=final_shortfall if final_shortfall > REPORTED_SOC else 0,
        **ev_figures(house, car),
        schedule=show_car(slots, car),
    )

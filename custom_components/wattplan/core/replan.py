"""When a new plan is needed, and when it may be started. Only the integration uses this.

Pure logic: no clock and no Home Assistant.
"""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, NamedTuple

from .models import MAX_HORIZON, SLOT_MINUTES, PlanRequest, PlanResult, quarter_hour
from .sources import READING_COUNTS, Built, Problems

type Reason = Literal[
    "start",
    "quarter_hour",
    "prices",
    "forecast",
    "reserve",
    "battery_level",
    "entity_back",
    "action",
]

SLOT = timedelta(minutes=SLOT_MINUTES)

# Smaller changes than these do not give a new plan.
PRICE_CHANGE = 0.001  # per kWh
ENERGY_CHANGE = 0.05  # of the battery's capacity, during the next 24 hours
LEVEL_CHANGE = 0.05  # 0-1
ROUNDING = 1e-9
FORECAST_SLOTS = timedelta(hours=24) // SLOT

CHECK_AFTER = timedelta(seconds=10)  # so that everything that changes together is one check
QUARTER_AFTER = timedelta(seconds=10)  # so that entities that change then have had time to
QUARTER_AFTER_WITH_CAR = timedelta(seconds=40)  # so that the next call with the car can come first
BETWEEN_PLANS = timedelta(seconds=60)
QUIET_BEFORE_QUARTER = timedelta(seconds=60)

KEEP_CAR = timedelta(minutes=20)


class GoodPlan(NamedTuple):
    request: PlanRequest
    result: PlanResult


def reason_to_plan(
    good: GoodPlan | None,
    latest: Built | None,
    failed: bool,
    new: Built,
    now: datetime,
    capacity_wh: float,
) -> Reason | None:
    """Why the request as it would be now needs a plan, or None.

    `good` is the last plan that could be made. `latest` is what the latest one was made from, and
    `failed` if there was no plan from it. It is None if no plan has ever been finished, as when the
    first one was cancelled.
    """
    if new.body is None:
        return None
    if latest is None:
        return "start"
    put_right = bool(_entities(latest.problems) - _entities(new.problems))
    if failed:
        # The same request would only fail again.
        return "entity_back" if latest.body is None or put_right else None
    if good is not None:
        # What cannot be read has not changed, as far as anyone knows.
        unread = {key.rsplit("_", 1)[0] if key[-1].isdigit() else key for key in new.problems}
        shared = _Shared(good.request, new.body)
        if not unread & {"buy_price", "sell_price"} and shared.prices_changed():
            return "prices"
        if shared.changed_wh(unread) > ENERGY_CHANGE * capacity_wh + ROUNDING:
            return "forecast"
        if "reserve" not in unread and shared.reserve_changed():
            return "reserve"
        expected = expected_level(good, now)
        if (
            "battery_level" not in unread
            and expected is not None
            and abs(new.body.soc_init - expected) > LEVEL_CHANGE + ROUNDING
        ):
            return "battery_level"
    return "entity_back" if put_right else None


def _entities(problems: Problems) -> set[str]:
    """Those that give a new plan when they are back. What the battery can do right now does not."""
    return {
        problem["entity_id"]
        for source, problem in problems.items()
        if problem["entity_id"] and source not in READING_COUNTS
    }


class _Shared:
    """Two requests, compared at the times that they have in common."""

    def __init__(self, old: PlanRequest, new: PlanRequest) -> None:
        self._old, self._new = old, new
        later = (new.start.astimezone(UTC) - old.start.astimezone(UTC)) // SLOT
        self._ends_later = later + new.prediction_horizon - old.prediction_horizon
        first, end = max(0, -later), min(new.prediction_horizon, old.prediction_horizon - later)
        self._slots = [(i + later, i) for i in range(first, end)]

    def _changes(self, name: str) -> list[float]:
        old, new = getattr(self._old, name), getattr(self._new, name)
        return [abs(new[j] - old[i]) for i, j in self._slots]

    def prices_changed(self) -> bool:
        # Two plans of the highest length end at different times, whatever the prices do.
        longest = self._old.prediction_horizon == self._new.prediction_horizon == MAX_HORIZON
        if self._ends_later and not longest:
            return True
        changes = self._changes("load_cost_forecast") + self._changes("prod_price_forecast")
        return any(change > PRICE_CHANGE + ROUNDING for change in changes)

    def changed_wh(self, unread: set[str]) -> float:
        """During the next 24 hours, without signs."""
        energy = 0.0
        hours = [self._new.slot_hours[j] for _, j in self._slots]
        for source, name in (("load", "load_power_forecast"), ("solar", "pv_power_forecast")):
            if source not in unread:
                changes = zip(self._changes(name), hours, strict=True)
                energy += sum(w * h for w, h in list(changes)[:FORECAST_SLOTS])
        return energy

    def reserve_changed(self) -> bool:
        changes = [*self._changes("reserve"), abs(self._new.soc_final - self._old.soc_final)]
        return any(change > ROUNDING for change in changes)


def expected_level(good: GoodPlan, now: datetime) -> float | None:
    """The battery level that the plan has for this moment, 0-1. None outside the plan."""
    request, slots = good.request, good.result.schedule
    now = now.astimezone(UTC)
    index = (now - slots[0].start.astimezone(UTC)) // SLOT
    if not 0 <= index < len(slots):
        return None
    end = slots[index].start.astimezone(UTC) + SLOT
    if index == 0:
        begin, level = (request.planned_at or request.start).astimezone(UTC), request.soc_init
    else:
        begin, level = end - SLOT, slots[index - 1].soc
    passed = min(max((now - begin) / (end - begin), 0), 1)
    return level + (slots[index].soc - level) * passed


def earliest_start(wanted: datetime, last_start: datetime | None) -> datetime:
    """When a plan may be started. In the last minute of a quarter-hour, that is the next one."""
    if last_start is not None:
        wanted = max(wanted, last_start + BETWEEN_PLANS)
    next_quarter = quarter_hour(wanted) + SLOT
    return next_quarter if next_quarter - wanted <= QUIET_BEFORE_QUARTER else wanted


class KeptCar:
    """The last `ev` from a call, for the plans that WattPlan makes by itself."""

    def __init__(self) -> None:
        self._ev: Mapping[str, Any] | None = None
        self._at: datetime | None = None
        self._ready_by: datetime | None = None
        self._problem: str | None = None  # why it was left out, until the next call with `ev`

    @property
    def is_kept(self) -> bool:
        """Also when it can no longer be used, until a plan has been made without it."""
        return self._ev is not None

    def call(self, ev: Mapping[str, Any] | None, ready_by: datetime | None, now: datetime) -> None:
        """A new one, or None to remove it. `ready_by` is only for a car that WattPlan plans."""
        self._ev, self._at, self._ready_by, self._problem = ev, now, ready_by, None

    def current(self, now: datetime) -> tuple[Mapping[str, Any] | None, str | None]:
        """What a plan would use now, or why it has to do without. Changes nothing."""
        problem = self._problem_at(now)
        return (self._ev if problem is None else None), problem

    def leave_out(self, now: datetime) -> str | None:
        """A plan is made from what was known then. Returns the problem if this is the first plan
        that is made without the car."""
        problem = self._problem_at(now)
        if self._ev is None or problem is None:
            return None
        self._ev, self._problem = None, problem
        return problem

    def _problem_at(self, now: datetime) -> str | None:
        if self._ev is None:
            return self._problem
        if now - self._at > KEEP_CAR:
            return f"no call with ev for {KEEP_CAR // timedelta(minutes=1)} minutes"
        if self._ready_by is not None and self._ready_by <= now:
            return "ready_by has passed, and there is no newer call with ev"
        return None

"""What the sensors say at a given time. Pure logic: no clock and no MQTT in here."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta, timezone
from typing import NamedTuple

from .models import SLOT_MINUTES, PlanResult, SensorMemory

STALE_AFTER = timedelta(minutes=40)
SLOT = timedelta(minutes=SLOT_MINUTES)
HOUR = timedelta(hours=1)
STATUSES = ["waiting", "optimal", "feasible", "error", "stale"]


class SensorView(NamedTuple):
    """What one sensor says. Without a state it is unavailable: WattPlan does not know."""

    key: str
    state: int | float | str | None = None
    attributes: dict | None = None


def hourly_view(
    key: str, values: Sequence[float], start: datetime, until: datetime, now: datetime, more: dict
) -> SensorView:
    """One value for each hour from `start`. The times are in the time zone of `now`.

    Unavailable after `until`, when the values are too old to use, and when they do not reach.
    """
    # In UTC, because between two local times the clocks can change.
    index = (now.astimezone(UTC) - start.astimezone(UTC)) // HOUR
    if now.astimezone(UTC) > until or not 0 <= index < len(values):
        return SensorView(key)
    times = (start.astimezone(UTC) + i * HOUR for i in range(len(values)))
    rows = [
        {"start": time.astimezone(now.tzinfo).isoformat(), "value": round(value)}
        for time, value in zip(times, values, strict=True)
    ]
    return SensorView(key, rows[index]["value"], more | {"plan": rows})


def next_hour_or(until: datetime | None, now: datetime) -> datetime:
    """When `hourly_view` may next give something else, in UTC."""
    now = now.astimezone(UTC)
    change = now.replace(minute=0, second=0, microsecond=0) + HOUR
    if until is not None and now <= until:
        change = min(change, until.astimezone(UTC) + timedelta(seconds=1))
    return change


class SensorBoard:
    """Remembers the last good plan and the last failure, and turns them into sensors."""

    def __init__(self) -> None:
        self._plan: PlanResult | None = None
        self._calculated_at: datetime | None = None
        self._failure: str | None = None
        self._sources: dict[str, dict[str, str | None]] = {}
        self._reason: str | None = None
        self._waiting_for = ""

    def plan_finished(
        self,
        result: PlanResult,
        now: datetime,
        sources: Mapping[str, dict] | None = None,
        reason: str | None = None,
    ) -> bool:
        """False if the plan was left out, because its schedule does not cover the time now.

        `sources`: problems with the entities that the request was built from. `reason`: why the
        plan was made, if WattPlan plans by itself.
        """
        if result.status == "error":
            self._failure = result.message
        elif self._slot_index(result, now) is None:
            return False
        else:
            # Shown in the plan's time zone. With a fixed offset, it is the same after `restore`,
            # and 40 minutes later is right when the clocks change too.
            local = now.astimezone(result.schedule[0].start.tzinfo)
            local = local.replace(tzinfo=timezone(local.utcoffset()))
            self._plan, self._calculated_at, self._failure = result, local, None
            self._reason = reason
        self._sources = dict(sources or {})
        return True

    def wait_for(self, what: str) -> None:
        """What to say until there is a plan or a failure."""
        self._waiting_for = what

    @property
    def memory(self) -> SensorMemory:
        """Everything that `restore` needs."""
        return SensorMemory(
            plan=self._plan,
            calculated_at=self._calculated_at,
            failure=self._failure,
            sources=self._sources,
            reason=self._reason,
        )

    def restore(self, memory: SensorMemory) -> None:
        """Go on from what another board remembered. Raises ValueError if it cannot be shown."""
        plan, calculated_at = memory.plan, memory.calculated_at
        if plan is not None:
            trial = SensorBoard()
            trial._plan, trial._calculated_at = plan, calculated_at
            try:
                status = trial.view(calculated_at)[-1].state
            except (AttributeError, IndexError, TypeError) as err:  # something is missing
                raise ValueError("the plan is incomplete") from err
            if status == "error" or status != plan.status:
                raise ValueError("the plan does not cover the time it was made")
        self._plan, self._calculated_at, self._failure = plan, calculated_at, memory.failure
        self._sources, self._reason = memory.sources, memory.reason

    def next_change(self, now: datetime) -> datetime:
        """When `view` may next give something else, if no plan arrives before that."""
        change = now - (now - datetime.min.replace(tzinfo=now.tzinfo)) % SLOT + SLOT
        if self._calculated_at is not None and now < self._calculated_at + STALE_AFTER:
            change = min(change, self._calculated_at + STALE_AFTER)
        return change

    @staticmethod
    def _slot_index(plan: PlanResult | None, now: datetime) -> int | None:
        if plan is None:
            return None
        index = (now - plan.schedule[0].start) // SLOT
        return index if 0 <= index < len(plan.schedule) else None

    def _status(self, now: datetime) -> tuple[str, str]:
        if self._plan is None:
            if self._failure is not None:
                return "error", self._failure
            return "waiting", self._waiting_for or "No plan since WattPlan started"
        reason = ""
        if now - self._calculated_at >= STALE_AFTER:
            reason = f"No new plan for {STALE_AFTER.seconds // 60} minutes"
        elif self._slot_index(self._plan, now) is None:
            reason = "The plan does not cover the current time"
        if reason:
            return "stale", f"{reason}. {self._failure}" if self._failure else reason
        if self._failure is not None:
            return "error", self._failure
        return self._plan.status, self._plan.message

    def view(self, now: datetime) -> list[SensorView]:
        """All sensors, in the order they must be published: `status` last."""
        plan, index = self._plan, self._slot_index(self._plan, now)
        status, message = self._status(now)
        visible = index is not None and status != "stale"
        found: list[SensorView] = []

        columns = {
            "battery_power": lambda slot: round(slot.battery_w),
            "grid_power": lambda slot: round(slot.grid_w),
            "soc": lambda slot: round(slot.soc * 100, 1),
        }
        for key, value in columns.items():
            if not visible:
                found.append(SensorView(key))
            else:
                rows = [{"start": s.start.isoformat(), "value": value(s)} for s in plan.schedule]
                found.append(SensorView(key, rows[index]["value"], {"plan": rows}))
        if not visible:
            found.append(SensorView("cost"))
        else:
            costs = {
                "baseline_cost": round(plan.baseline_cost, 2),
                "savings": round(plan.savings, 2),
            }
            found.append(SensorView("cost", round(plan.total_cost, 2), costs))

        # Unavailable means that WattPlan does not know, and must never look like 0: do not charge.
        if not visible or plan.ev_mode is None:
            found.append(SensorView("ev_power"))
        else:
            rows = [{"start": s.start.isoformat(), "value": round(s.ev_w)} for s in plan.schedule]
            limit = plan.schedule[index].ev_limit_w
            car = {
                "mode": plan.ev_mode,
                "limit_w": None if limit is None else round(limit),  # never 0, which means wait
                "energy_wh": round(plan.ev_energy_wh),
                "sun_wh": round(plan.ev_sun_wh),
                "shortfall_wh": round(plan.ev_shortfall_wh),
                "waiting_wh": round(plan.ev_waiting_wh),
                "skipped_wh": round(plan.ev_skipped_wh),
                "cost": round(plan.ev_cost, 2),
            }
            found.append(SensorView("ev_power", rows[index]["value"], car | {"plan": rows}))

        details = {
            "calculated_at": plan and self._calculated_at.isoformat(timespec="seconds"),
            "solve_ms": plan and round(plan.solve_ms),
            "message": message,
        }
        if self._reason:
            details["reason"] = self._reason
        if self._sources:
            details["sources"] = self._sources
        found.append(SensorView("status", status, details))
        return found

"""Decides when WattPlan makes a plan by itself. The rules are in core/replan.py.

There is no polling: one timer is set for the next time that something can be needed. A plan is
only started when none is being made.
"""

import logging
from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .const import INTERNAL_ERROR
from .core.models import EvRequest, PlanBody, PlanResult, quarter_hour
from .core.replan import (
    CHECK_AFTER,
    QUARTER_AFTER,
    QUARTER_AFTER_WITH_CAR,
    SLOT,
    GoodPlan,
    KeptCar,
    Reason,
    earliest_start,
    reason_to_plan,
)
from .core.sources import Built, EntityState, RequestError

if TYPE_CHECKING:
    from .coordinator import Coordinator

_LOGGER = logging.getLogger(__name__)


class Planner:
    def __init__(self, hass: HomeAssistant, coordinator: Coordinator) -> None:
        self._hass = hass
        self._coordinator = coordinator
        self._car = KeptCar()
        self._cancel_timer: CALLBACK_TYPE | None = None
        self._started = False
        self._stopped = False
        self._reading = False  # the solar curves, for a check
        # When to do what comes next. None: nothing to do.
        self._start_at: datetime | None = None
        self._check_at: datetime | None = None
        # What has been done.
        self._quarter: datetime | None = None  # the last one that a plan was started in
        self._last_start: datetime | None = None
        self._good: GoodPlan | None = None
        self._latest: Built | None = None
        self._failed = False

    @callback
    def async_start(self, now: datetime) -> None:
        """When Home Assistant has started."""
        self._started = True
        self._start_at = now
        self._quarter = quarter_hour(now)
        self.async_schedule()

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        self._stop_timer()

    @callback
    def async_changed(self) -> None:
        """An entity or the learned load has changed."""
        if self._check_at is None and self._started:
            self._check_at = dt_util.utcnow() + CHECK_AFTER
            self.async_schedule()

    def build(
        self, request: Mapping[str, Any], curves: Mapping[str, EntityState]
    ) -> Built[PlanBody]:
        """The request for a plan now. `request` is empty or has `ev`, which is then kept.

        Raises RequestError.
        """
        now = dt_util.utcnow()
        ev, problem = (request["ev"], None) if "ev" in request else self._car.current(now)
        data = {} if ev is None else {"ev": ev}
        if (power := self._coordinator.battery_power(now)) is not None:
            data["battery_power_now"] = power
        built = self._coordinator.build_request(PlanBody, data, curves)
        built = built._replace(built_at=now)
        if "ev" in request:
            planned = ev is not None and ev["mode"] == "planned"
            self._car.call(ev, EvRequest.model_validate(ev).ready_by if planned else None, now)
        if problem is None:
            return built
        car = {"entity_id": None, "problem": problem, "using_data_from": None}
        return built._replace(problems=built.problems | {"car": car})

    @callback
    def async_put_off(self, built: Built[PlanBody]) -> bool:
        """True if entities may still get ready after the start, so that this is not an error."""
        now = dt_util.utcnow()
        if built.body is not None or not built.not_ready:
            return False
        if (until := self._coordinator.patient_until) is not None:
            if now >= until:
                return False
            self._start_at = until  # or earlier, when something changes
        self._coordinator.async_wait_for(built.message)
        return True

    @callback
    def async_plan_started(self, built: Built[PlanBody]) -> None:
        """Also for the plans of the action."""
        self._last_start = dt_util.utcnow()
        if (problem := self._car.leave_out(built.built_at)) is not None:
            _LOGGER.warning("The plans are made without the car: %s", problem)
        if self._started:
            # A call that was built just before a new quarter-hour is not the plan for that one.
            self._quarter = max(self._quarter, quarter_hour(built.built_at))
            self._start_at = None

    @callback
    def async_plan_made(self, built: Built[PlanBody], result: PlanResult) -> None:
        self._latest, self._failed = built, result.status == "error"
        if not self._failed:
            self._good = GoodPlan(built.body, result)

    @callback
    def async_schedule(self) -> None:
        """Sets the timer. While a plan is being made, this is done when it is finished."""
        self._stop_timer()
        if self._stopped or self._hass.is_stopping or not self._started or self._is_busy:
            return
        now = dt_util.utcnow()
        quarter = quarter_hour(now)
        if quarter > self._quarter:  # what else there is to do becomes a part of its plan
            at = self._quarter_due(quarter)
        else:
            at = self._quarter_due(quarter + SLOT)
            wanted = [time for time in (self._start_at, self._check_at) if time is not None]
            if wanted:
                at = min(at, earliest_start(max(now, min(wanted)), self._last_start))
        if at <= now:
            self._wake(now)
        else:
            self._cancel_timer = async_track_point_in_utc_time(self._hass, self._wake, at)

    @property
    def _is_busy(self) -> bool:
        return self._reading or self._coordinator.is_planning

    def _quarter_due(self, quarter: datetime) -> datetime:
        # Also when the car can no longer be used then: the next call has the new `ready_by`.
        due = quarter + (QUARTER_AFTER_WITH_CAR if self._car.is_kept else QUARTER_AFTER)
        return due if self._last_start is None else earliest_start(due, self._last_start)

    @callback
    def _stop_timer(self) -> None:
        if self._cancel_timer is not None:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _wake(self, _: datetime) -> None:
        self._cancel_timer = None
        if not self._is_busy and self._is_due():
            self._reading = True  # first: the task may be done at once
            self._coordinator.async_start_check(self._async_check())
        else:
            self.async_schedule()

    def _is_due(self) -> bool:
        now = dt_util.utcnow()
        if (quarter := quarter_hour(now)) > self._quarter:
            return now >= self._quarter_due(quarter)
        wanted = [time for time in (self._start_at, self._check_at) if time is not None]
        return bool(wanted) and min(wanted) <= now >= earliest_start(now, self._last_start)

    async def _async_check(self) -> None:
        try:
            curves: Mapping[str, EntityState] = {}
            try:
                curves = await self._coordinator.async_solar_curves({})
            except Exception:
                _LOGGER.exception("Could not read the solar forecasts")
            finally:
                self._reading = False
            # A call can have made a plan in the meantime.
            if not self._stopped and not self._is_busy and self._is_due():
                quarter = quarter_hour(dt_util.utcnow())
                is_new = quarter > self._quarter
                self._quarter = quarter
                self._check("quarter_hour" if is_new else None, curves)
        finally:  # also when it is cancelled, or there would never be another one
            self.async_schedule()

    def _check(self, reason: Reason | None, curves: Mapping[str, EntityState]) -> None:
        """Makes a plan if there is a reason for it."""
        if self._start_at is not None:
            reason = "start"
        self._check_at = None
        try:
            built = self.build({}, curves)
        except RequestError as err:  # what the entities say, or the kept car, cannot be used
            built = Built(None, str(err), {}, built_at=dt_util.utcnow())
        except Exception:  # it must not stop the plans for good
            _LOGGER.exception("Could not build the request")
            built = Built(None, INTERNAL_ERROR, {}, built_at=dt_util.utcnow())
        if reason is None:
            capacity = self._coordinator.settings.battery_capacity_wh
            reason = reason_to_plan(
                self._good, self._latest, self._failed, built, dt_util.utcnow(), capacity
            )
        if reason is not None and not self.async_put_off(built):
            self._coordinator.async_start_plan(built, reason)

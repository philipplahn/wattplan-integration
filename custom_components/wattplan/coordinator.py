"""Runs the solver in a thread, one plan at a time, and keeps the sensors up to date."""

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, HOUSE, SOURCES, STORAGE_VERSION
from .core.evaluate import evaluate
from .core.models import (
    EvaluateBody,
    Evaluation,
    HouseSensors,
    PlanBody,
    PlanResult,
    SensorMemory,
    Settings,
    Sources,
)
from .core.sensors import SensorBoard, SensorView
from .core.solver import plan
from .core.sources import Built, EntityState, Learned, Problems, SourceReader
from .load_forecast import LoadForecaster

_LOGGER = logging.getLogger(__name__)

# Not the app's text: here the traceback is in Home Assistant's own log.
INTERNAL_ERROR = "Internal error, see the Home Assistant log"

type WattPlanConfigEntry = ConfigEntry[Coordinator]
type Show = Callable[[SensorView, bool], None]


def build_settings(hass: HomeAssistant, options: Mapping[str, Any]) -> Settings:
    """Raises ValidationError if an option is wrong. The time zone is always Home Assistant's."""
    values = {name: value for name, value in options.items() if name not in (SOURCES, HOUSE)}
    return Settings.model_validate({**values, "timezone": hass.config.time_zone})


def build_sources(options: Mapping[str, Any]) -> Sources:
    """Raises ValidationError if a source is wrong."""
    return Sources.model_validate(options.get(SOURCES, {}))


def build_house(options: Mapping[str, Any]) -> HouseSensors:
    """Raises ValidationError if a sensor is wrong."""
    return HouseSensors.model_validate(options.get(HOUSE, {}))


def _entity_state(state: State | None) -> EntityState | None:
    return state and EntityState(state.state, state.attributes)


def plan_store(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")


class Coordinator:
    def __init__(self, hass: HomeAssistant, entry: WattPlanConfigEntry) -> None:
        self._hass = hass
        self._entry = entry
        self._store = plan_store(hass, entry)
        self._board = SensorBoard()
        self._shows: dict[str, Show] = {}  # by sensor
        self._cancel_timer: CALLBACK_TYPE | None = None
        self._solving = asyncio.Lock()  # first come, first served
        self._stopped = False
        # For the diagnostics.
        self.last_request: PlanBody | None = None
        self.last_answer: PlanResult | None = None
        self.last_error: str | None = None
        self.last_problems: Problems = {}
        self.settings  # noqa: B018  so that wrong options stop the setup
        self._reader = SourceReader(build_sources(entry.options), hass.config.currency)
        house = build_house(entry.options)
        self.forecaster = LoadForecaster(hass, entry, house) if house.learns else None
        self._told: set[tuple[str, ...]] = set()  # unknown fields that are in the log

    @property
    def settings(self) -> Settings:
        return build_settings(self._hass, self._entry.options)

    @property
    def _made_with(self) -> str:
        """The same as long as nothing that a plan can depend on is changed."""
        config = self._hass.config
        everything = [dict(self._entry.options), config.currency, config.time_zone]
        return hashlib.sha256(json.dumps(everything, sort_keys=True).encode()).hexdigest()

    async def async_start(self) -> None:
        """Go on from the saved plan, if there is one, and follow the quarter-hours."""
        try:
            saved = await self._store.async_load()
            # A plan made with other options is not a plan for this home any more. Nor is one that
            # does not say, from before 0.8.0.
            if saved is not None and saved.get("made_with") == self._made_with:
                memory = SensorMemory.model_validate(saved)
                self._board.restore(memory)
                self.last_error = memory.failure
        except Exception as err:  # whatever is wrong with the file, it must not stop the setup
            _LOGGER.warning("The saved plan is not used, so WattPlan waits for a new one: %s", err)
        if self.forecaster is not None:
            await self.forecaster.async_start()
        self._set_timer()
        self._entry.async_on_unload(self._stop_timer)
        if entity_ids := self._reader.entity_ids:
            self._entry.async_on_unload(
                async_track_state_change_event(self._hass, entity_ids, self._source_changed)
            )

    async def async_stop(self) -> None:
        """Waits for the plan that is being made. Calls that wait in line get None at once."""
        self._stopped = True
        async with self._solving:
            pass

    @callback
    def build_request[Body: PlanBody](
        self, model: type[Body], request: Mapping[str, Any]
    ) -> Built[Body]:
        """What is not in the request comes from the entities, as they are now."""
        built = self._reader.build(
            model,
            request,
            lambda id_: _entity_state(self._hass.states.get(id_)),
            dt_util.now(),
            self.forecaster and Learned(self.forecaster.memory, self.forecaster.entity_id),
        )
        if built.unknown and built.unknown not in self._told:
            self._told.add(built.unknown)  # an automation can send the same every minute
            _LOGGER.warning(
                "The request has fields that WattPlan does not know and did not use: %s",
                ", ".join(built.unknown),
            )
        return built

    @callback
    def _source_changed(self, event: Event[EventStateChangedData]) -> None:
        data = event.data
        old, new = _entity_state(data["old_state"]), _entity_state(data["new_state"])
        self._reader.state_changed(data["entity_id"], old, new, event.time_fired)

    async def async_plan(self, built: Built[PlanBody]) -> PlanResult | None:
        """None if WattPlan was unloaded before it was this call's turn."""
        # In a task of its own: a thread cannot be stopped. If the call is cancelled, the next one
        # must still wait for the solver, and the finished plan still counts.
        task = self._hass.async_create_task(self._async_solve(built), "WattPlan plan")
        return await asyncio.shield(task)

    async def _async_solve(self, built: Built[PlanBody]) -> PlanResult | None:
        async with self._solving:
            if self._stopped:
                return None
            made_with = self._made_with  # now: new options do not wait for the solver
            if built.body is None:
                result = PlanResult(status="error", message=built.message)
            else:
                try:
                    result = await self._hass.async_add_executor_job(
                        plan, built.body, self.settings
                    )
                except Exception:
                    _LOGGER.exception("The solver crashed")
                    result = PlanResult(status="error", message=INTERNAL_ERROR)
            self.last_request, self.last_answer = built.body, result
            self.last_problems = built.problems
            if result.status == "error":
                self.last_error = result.message
            # A problem with the sensors or the file must not cost the caller the plan.
            try:
                self._plan_finished(result, built.problems)
            except Exception:
                _LOGGER.exception("Could not update the sensors")
            try:
                memory = self._board.memory.model_dump(mode="json")
                await self._store.async_save(memory | {"made_with": made_with})
            except Exception:
                _LOGGER.exception("Could not save the plan")
            return result

    async def async_evaluate(self, body: EvaluateBody) -> Evaluation:
        """Quick, so it does not wait for the solver."""
        return await self._hass.async_add_executor_job(
            evaluate, body, body.battery_w, self.settings
        )

    @callback
    def async_add_sensor(self, key: str, show: Show) -> CALLBACK_TYPE:
        """Calls `show` now, and then every time the sensors are updated."""
        self._shows[key] = show
        show(next(view for view in self._board.view(dt_util.utcnow()) if view.key == key), False)
        return lambda: self._shows.pop(key)

    def _plan_finished(self, result: PlanResult, problems: Problems) -> None:
        now = dt_util.utcnow()
        shown = self._board.plan_finished(result, now, problems)
        if not shown:
            _LOGGER.warning(
                "The sensors keep the previous plan: this one starts %s and has %d quarter-hours, "
                "so it does not cover the current time",
                result.schedule[0].start.isoformat(),
                len(result.schedule),
            )
        self._update_sensors(now, finished=shown)
        self._set_timer()

    def _update_sensors(self, now: datetime, *, finished: bool) -> None:
        """In the order of the board: `status` last, when the others belong to the same plan."""
        for view in self._board.view(now):
            if show := self._shows.get(view.key):
                # An automation that starts with `status` must start after every call that is shown.
                show(view, finished and view.key == "status")

    @callback
    def _set_timer(self) -> None:
        """For when time alone changes what the sensors should say."""
        self._stop_timer()
        self._cancel_timer = async_track_point_in_utc_time(
            self._hass, self._time_passed, self._board.next_change(dt_util.utcnow())
        )

    @callback
    def _stop_timer(self) -> None:
        if self._cancel_timer is not None:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _time_passed(self, _: datetime) -> None:
        self._cancel_timer = None
        self._set_timer()  # first, so that nothing below can stop the sensors for good
        self._update_sensors(dt_util.utcnow(), finished=False)

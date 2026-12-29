"""Reads the house's statistics and the weather every hour, and learns a load forecast from them.

All of it runs in the background, apart from the plans. A plan uses the last finished forecast.
The only action it calls is `weather.get_forecasts`, which only reads.
"""

import asyncio
import logging
import math
from collections.abc import Callable
from datetime import date, datetime
from typing import Any, NamedTuple

import numpy as np
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfPower, UnitOfTemperature
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_point_in_utc_time, async_track_utc_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import DOMAIN, STORAGE_VERSION
from .core.learning import NO_STATISTICS, LoadMemory, Place, Readings, Weather, learn
from .core.load import DAY, HISTORY_DAYS, HOUR
from .core.models import HouseSensors
from .core.sensors import SensorView, hourly_view, next_hour_or
from .core.sources import LONGEST_USE

_LOGGER = logging.getLogger(__name__)

# When the recorder has had time to calculate the last hour.
MINUTE, SECOND = 2, 30
# Everything is read once a day, and only this much in between.
REREAD_HOURS = 4 * DAY
WEATHER_TIMEOUT_S = 60

LOAD_FORECAST = "load_forecast"  # the key of the sensor
type Show = Callable[[SensorView, bool], None]

PROBLEMS = {
    "no_statistics": NO_STATISTICS,
    "energy": "it measures energy, and a power sensor in W or kW is needed",
    "not_power": "its unit is {unit}, not W or kW",
    "not_temperature": "its unit is {unit}, not a temperature",
}


class Fault(NamedTuple):
    """Why a sensor's statistics cannot be used."""

    kind: str  # a key in PROBLEMS, and in the errors of the form
    unit: str = ""


def load_store(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.load")


async def async_find_faults(hass: HomeAssistant, sensors: HouseSensors) -> dict[str, Fault]:
    """By entity ID, for the form. Nothing is known when the recorder is off."""
    if "recorder" not in hass.config.components:
        return {}
    from homeassistant.components.recorder import get_instance

    def find() -> dict[str, Fault]:
        from homeassistant.components.recorder.statistics import get_metadata

        kinds = _kinds(sensors)
        return _faults(get_metadata(hass, statistic_ids=set(kinds)), kinds)

    return await get_instance(hass).async_add_executor_job(find)


class LoadForecaster:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, sensors: HouseSensors) -> None:
        self._hass = hass
        self._entry = entry
        self._store = load_store(hass, entry)
        self._readings: Readings | None = None
        self._read_on: date | None = None  # the day when everything was read
        self._task: asyncio.Task[None] | None = None
        self._show: Show | None = None  # the sensor, once it is there
        self._cancel_timer: CALLBACK_TYPE | None = None
        self._unloaded = False  # no more timers
        self.memory = LoadMemory(sensors=sensors)
        self.on_change: Callable[[], None] | None = None  # called after every attempt to learn

    @property
    def entity_id(self) -> str:
        """The sensor with the forecast, whatever the user calls it."""
        unique_id = f"{self._entry.entry_id}_{LOAD_FORECAST}"
        found = er.async_get(self._hass).async_get_entity_id("sensor", DOMAIN, unique_id)
        return found or "the learned load forecast"

    async def async_start(self) -> None:
        """Go on from the last forecast, and make new ones when Home Assistant has started."""
        try:
            if (saved := await self._store.async_load()) is not None:
                memory = LoadMemory.model_validate(saved)
                if memory.sensors == self.memory.sensors:
                    self.memory = memory
        except Exception as err:  # whatever is wrong with the file, it must not stop the setup
            _LOGGER.warning("The saved load forecast is not used, so a new one is made: %s", err)
        self._entry.async_on_unload(self._async_unloaded)
        self._entry.async_on_unload(async_at_started(self._hass, self._started))

    @callback
    def _async_unloaded(self) -> None:
        """Also when the setup fails, and then the sensor may still be there."""
        self._unloaded = True
        self._stop_timer()

    @callback
    def _started(self, _: HomeAssistant) -> None:
        self._entry.async_on_unload(
            async_track_utc_time_change(self._hass, self._refresh, minute=MINUTE, second=SECOND)
        )
        self._refresh()

    @callback
    def _refresh(self, _: datetime | None = None) -> None:
        """In the background. Home Assistant cancels it when WattPlan is unloaded."""
        if self._task is None or self._task.done():
            self._task = self._entry.async_create_background_task(
                self._hass, self._async_refresh(), "WattPlan load forecast"
            )

    async def _async_refresh(self) -> None:
        try:
            now = dt_util.now()
            readings = await self._async_read(now)
            weather = await self._async_weather()
            config = self._hass.config
            place = Place(config.latitude, config.longitude, dt_util.get_default_time_zone())
            self.memory = await self._hass.async_add_executor_job(
                learn, self.memory, readings, weather, now, place
            )
            await self._store.async_save(self.memory.model_dump(mode="json"))
        except Exception as err:
            # The last forecast is used until it is too old. The next hour is a new chance.
            if isinstance(err, HomeAssistantError):
                message = f"The house could not be learned: {err}"
                _LOGGER.warning(message)
            else:
                message = "The house could not be learned, see the Home Assistant log"
                _LOGGER.exception("Could not make a load forecast")
            self.memory = self.memory.model_copy(update={"message": message})
        self._update_sensor()
        if self.on_change is not None:
            self.on_change()

    @callback
    def async_add_sensor(self, show: Show) -> CALLBACK_TYPE:
        """Calls `show` now, and then every time the sensor may say something else."""
        self._show = show
        self._update_sensor()
        return self._remove_sensor

    @callback
    def _remove_sensor(self) -> None:
        self._show = None
        self._stop_timer()

    @callback
    def _stop_timer(self) -> None:
        if self._cancel_timer is not None:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _update_sensor(self, _: datetime | None = None) -> None:
        self._stop_timer()
        if self._show is None:
            return
        now = dt_util.now()
        if not self._unloaded:
            self._cancel_timer = async_track_point_in_utc_time(
                self._hass, self._update_sensor, next_hour_or(self._used_until, now)
            )
        self._show(self._view(now), False)

    @property
    def _used_until(self) -> datetime | None:
        forecast = self.memory.forecast
        return forecast and forecast.made_at + LONGEST_USE["load"]

    def _view(self, now: datetime) -> SensorView:
        forecast, errors = self.memory.forecast, self.memory.errors_percent
        if forecast is None:
            return SensorView(LOAD_FORECAST)
        details = {
            "method": forecast.method,
            "days_used": forecast.days_used,
            "made_at": dt_util.as_local(forecast.made_at).isoformat(timespec="seconds"),
            "error_percent": errors.get("learned"),
            "average_error_percent": errors.get("average"),
        }
        return hourly_view(
            LOAD_FORECAST, forecast.watts, forecast.start, self._used_until, now, details
        )

    async def _async_read(self, now: datetime) -> Readings:
        if "recorder" not in self._hass.config.components:
            raise HomeAssistantError("Home Assistant's recorder is not running")
        from homeassistant.components.recorder import get_instance  # it may be off

        end = int(now.timestamp()) // HOUR
        old = self._readings if self._read_on == now.date() else None
        start = end - (HISTORY_DAYS * DAY if old is None else REREAD_HOURS)
        if old is not None:
            start = max(start, old.first)
        new = await get_instance(self._hass).async_add_executor_job(
            _read_statistics, self._hass, _kinds(self.memory.sensors), start, end
        )
        if old is not None:
            kept = {id_: old.values[id_][: start - old.first] for id_ in new.values}
            new = Readings(
                old.first,
                {id_: np.concatenate([kept[id_], values]) for id_, values in new.values.items()},
                new.first_values,
                new.last_values,
                new.problems,
            )
        self._readings, self._read_on = new, now.date()
        return new

    async def _async_weather(self) -> Weather | None:
        entity_id = self.memory.sensors.weather
        if entity_id is None:
            return None
        try:
            async with asyncio.timeout(WEATHER_TIMEOUT_S):
                answer = await self._hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"entity_id": entity_id, "type": "hourly"},
                    blocking=True,
                    return_response=True,
                )
            return self._temperatures(entity_id, answer)
        except TimeoutError:
            return Weather({}, "it did not answer")
        except HomeAssistantError as err:
            return Weather({}, str(err))
        except Exception as err:  # from the weather integration, which can be any
            _LOGGER.debug("No weather forecast from %s", entity_id, exc_info=True)
            return Weather({}, f"its forecast cannot be read ({type(err).__name__})")

    def _temperatures(self, entity_id: str, answer: Any) -> Weather:
        state = self._hass.states.get(entity_id)
        if state is None:
            return Weather({}, "missing")
        unit = state.attributes.get("temperature_unit", UnitOfTemperature.CELSIUS)
        found = {}
        for row in answer.get(entity_id, {}).get("forecast") or []:
            time, value = dt_util.parse_datetime(str(row.get("datetime"))), row.get("temperature")
            if time is not None and time.tzinfo is not None and value is not None:
                celsius = TemperatureConverter.convert(
                    float(value), unit, UnitOfTemperature.CELSIUS
                )
                if math.isfinite(celsius):
                    found.setdefault(int(time.timestamp()) // HOUR, celsius)
        return Weather(found, None if found else "it has no hourly forecast")


def _kinds(sensors: HouseSensors) -> dict[str, str]:
    """What each sensor must measure: `power` or `temperature`, by entity ID."""
    return {
        entity_id: "temperature" if field == "outdoor_temperature" else "power"
        for field, entity_id in sensors.with_statistics
    }


def _faults(metadata: dict[str, tuple[int, Any]], kinds: dict[str, str]) -> dict[str, Fault]:
    """By entity ID: why its statistics cannot be used."""
    found = {}
    for entity_id, kind in kinds.items():
        about = metadata[entity_id][1] if entity_id in metadata else None
        if about is None:
            found[entity_id] = Fault("no_statistics")
        elif kind == "power" and about["unit_class"] == "energy":  # most of them have no mean
            found[entity_id] = Fault("energy")
        elif not about["mean_type"]:
            found[entity_id] = Fault("no_statistics")
        elif about["unit_class"] != kind:
            found[entity_id] = Fault(f"not_{kind}", about["unit_of_measurement"] or "missing")
    return found


def _read_statistics(hass: HomeAssistant, kinds: dict[str, str], start: int, end: int) -> Readings:
    """In the recorder's own thread. `kinds` is `power` or `temperature` by entity ID."""
    from homeassistant.components.recorder.db_schema import Statistics
    from homeassistant.components.recorder.statistics import (
        get_metadata,
        statistics_during_period,
    )
    from homeassistant.components.recorder.util import session_scope
    from sqlalchemy import select

    metadata = get_metadata(hass, statistic_ids=set(kinds))
    problems = {
        entity_id: PROBLEMS[fault.kind].format(unit=fault.unit)
        for entity_id, fault in _faults(metadata, kinds).items()
    }
    first_values, last_values = {}, {}
    with session_scope(hass=hass, read_only=True) as session:
        for entity_id in kinds.keys() - problems.keys():
            for found, order in (
                (first_values, Statistics.start_ts),
                (last_values, Statistics.start_ts.desc()),
            ):
                start_ts = session.execute(
                    select(Statistics.start_ts)
                    .where(Statistics.metadata_id == metadata[entity_id][0])
                    .where(Statistics.mean.is_not(None))
                    .order_by(order)
                    .limit(1)
                ).scalar()
                if start_ts is not None:
                    found[entity_id] = int(start_ts) // HOUR
    values = {entity_id: np.full(end - start, np.nan) for entity_id in kinds}
    if usable := kinds.keys() - problems.keys():
        rows = statistics_during_period(
            hass,
            dt_util.utc_from_timestamp(start * HOUR),
            dt_util.utc_from_timestamp(end * HOUR),
            usable,
            "hour",
            {"power": UnitOfPower.WATT, "temperature": UnitOfTemperature.CELSIUS},
            {"mean"},
        )
        for entity_id, several in rows.items():
            for row in several:
                hour = int(row["start"]) // HOUR - start
                if 0 <= hour < end - start and row.get("mean") is not None:
                    values[entity_id][hour] = row["mean"]
    return Readings(start, values, first_values, last_values, problems)

"""Builds a request from the user's entities, and remembers what they last said.

No clock and no Home Assistant: the integration passes on states and the time. Only the
integration uses this.
"""

import math
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

from pydantic import TypeAdapter, ValidationError

from .learning import LoadMemory
from .models import (
    MAX_HORIZON,
    MIN_HORIZON,
    SLOT_MINUTES,
    EvRequest,
    Percent,
    PlanBody,
    Price,
    Sources,
    Watts,
    explain_errors,
    quarter_hour,
)
from .series import (
    NO_FORMAT,
    Quarters,
    SeriesError,
    Step,
    add_up,
    has_known_format,
    plan_length,
    quarter_hours,
    read_series,
)

# How long to go on with the last value, from the last time that the entity could be read. How long
# it has said the same does not matter. A price has no limit: its own times say how far it reaches.
LONGEST_USE = {
    "load": timedelta(hours=6),
    "solar": timedelta(hours=6),
    "battery_level": timedelta(minutes=10),
    "reserve": timedelta(minutes=10),
    "charge_power": timedelta(minutes=10),
    "discharge_power": timedelta(minutes=10),
}
# What the battery can do right now says little about later. The reading is for quarter-hours that
# begin less than this after the plan is made, and then the fixed number applies.
READING_COUNTS = {
    "charge_power": timedelta(minutes=30),
    "discharge_power": timedelta(hours=2),
}
# As a share of the fixed number. Inverters say 0 when the battery is full, empty or resting, and
# using that could keep it from ever starting.
SMALLEST_READING = 0.05
POWER_UNITS = {"W": 1, "kW": 1000}
# The learned forecast is made every hour. When it is older than this, say so.
LEARNED_FRESH = timedelta(hours=2)
# The highest correction only catches nonsense, such as a value in per cent.
LARGEST_CORRECTION = 10

FROM_SOURCE = {
    "load_cost_forecast": "buy_price",
    "prod_price_forecast": "sell_price",
    "load_power_forecast": "load",
    "pv_power_forecast": "solar",
    "soc_init": "battery_level",
    "soc_final": "reserve",
    "battery_minimum_state_of_charge": "reserve",
    "battery_charge_power_max": "max_charge_w",
}
SETS_THE_LENGTH = ("load_cost_forecast", "prod_price_forecast", "load_power_forecast")
LISTS = (
    *("load_cost_forecast", "prod_price_forecast", "load_power_forecast", "pv_power_forecast"),
    *("battery_discharge_availability", "soc_min_forecast"),
    *("charge_power_max_forecast", "discharge_power_max_forecast"),
)

# Why a sensor whose curve comes from its integration has none.
NO_CURVE = "its integration gives no solar forecast that can be used right now"

type Problems = dict[str, dict[str, str | None]]


class RequestError(ValueError):
    """Something is wrong with the request itself, not with an entity."""


class EntityState(NamedTuple):
    state: str
    attributes: Mapping[str, Any]


# For a solar entity whose curve is already counted with another entity.
COUNTED = EntityState("", {})


class Built[Body: PlanBody](NamedTuple):
    """The request, or why there is none. `problems` is what to say in `sources`.

    `not_ready` if it is only because entities, or the learned load, have no values yet, as after a
    start. `unknown` is the fields that WattPlan does not know, and so did not use. One of them can
    be a misspelled field that was read from an entity instead. Empty for a full request. `built_at`
    is when, because a request can wait for the one before it. `readings` is the lists of limits
    that come from entities, and which: the solver may go without them.
    """

    body: Body | None
    message: str
    problems: Problems
    unknown: tuple[str, ...] = ()
    not_ready: bool = False
    built_at: datetime | None = None
    readings: Mapping[str, str] = {}


class Learned(NamedTuple):
    """The learned load, and what to call it: the user can have renamed its sensor."""

    memory: LoadMemory
    entity_id: str


class _Seen(NamedTuple):
    value: Any
    at: datetime  # the last time that the entity is known to have said this


class _Reading(NamedTuple):
    entity_id: str
    value: Any  # None: nothing to use
    problem: str | None = None
    used_from: datetime | None = None  # when an old value is used
    expired: datetime | None = None  # when the old value was too old

    @property
    def not_ready(self) -> bool:
        return self.problem in ("missing", "unavailable", "unknown", NO_CURVE)

    @property
    def label(self) -> str:
        return f"{self.entity_id} ({self.problem})" if self.problem else self.entity_id

    @property
    def explanation(self) -> str:
        if self.problem == "missing":
            text = f"{self.entity_id} does not exist"
        elif self.not_ready and self.problem != NO_CURVE:
            text = f"{self.entity_id} is {self.problem}"
        else:
            text = f"{self.entity_id} cannot be used: {self.problem}"
        if self.expired:
            text += f", and its last value from {self.expired:%Y-%m-%d %H:%M} is too old"
        return text


def validate[Body: PlanBody](
    model: type[Body], data: Mapping[str, Any], may_miss: frozenset[str] = frozenset()
) -> Body | None:
    """Raises RequestError. None if only fields in `may_miss` are missing."""
    try:
        return model.model_validate(data)
    except ValidationError as err:
        found = [
            (item["loc"], item["msg"])
            for item in err.errors()
            if not (item["type"] == "missing" and item["loc"][0] in may_miss)
        ]
    if found:
        raise RequestError(explain_errors(found)[0])
    return None


def power_limits(
    reading_w: float,
    fixed_w: float,
    counts: timedelta,
    start: datetime,
    planned_at: datetime | None,
    length: int,
) -> list[float] | None:
    """The highest power in each quarter-hour, from what the inverter reports when the plan is made.

    None if the reading is too low to mean anything, and then the fixed number applies all the time.
    """
    if reading_w < SMALLEST_READING * fixed_w:
        return None
    first = start.astimezone(UTC)
    until = (planned_at or start).astimezone(UTC) + counts
    slot = timedelta(minutes=SLOT_MINUTES)
    return [reading_w if first + t * slot < until else fixed_w for t in range(length)]


class SourceReader:
    """Reads the entities in `sources`. Prices must be in `currency`.

    `max_discharge_w` is the fixed number that goes with the entity for the discharge power.
    """

    def __init__(self, sources: Sources, currency: str, max_discharge_w: float) -> None:
        self._sources = sources
        self._max_discharge_w = max_discharge_w
        self._seen: dict[tuple[str, str], _Seen] = {}  # by source and entity ID
        self._parsers: dict[str, Callable[[EntityState], Any]] = {
            "buy_price": lambda entity: _price(entity, currency),
            "sell_price": lambda entity: _price(entity, currency),
            "load": read_power,
            "solar": _solar,
            "solar_correction": _correction,
            "battery_level": _level,
            "reserve": _level,
            "charge_power": _power_now,
            "discharge_power": _power_now,
        }
        self._entities: dict[str, list[str]] = {
            "buy_price": [sources.buy_price] if sources.buy_price else [],
            "sell_price": [sources.sell_price] if sources.sell_price else [],
            "load": [sources.load] if sources.load else [],
            "solar": sources.solar,
            "solar_correction": [sources.solar_correction] if sources.solar_correction else [],
            "battery_level": [sources.battery_level] if sources.battery_level else [],
            "reserve": [sources.reserve] if sources.reserve else [],
            "charge_power": [sources.charge_power] if sources.charge_power else [],
            "discharge_power": [sources.discharge_power] if sources.discharge_power else [],
        }

    @property
    def entity_ids(self) -> set[str]:
        return {entity_id for several in self._entities.values() for entity_id in several}

    def can_start_a_plan(self, entity_id: str) -> bool:
        """Not if it only says what the battery can do right now: the next plan uses that."""
        return any(
            entity_id in ids for name, ids in self._entities.items() if name not in READING_COUNTS
        )

    def state_changed(
        self, entity_id: str, old: EntityState | None, new: EntityState | None, now: datetime
    ) -> None:
        """Remembers the last good value when an entity stops being readable.

        It was still true until now, however long the entity had said the same.
        """
        for source, entity_ids in self._entities.items():
            if entity_id not in entity_ids or self._parse(source, new)[1] is None:
                continue
            value, problem = self._parse(source, old)
            if problem is None:
                self._seen[source, entity_id] = _Seen(value, now)

    def forget_solar(self, entity_ids: Iterable[str]) -> None:
        """When the curve that they were read from is no longer to be used."""
        for entity_id in entity_ids:
            self._seen.pop(("solar", entity_id), None)

    def build[Body: PlanBody](
        self,
        model: type[Body],
        request: Mapping[str, Any],
        get_state: Callable[[str], EntityState | None],
        now: datetime,
        learned: Learned | None = None,
        curves: Mapping[str, EntityState] = {},
        *,
        wait_for_sun: bool = True,
    ) -> Built[Body]:
        """What is in `request` always wins, and then the entity for the load over `learned`.

        `curves` is used instead of the states of those entities, only for the solar forecast. With
        `wait_for_sun`, there is no plan as long as one of the solar forecasts is not ready and
        never was. Without, it counts as 0.

        Raises RequestError if it is wrong or not enough.
        """
        required = {name for name, info in model.model_fields.items() if info.is_required()}
        if required <= request.keys():
            return Built(validate(model, request), "", {})

        data, exact = self._checked(model, request, now, learned is not None)
        unknown = _unknown_fields(model, request)
        start = data["start"]
        limit = data.get("prediction_horizon", MAX_HORIZON)
        problems: Problems = {}
        errors: list[str] = []
        wrong = False  # with something else than that it is not ready

        def read(source: str) -> list[_Reading]:
            states = curves if source == "solar" else {}
            found = [
                self._read(source, id_, states.get(id_) or get_state(id_), now)
                for id_ in self._entities[source]
            ]
            for reading in found:
                _add_problem(problems, source, reading)
            return found

        def read_needed(source: str) -> _Reading:
            nonlocal wrong
            (reading,) = read(source)
            if reading.value is None:
                wrong |= not reading.not_ready
                errors.append(reading.explanation)
            return reading

        needed: dict[str, Quarters] = {}  # by what to call the entity in the message
        for name in SETS_THE_LENGTH:
            if name not in data:
                if name == "load_power_forecast" and not self._entities["load"]:
                    reading = _read_learned(learned, now, problems, errors)
                else:
                    reading = read_needed(FROM_SOURCE[name])
                if reading.value is not None:
                    data[name] = needed[reading.label] = quarter_hours(reading.value, start, limit)
        if "soc_init" not in data:
            data["soc_init"] = read_needed("battery_level").value
        if not {"soc_final", "battery_minimum_state_of_charge"} <= data.keys():
            level = self._sources.reserve_percent
            level = read_needed("reserve").value if level is None else _share(level)
            if "battery_minimum_state_of_charge" not in data:
                data["battery_minimum_state_of_charge"] = level
                # Not with a lowest level from the request: the list goes before it.
                data.setdefault("soc_min_forecast", [level] * limit)
            data.setdefault("soc_final", level)
        # Never needed: a problem with these is only told, and the plan is made without them.
        power_now: dict[str, float] = {}
        for source in READING_COUNTS:
            sent = f"{source}_max_forecast" in data
            if source == "charge_power":
                sent |= "battery_charge_power_max" in data
            if sent or not self._entities[source]:
                continue
            (reading,) = read(source)
            if reading.value is not None:
                power_now[source] = reading.value
        data.setdefault("battery_charge_power_max", self._sources.max_charge_w)

        length = limit
        if needed and not errors:
            try:
                length = plan_length(start, needed, limit if exact else MIN_HORIZON)
            except SeriesError as err:
                errors.append(str(err))
                wrong = True
        if "pv_power_forecast" not in data:
            readings = read("solar")
            # An entity that was never read may just not be ready yet. If its last value is too
            # old, the plan goes on without it, and says so.
            never_read = [r for r in readings if r.value is None and r.expired is None]
            wrong |= not all(r.not_ready for r in never_read)
            if not wait_for_sun:  # one that does not exist is for the user to put right
                never_read = [r for r in never_read if not r.not_ready or r.problem == "missing"]
            errors += [r.explanation for r in never_read]
            # Minutes without a value count as 0, also in a quarter-hour that has one.
            roofs = [
                quarter_hours(r.value, start, length, whole=True)
                for r in readings
                if r.value is not None
            ]
            total = add_up([[None] * length, *roofs])
            if roofs and "solar" not in problems and all(value is None for value in total):
                empty = _Reading(readings[0].entity_id, None, "no values for the time of the plan")
                _add_problem(problems, "solar", empty)
            correction = read("solar_correction") if readings else []  # nothing to correct
            factor = next((r.value for r in correction if r.value is not None), 1)
            data["pv_power_forecast"] = [(value or 0) * factor for value in total]
        if errors:
            return Built(None, ". ".join(errors), problems, unknown, not_ready=not wrong)

        data.setdefault("battery_discharge_availability", [1] * length)
        data["prediction_horizon"] = length
        fixed = {
            "charge_power": self._sources.max_charge_w,
            "discharge_power": self._max_discharge_w,
        }
        readings: dict[str, str] = {}
        for source, watts in power_now.items():
            limits = power_limits(
                watts,
                fixed[source],
                READING_COUNTS[source],
                start,
                data.get("planned_at"),
                length,
            )
            data[f"{source}_max_forecast"] = limits
            if limits is not None:
                (readings[f"{source}_max_forecast"],) = self._entities[source]
            elif source in problems:  # there is an old value, but it is not used
                problems[source]["using_data_from"] = None
        for name in LISTS:
            if data.get(name) is not None:
                data[name] = data[name][:length]
        return Built(validate(model, data), "", problems, unknown, readings=readings)

    def _checked(
        self, model: type[PlanBody], request: Mapping[str, Any], now: datetime, learns: bool
    ) -> tuple[dict[str, Any], bool]:
        """The request with its start, and with its length if that is known.

        Raises RequestError for all that is wrong with it, whatever the entities say. True if the
        plan must have exactly that length.
        """
        data = dict(request)
        if not {"start", "planned_at"} & data.keys():
            data["planned_at"] = now  # the battery level is from now too
        data.setdefault("start", quarter_hour(now))
        powers = data.get("battery_w")  # a schedule to price cannot be made shorter
        exact = "prediction_horizon" in data or isinstance(powers, list)
        lists = [powers, *(data.get(name) for name in LISTS)]
        lengths = [len(values) for values in lists if isinstance(values, list)]
        if lengths:
            data.setdefault("prediction_horizon", lengths[0])

        may_miss = {name for name, source in FROM_SOURCE.items() if self._has(source)}
        if learns:
            may_miss.add("load_power_forecast")
        if may_miss.intersection(SETS_THE_LENGTH):
            may_miss.add("prediction_horizon")
        # Without solar panels, no entity is chosen for them, and the forecast is 0.
        may_miss |= {"battery_discharge_availability", "pv_power_forecast"}
        validate(model, data, frozenset(may_miss))
        # Now they are known to be fine. They may be text from a template.
        for name in ("start", "planned_at"):
            if data.get(name) is not None:
                data[name] = TypeAdapter(datetime).validate_python(data[name])
        if "prediction_horizon" in data:
            data["prediction_horizon"] = int(data["prediction_horizon"])
        return data, exact

    def _has(self, source: str) -> bool:
        if source == "max_charge_w":
            return self._sources.max_charge_w is not None
        if source == "reserve" and self._sources.reserve_percent is not None:
            return True
        return bool(self._entities[source])

    def _parse(self, source: str, entity: EntityState | None) -> tuple[Any, str | None]:
        """The value, or the problem."""
        if entity is None:
            return None, "missing"
        if entity.state in ("unavailable", "unknown"):
            return None, entity.state
        try:
            return self._parsers[source](entity), None
        except SeriesError as err:
            return None, str(err)

    def _read(
        self, source: str, entity_id: str, entity: EntityState | None, now: datetime
    ) -> _Reading:
        value, problem = self._parse(source, entity)
        if problem is None:
            self._seen[source, entity_id] = _Seen(value, now)
            return _Reading(entity_id, value)
        seen = self._seen.get((source, entity_id))
        if seen is None:
            return _Reading(entity_id, None, problem)
        at = seen.at.astimezone(now.tzinfo)
        # In UTC: between two local times, the hour that the clocks are set back is not counted.
        age = now.astimezone(UTC) - seen.at.astimezone(UTC)
        if source in LONGEST_USE and age > LONGEST_USE[source]:
            return _Reading(entity_id, None, problem, expired=at)
        return _Reading(entity_id, seen.value, problem, used_from=at)


def _unknown_fields(model: type[PlanBody], request: Mapping[str, Any]) -> tuple[str, ...]:
    found = [str(name) for name in request if name not in model.model_fields]
    if isinstance(car := request.get("ev"), Mapping):
        found += [f"ev.{name}" for name in car if name not in EvRequest.model_fields]
    return tuple(found)


def _read_learned(
    learned: Learned, now: datetime, problems: Problems, errors: list[str]
) -> _Reading:
    """The value is None if there is no forecast, and then `errors` says why."""
    memory, name = learned
    forecast = memory.forecast
    for found in memory.problems:
        used_from = found.using_data_from and found.using_data_from.astimezone(now.tzinfo)
        reading = _Reading(found.entity_id, None, found.problem, used_from=used_from)
        _add_problem(problems, found.source, reading)
    if forecast is None:
        errors.append(memory.message)
        return _Reading(name, None)
    made_at = forecast.made_at.astimezone(now.tzinfo)
    age = now.astimezone(UTC) - forecast.made_at.astimezone(UTC)
    if age > LONGEST_USE["load"]:
        errors.append(f"The learned load forecast from {made_at:%Y-%m-%d %H:%M} is too old")
        return _Reading(name, None)
    hour = timedelta(hours=1)
    steps = [
        Step(forecast.start + i * hour, forecast.start + (i + 1) * hour, value)
        for i, value in enumerate(forecast.watts)
    ]
    if age <= LEARNED_FRESH:
        return _Reading(name, steps)
    reading = _Reading(name, steps, "it could not be updated", used_from=made_at)
    _add_problem(problems, "load", reading)
    return reading


def _add_problem(problems: Problems, source: str, reading: _Reading) -> None:
    """If there is one. The second one of the same source gets the key `solar_2`, and so on."""
    if reading.problem is None:
        return
    key, number = source, 1
    while key in problems:
        number += 1
        key = f"{source}_{number}"
    used_from = reading.used_from
    problems[key] = {
        "entity_id": reading.entity_id,
        "problem": reading.problem,
        "using_data_from": used_from and used_from.isoformat(timespec="seconds"),
    }


def _unit(entity: EntityState) -> str | None:
    return entity.attributes.get("unit_of_measurement")


def _series(entity: EntityState, factors: Mapping[str, float], allowed: Any) -> list[Step]:
    """In the unit that has the factor 1."""
    steps, unit = read_series(entity.attributes)
    unit = unit or _unit(entity)
    if unit not in factors:
        raise SeriesError(f"its unit is {unit}, not {' or '.join(factors)}")
    steps = [step._replace(value=step.value * factors[unit]) for step in steps]
    _check([step.value for step in steps], allowed)
    return steps


def read_power(entity: EntityState) -> list[Step]:
    """In W. Raises SeriesError."""
    return _series(entity, POWER_UNITS, Watts)


def _solar(entity: EntityState) -> list[Step]:
    if entity is COUNTED:
        return []
    if "wh_hours" in entity.attributes:
        try:
            return read_power(entity)
        except SeriesError:
            raise SeriesError(NO_CURVE) from None
    if not has_known_format(entity.attributes):
        raise SeriesError(
            f"{NO_FORMAT}. Choose a sensor from Solcast, Open-Meteo Solar Forecast or "
            "Forecast.Solar, or make one with the attribute plan"
        )
    return read_power(entity)


def _price(entity: EntityState, currency: str) -> list[Step]:
    return _series(entity, {f"{currency}/kWh": 1, f"{currency}/MWh": 0.001}, Price)


def _number(entity: EntityState) -> float:
    try:
        number = float(entity.state)
    except ValueError:
        number = math.nan
    if not math.isfinite(number):
        raise SeriesError(f"its state is {entity.state!r}, which is not a number")
    return number


def _share(percent: float) -> float:
    """10.1 becomes 0.101 and not 0.10099999999999999."""
    return round(percent / 100, 12)


def _level(entity: EntityState) -> float:
    """From per cent to 0-1."""
    if (unit := _unit(entity)) != "%":
        raise SeriesError(f"its unit is {unit}, not %")
    number = _number(entity)
    _check([number], Percent)
    return _share(number)


def _power_now(entity: EntityState) -> float:
    """In W, from the state."""
    if (unit := _unit(entity)) not in POWER_UNITS:
        raise SeriesError(f"its unit is {unit}, not {' or '.join(POWER_UNITS)}")
    watts = _number(entity) * POWER_UNITS[unit]
    _check([watts], Watts)
    return watts


def _correction(entity: EntityState) -> float:
    if (number := _number(entity)) < 0 or number > LARGEST_CORRECTION:
        raise SeriesError(f"its state is {number:g}, not a factor from 0 to {LARGEST_CORRECTION}")
    return number


def _check(values: list[float], allowed: Any) -> None:
    try:
        TypeAdapter(list[allowed]).validate_python(values)
    except ValidationError as err:
        first = err.errors()[0]
        raise SeriesError(f"it has the value {first['input']:g}: {first['msg']}") from None

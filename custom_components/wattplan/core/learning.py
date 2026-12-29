"""From the house's statistics and the weather to a load forecast.

No clock and no Home Assistant: the integration passes on what it has read, and the time. What must
be remembered until the next time is in LoadMemory. Hours are counted since 1970, as in load.py.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Literal, NamedTuple

import numpy as np
from pydantic import AwareDatetime, BaseModel, ConfigDict

from .load import (
    AVERAGE_DAYS,
    DAY,
    HOUR,
    History,
    NotEnoughHistoryError,
    average,
    house_load,
    learned,
    usable_hours,
    without_stops,
)
from .models import MAX_HORIZON, HouseSensors

type Method = Literal["learned", "average"]

LEAST_DAYS = 2
# As far as the longest plan, also when the forecast is a few hours old.
HOURS_AHEAD = MAX_HORIZON // 4 + 8

WEATHER_LASTS = timedelta(hours=12)
LONGEST_GAP = 6  # hours between two values from the weather service, or it is not known
DIFFERENCE_DAYS = 14
LARGEST_DIFFERENCE = 3  # °C
LEAST_DIFFERENCES = 24  # hours: a part of a day says nothing about the others
SILENT_HOURS = 24  # a sensor without values for so long is worth telling

TEST_DAYS = 14
TEST_FROM = time(14)  # when the prices of tomorrow are known
TEST_HOURS = 34  # until the end of tomorrow
LEAST_TEST_HOURS = 17  # half of them. A car that charges leaves many out
LEAST_TEST_DAYS = 7
LARGEST_ERROR = 1.1  # times the error of the average, or the average is used

REPLACED_HOURS = 7 * DAY  # at most, that the old and the new sensor both have values

NO_STATISTICS = "it has no long-term statistics"
SILENT_CHARGER = "it has no value for many hours. It must report 0 when it does not charge"
LOWEST_SUN = np.sin(np.radians(-0.833))  # when its upper edge is at the horizon


class Place(NamedTuple):
    latitude: float
    longitude: float
    zone: tzinfo


class Readings(NamedTuple):
    """Hourly means by entity ID, in W or °C, from the hour `first`. NaN where there is none.

    All of them are equally long.
    """

    first: int
    values: Mapping[str, np.ndarray]
    # The hour of the first value ever, also when it is before `first`. Missing if there is none.
    first_values: Mapping[str, int]
    last_values: Mapping[str, int]  # the same for the last value ever
    problems: Mapping[str, str] = {}  # by entity ID: why there are no values


class Weather(NamedTuple):
    """The temperature ahead, in °C by hour, or why there is none."""

    temperatures: Mapping[int, float]
    problem: str | None = None


class SensorProblem(BaseModel):
    source: str  # the field in HouseSensors
    entity_id: str
    problem: str
    using_data_from: AwareDatetime | None = None


class ReplacedSensor(BaseModel):
    """It counts as 0 from then on. Only for the diagnostics."""

    source: str
    entity_id: str
    replaced_by: str
    since: AwareDatetime


class LoadForecast(BaseModel):
    made_at: AwareDatetime
    start: AwareDatetime
    watts: list[float]  # one for each hour
    method: Method
    days_used: int


class LoadMemory(BaseModel):
    """What was learned last time. The integration saves it."""

    model_config = ConfigDict(allow_inf_nan=False)

    sensors: HouseSensors  # with others, nothing here is true any more
    forecast: LoadForecast | None = None
    message: str = "The house is still being learned"  # why there is no forecast
    problems: list[SensorProblem] = []
    replaced: list[ReplacedSensor] = []
    method: Method = "learned"  # to use when there is enough history for it
    weather: dict[int, float] = {}
    weather_at: AwareDatetime | None = None
    # What the sensor said minus what the weather service said, by hour.
    differences: dict[int, float] = {}
    tested_on: date | None = None
    errors_percent: dict[Method, float] = {}  # of the energy, in the last test


def learn(
    memory: LoadMemory,
    readings: Readings,
    weather: Weather | None,
    now: datetime,
    place: Place,
) -> LoadMemory:
    """The new memory, with a new forecast or the reason why there is none.

    `now` is in the home's time zone, and `weather` is None if no weather entity is chosen.
    """
    sensors, hour = memory.sensors, int(now.timestamp()) // HOUR
    problems = _sensor_problems(sensors, readings, hour, place)
    memory = memory.model_copy(update={"replaced": _replaced_sensors(sensors, readings, hour)})
    for entity_id in sensors.needed:
        if entity_id not in readings.first_values:
            problem = readings.problems.get(entity_id, NO_STATISTICS)
            message = f"The house cannot be learned: {entity_id} cannot be used, {problem}"
            return memory.model_copy(
                update={"forecast": None, "message": message, "problems": problems}
            )
    history = make_history(sensors, readings, place).before(hour)
    measured = None if history.temperature is None else without_stops(history.temperature)
    known = _Weather(memory, weather, measured, history.first, now)
    changes = {
        "problems": problems + known.problems,
        "weather": known.temperatures,
        "weather_at": known.at,
        "differences": known.differences,
    }
    hours = usable_hours(history).sum()
    try:
        if hours < LEAST_DAYS * DAY:
            raise NotEnoughHistoryError(
                f"The house is still being learned: there are {hours} hours of history, and "
                f"{LEAST_DAYS * DAY} are needed"
            )
        if memory.tested_on != now.date():
            errors = compare_methods(history, now)
            changes |= {
                "tested_on": now.date(),
                "errors_percent": errors,
                "method": choose(memory.method, errors),
            }
        temperatures = known.ahead(hour)
        # Also when it is not used: without any values for a week, there is nothing to go on.
        method, found = "average", average(history, hour, HOURS_AHEAD, place.zone)
        if changes.get("method", memory.method) == "learned" and (
            better := learned(history, hour, temperatures, place.zone)
        ):
            method, found = "learned", better
    except NotEnoughHistoryError as err:
        changes |= {"forecast": None, "message": str(err)}
        if silent := _silent_chargers(sensors, readings, hour, place):
            named = {problem.entity_id for problem in silent}
            others = [problem for problem in changes["problems"] if problem.entity_id not in named]
            changes["problems"] = silent + others
            changes["message"] = ". ".join(
                f"The house cannot be learned yet: {problem.entity_id} cannot be used, "
                f"{problem.problem}"
                for problem in silent
            )
        return memory.model_copy(update=changes)
    changes["forecast"] = LoadForecast(
        made_at=now.astimezone(UTC),
        start=datetime.fromtimestamp(hour * HOUR, UTC),
        watts=found.watts.round(1).tolist(),
        method=method,
        days_used=found.days,
    )
    return memory.model_copy(update=changes)


def _silent_chargers(
    sensors: HouseSensors, readings: Readings, hour: int, place: Place
) -> list[SensorProblem]:
    """The chargers whose missing values are the reason why there is too little history.

    That is when there would be enough if they had said 0. Either each of them is reason enough,
    or it takes all of them.
    """

    def is_enough(always_0: Sequence[str]) -> bool:
        values = {id_: np.nan_to_num(readings.values[id_]) for id_ in always_0}
        filled = readings._replace(values={**readings.values, **values})
        usable = usable_hours(make_history(sensors, filled, place).before(hour))
        return usable.sum() >= LEAST_DAYS * DAY and usable[-AVERAGE_DAYS * DAY :].any()

    chargers = sensors.car_power
    if not chargers or not is_enough(chargers):
        return []
    alone = [one for one in chargers if not is_enough([id_ for id_ in chargers if id_ != one])]
    return [
        SensorProblem(source="car_power", entity_id=entity_id, problem=SILENT_CHARGER)
        for entity_id in alone or chargers
    ]


def make_history(sensors: HouseSensors, readings: Readings, place: Place) -> History:
    values = readings.values
    cars = _without_gaps(sensors.car_power, readings)
    solar = battery = None
    if sensors.house_power:
        grid_in, grid_out = values[sensors.house_power], 0
    else:
        grid_in, grid_out = values[sensors.grid_import_power], values[sensors.grid_export_power]
        if sensors.solar_power:
            # Many inverters are silent at night.
            dark = ~sun_is_up(readings.first, len(grid_in), place)
            solar = np.sum(_without_gaps(sensors.solar_power, readings, dark), axis=0)
        if sensors.battery_power:
            (battery,) = _without_gaps([sensors.battery_power], readings)
            if sensors.battery_power_positive == "charging":
                battery = -battery
    return History(
        readings.first,
        house_load(grid_in, grid_out, solar, battery, np.sum(cars, axis=0) if cars else None),
        np.max(cars, axis=0) if cars else None,
        values.get(sensors.outdoor_temperature),
    )


def _without_gaps(
    entity_ids: Sequence[str], readings: Readings, silent: np.ndarray | bool = False
) -> list[np.ndarray]:
    """With 0 where it is known that a sensor had nothing to say: before its first value ever, after
    another one has replaced it, and in the `silent` hours. Other gaps are still NaN."""
    found = []
    for entity_id in entity_ids:
        values = readings.values[entity_id]
        hour = readings.first + np.arange(len(values))
        nothing = silent | (hour < readings.first_values[entity_id])
        if (replaced := _replaced_from(entity_id, entity_ids, readings)) is not None:
            nothing |= hour >= replaced
        found.append(np.where(np.isnan(values) & nothing, 0, values))
    return found


def _replaced_from(entity_id: str, entity_ids: Sequence[str], readings: Readings) -> int | None:
    """The hour when an ended sensor was replaced: the first value of the one that came after it.

    Also gives an hour for a sensor that still works, when another one is new.
    """
    after = _came_after(entity_id, entity_ids, readings)
    if not after:
        return None
    return max(readings.first_values[after[0]], readings.last_values[entity_id] + 1)


def _came_after(entity_id: str, entity_ids: Sequence[str], readings: Readings) -> list[str]:
    """The sensors that can have replaced this one, the first of them first.

    Two that have worked side by side for longer than a week do not replace each other.
    """
    first, last = readings.first_values, readings.last_values[entity_id]
    after = [
        other
        for other in entity_ids
        if other in first
        and first[other] > first[entity_id]
        and first[other] >= last - REPLACED_HOURS
    ]
    return sorted(after, key=first.__getitem__)


def _replaced_sensors(sensors: HouseSensors, readings: Readings, hour: int) -> list[ReplacedSensor]:
    """Those that have ended, and count as 0 because another one came after them."""
    found = []
    for source, entity_id in sensors.with_statistics:
        several, last = getattr(sensors, source), readings.last_values.get(entity_id)
        if not isinstance(several, list) or last is None or last >= hour - SILENT_HOURS:
            continue
        if after := _came_after(entity_id, several, readings):
            since = _replaced_from(entity_id, several, readings)
            found.append(
                ReplacedSensor(
                    source=source,
                    entity_id=entity_id,
                    replaced_by=after[0],
                    since=datetime.fromtimestamp(since * HOUR, UTC),
                )
            )
    return found


def sun_is_up(first: int, count: int, place: Place) -> np.ndarray:
    """If the sun is up at the start, in the middle or at the end of each hour.

    The Astronomical Almanac's short formula, which is right within a minute or so.
    """
    hours = first + np.arange(2 * count + 1) / 2
    days = hours / 24 + 2440587.5 - 2451545.0  # since noon on 1 January 2000
    anomaly = np.radians(357.529 + 0.98560028 * days)
    longitude = np.radians(
        280.459 + 0.98564736 * days + 1.915 * np.sin(anomaly) + 0.020 * np.sin(2 * anomaly)
    )
    tilt = np.radians(23.439)
    declination = np.arcsin(np.sin(tilt) * np.sin(longitude))
    ascension = np.arctan2(np.cos(tilt) * np.sin(longitude), np.cos(longitude))
    sidereal = np.radians((18.697374558 + 24.06570982441908 * days) * 15 + place.longitude)
    latitude = np.radians(place.latitude)
    height = np.sin(latitude) * np.sin(declination) + np.cos(latitude) * np.cos(
        declination
    ) * np.cos(sidereal - ascension)
    up = height > LOWEST_SUN
    return up[:-1:2] | up[1::2] | up[2::2]


def compare_methods(history: History, now: datetime) -> dict[Method, float]:
    """How wrong the energy has been over the last days, in per cent, with only earlier data.

    Both on the same usable hours, so without a car that charges, and only on days when there was
    enough to learn from. With the temperature that was measured, because old weather forecasts are
    not saved. Empty if there are too few such days.
    """
    if history.temperature is None:
        return {}
    hour, zone = int(now.timestamp()) // HOUR, now.tzinfo
    usable = usable_hours(history)
    measured = without_stops(history.temperature)
    wrong: dict[Method, float] = dict.fromkeys(("learned", "average"), 0.0)
    used, days = 0.0, 0
    for back in range(2, TEST_DAYS + 2):  # the one from yesterday has not ended
        begin = datetime.combine(now.date() - timedelta(days=back), TEST_FROM, zone)
        start = int(begin.timestamp()) // HOUR
        first = start - history.first
        if start + TEST_HOURS > hour or first < 0:
            continue
        ahead = slice(first, first + TEST_HOURS)
        real, known = history.load[ahead], usable[ahead]
        if known.sum() < LEAST_TEST_HOURS:
            continue
        try:
            simple = average(history, start, TEST_HOURS, zone)
        except NotEnoughHistoryError:
            continue
        better = learned(history, start, measured[ahead], zone)
        if better is None:
            continue
        for method, found in (("learned", better), ("average", simple)):
            wrong[method] += abs((found.watts - real)[known].sum())
        used += real[known].sum()
        days += 1
    if days < LEAST_TEST_DAYS or not used:
        return {}
    return {method: round(100 * error / used, 1) for method, error in wrong.items()}


def choose(current: Method, errors: Mapping[Method, float]) -> Method:
    """What was learned must earn its place. Without a test, nothing changes."""
    if not errors:
        return current
    if errors["learned"] > LARGEST_ERROR * errors["average"]:
        return "average"
    return "learned"


class _Weather:
    """The new weather forecast, or the last one, and how it differs from the sensor."""

    def __init__(
        self,
        memory: LoadMemory,
        weather: Weather | None,
        measured: np.ndarray | None,
        first: int,
        now: datetime,
    ) -> None:
        self._measured, self._first = measured, first
        self.temperatures, self.at = dict(memory.weather), memory.weather_at
        self.problems: list[SensorProblem] = []
        self.differences = self._compare(memory, int(now.timestamp()) // HOUR)
        if weather is None:
            self.temperatures, self.at = {}, None
        elif weather.temperatures:
            self.temperatures = dict(weather.temperatures)
            self.at = now.astimezone(UTC)
        else:
            if self.at is not None and now.astimezone(UTC) - self.at > WEATHER_LASTS:
                self.temperatures, self.at = {}, None
            self.problems = [
                SensorProblem(
                    source="weather",
                    entity_id=memory.sensors.weather,
                    problem=weather.problem or "it has no hourly forecast",
                    using_data_from=self.at,
                )
            ]

    def _measured_at(self, hour: int) -> float:
        i = hour - self._first
        if self._measured is None or not 0 <= i < len(self._measured):
            return np.nan
        return float(self._measured[i])

    def _compare(self, memory: LoadMemory, hour: int) -> dict[int, float]:
        """With the forecast that was used until now."""
        found = dict(memory.differences)
        for h, forecast in memory.weather.items():
            if h < hour and h not in found and not np.isnan(value := self._measured_at(h)):
                found[h] = round(value - forecast, 2)
        return {h: x for h, x in found.items() if hour - DIFFERENCE_DAYS * DAY <= h < hour}

    def ahead(self, hour: int) -> np.ndarray:
        """NaN where it is not known."""
        difference = 0.0
        if len(self.differences) >= LEAST_DIFFERENCES:
            mean = np.mean(list(self.differences.values()))
            difference = np.clip(mean, -LARGEST_DIFFERENCE, LARGEST_DIFFERENCE)
        points = {h: t + difference for h, t in self.temperatures.items() if h >= hour - 1}
        wanted = np.arange(hour, hour + HOURS_AHEAD)
        if not points:
            return np.full(HOURS_AHEAD, np.nan)
        # Some services begin with the next hour. Then the sensor's last value is a good start.
        if not np.isnan(last := self._measured_at(hour - 1)):
            points[hour - 1] = last
        hours = np.array(sorted(points))
        after = np.searchsorted(hours, wanted)
        inside = (after < len(hours)) & (wanted >= hours[0])
        gap = np.full(HOURS_AHEAD, np.inf)
        gap[inside] = hours[after[inside]] - hours[np.maximum(after[inside] - 1, 0)]
        found = np.interp(wanted, hours, [points[h] for h in hours])
        return np.where(np.isin(wanted, hours) | (gap <= LONGEST_GAP), found, np.nan)


def _sensor_problems(
    sensors: HouseSensors, readings: Readings, hour: int, place: Place
) -> list[SensorProblem]:
    """The chosen sensors that say nothing, or have stopped."""
    found = []
    for source, entity_id in sensors.with_statistics:
        problem, last = readings.problems.get(entity_id), readings.last_values.get(entity_id)
        if problem is None and last is None:
            problem = NO_STATISTICS
        elif problem is None and last < hour - SILENT_HOURS:
            several = getattr(sensors, source)
            if isinstance(several, list) and _replaced_from(entity_id, several, readings):
                continue
            # In the dark, solar panels have nothing to say.
            if source == "solar_power" and not sun_is_up(last + 1, hour - last - 1, place).any():
                continue
            problem = "it has no new values"
        if problem is not None:
            since = None if last is None else datetime.fromtimestamp(last * HOUR, UTC)
            found.append(
                SensorProblem(
                    source=source, entity_id=entity_id, problem=problem, using_data_from=since
                )
            )
    return found

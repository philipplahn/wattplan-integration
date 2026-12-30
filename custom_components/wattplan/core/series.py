"""Prices and forecasts from entities, as one value per quarter-hour.

Pure functions without a clock or Home Assistant. Only the integration uses them.
"""

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

from .models import MAX_HORIZON, MIN_HORIZON, SLOT_HOURS, SLOT_MINUTES

SLOT = timedelta(minutes=SLOT_MINUTES)
LONGEST_LAST_STEP = timedelta(hours=1)
ENERGY_LASTS = timedelta(hours=1)  # at most, so that a night that is left out has no sun

type Quarters = list[float | None]  # None: no value for that quarter-hour


class SeriesError(ValueError):
    """Data that cannot be used. The message says why, but not which entity it came from."""


class Step(NamedTuple):
    """A value and the time it applies, in UTC, so that the clock changes do no harm."""

    start: datetime
    end: datetime
    value: float


class Series(NamedTuple):
    steps: list[Step]
    unit: str | None  # None: the entity's own unit


def read_series(attributes: Mapping[str, Any]) -> Series:
    """From the first of the known attributes that the entity has. Raises SeriesError."""
    for name, (points, unit, lasts) in FORMATS.items():
        if name == "wh_period_15m" and "watts" in attributes and not attributes.get(name):
            raise SeriesError(
                f"it has the attribute watts but no values in {name}: "
                "update the integration that it comes from"
            )
        if attributes.get(name) is not None:
            try:
                return Series(_steps(points(attributes[name]), lasts), unit)
            except SeriesError as err:
                raise SeriesError(f"the attribute {name} {err}") from None
    raise SeriesError(NO_FORMAT)


def has_known_format(attributes: Mapping[str, Any]) -> bool:
    """Also Open-Meteo's from before `wh_period_15m`, which has a message of its own."""
    return "watts" in attributes or any(attributes.get(name) is not None for name in FORMATS)


def quarter_hours(
    steps: Iterable[Step], start: datetime, count: int = MAX_HORIZON, *, whole: bool = False
) -> Quarters:
    """The time-weighted mean of each quarter-hour, over the part of it that has a value.

    With `whole`, the rest of such a quarter-hour counts as 0.
    """
    start = start.astimezone(UTC)
    parts: list[list[tuple[float, float]]] = [[] for _ in range(count)]  # seconds and value
    for step in steps:
        first = max((step.start - start) // SLOT, 0)
        for i in range(first, count):
            slot = start + i * SLOT
            if slot >= step.end:
                break
            overlap = min(step.end, slot + SLOT) - max(step.start, slot)
            parts[i].append((overlap.total_seconds(), step.value))
    if whole:
        for part in parts:
            missing = SLOT.total_seconds() - sum(seconds for seconds, _ in part)
            if part and missing > 0:
                part.append((missing, 0.0))
    return [_mean(part) for part in parts]


def add_up(several: Sequence[Quarters]) -> Quarters:
    """Values for the same quarter-hour are added. Different ones complement each other."""
    found = ([v for v in values if v is not None] for values in zip(*several, strict=True))
    return [sum(values) if values else None for values in found]


def plan_length(
    start: datetime, needed: Mapping[str, Quarters], shortest: int = MIN_HORIZON
) -> int:
    """How many quarter-hours have all of `needed`, which is by the name to use in the message.

    Raises SeriesError with the name of the one that ends first, if that is too few for a plan.
    """
    lengths = {
        name: next((i for i, v in enumerate(values) if v is None), len(values))
        for name, values in needed.items()
    }
    name = min(lengths, key=lengths.__getitem__)
    length = min(lengths[name], MAX_HORIZON)
    if length < shortest:
        end = (start.astimezone(UTC) + length * SLOT).astimezone(start.tzinfo)
        raise SeriesError(
            f"{name} has no value from {end:%Y-%m-%d %H:%M}, and the plan needs at least "
            f"{shortest} quarter-hours"
        )
    return length


type Points = Iterable[tuple[Any, Any]]  # start and value, just as the entity has them


def _from_list(start_key: str, value_key: str) -> Callable[[Any], Points]:
    def points(data: Any) -> Points:
        if not isinstance(data, list | tuple):
            raise SeriesError("is not a list")
        for item in data:
            if not isinstance(item, Mapping) or start_key not in item or value_key not in item:
                raise SeriesError(f"has an item without {start_key} and {value_key}")
            yield item[start_key], item[value_key]

    return points


def _times_and_values(data: Any) -> Points:
    if not isinstance(data, Mapping):
        raise SeriesError("is not a list of times with a value each")
    return data.items()


def _from_quarter_hour_energy(data: Any) -> Points:
    for start, value in _times_and_values(data):
        energy = _number(value)
        yield start, energy if energy is None else energy / SLOT_HOURS


def _from_energy(data: Any) -> Points:
    """Wh from each time until the next one, but for at most one hour."""
    steps = [
        step._replace(end=min(step.end, step.start + ENERGY_LASTS))
        for step in _steps(_times_and_values(data), None)
    ]
    hour = timedelta(hours=1)
    gaps = {step.end: None for step in steps}  # unless something starts then
    return (gaps | {s.start: s.value / ((s.end - s.start) / hour) for s in steps}).items()


# In the order they are looked for. The unit is None when the entity's own unit applies, and the
# time that each value lasts is None when it lasts until the next one.
FORMATS: dict[str, tuple[Callable[[Any], Points], str | None, timedelta | None]] = {
    # WattPlan's own sensors, and template sensors.
    "plan": (_from_list("start", "value"), None, None),
    # Solcast. Always the mean power in kW, although the unit of the sensor is kWh.
    "detailedForecast": (_from_list("period_start", "pv_estimate"), "kW", timedelta(minutes=30)),
    # Open-Meteo Solar Forecast. Wh in the quarter-hour that starts then, whatever the unit of the
    # sensor is. Its attribute `watts` is the power at the end of each quarter-hour, not the mean.
    "wh_period_15m": (_from_quarter_hour_energy, "W", SLOT),
    # What the energy dashboard gets. No sensor has it: see the integration's solar_curves.py.
    "wh_hours": (_from_energy, "W", None),
}
NO_FORMAT = f"it has none of the attributes {', '.join(x for x in FORMATS if x != 'wh_hours')}"


def _steps(points: Points, lasts: timedelta | None) -> list[Step]:
    """A value applies until the next start, but at most as long as `lasts`.

    Without `lasts`, the last value applies as long as the step before it.
    """
    values: dict[datetime, float | None] = {}
    for start, value in points:
        time, number = _time(start), _number(value)
        if values.setdefault(time, number) != number:
            raise SeriesError(f"has two different values for {start}")
    if not values:
        raise SeriesError("is empty")
    starts = sorted(values)
    if lasts is not None:
        last = lasts
    else:  # a single value has no step before it
        last = min(starts[-1] - starts[-2], LONGEST_LAST_STEP) if len(starts) > 1 else SLOT
    ends = [*starts[1:], starts[-1] + last]
    if lasts is not None:
        ends = [min(end, start + lasts) for start, end in zip(starts, ends, strict=True)]
    # No value (null) is a gap: the value before it has ended.
    return [
        Step(start, end, values[start])
        for start, end in zip(starts, ends, strict=True)
        if values[start] is not None
    ]


def _time(value: Any) -> datetime:
    if isinstance(value, str):
        with suppress(ValueError):  # refused below
            value = datetime.fromisoformat(value)
    if not isinstance(value, datetime):
        raise SeriesError(f"has {value!r}, which is not a time")
    if value.utcoffset() is None:
        raise SeriesError(f"has a time without a time zone: {value}")
    return value.astimezone(UTC)


def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = math.nan if isinstance(value, bool) else float(value)
    except (TypeError, ValueError, OverflowError):
        number = math.nan
    if not math.isfinite(number):
        raise SeriesError(f"has {value!r}, which is not a number")
    return number


def _mean(parts: list[tuple[float, float]]) -> float | None:
    if not parts:
        return None
    if len({value for _, value in parts}) == 1:
        return parts[0][1]  # exactly, without rounding errors
    return sum(seconds * value for seconds, value in parts) / sum(seconds for seconds, _ in parts)

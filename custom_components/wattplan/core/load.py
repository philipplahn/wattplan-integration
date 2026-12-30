"""A load forecast that learns from the house's own history.

Pure functions without a clock or Home Assistant. Only the integration uses them. Times are whole
hours since 1970, and powers are the mean of an hour in W.
"""

from datetime import datetime, tzinfo
from typing import NamedTuple

import numpy as np

HOUR = 3600
DAY = 24  # hours
HISTORY_DAYS = 400
AVERAGE_DAYS = 7
CORRECTION_DAYS = 3
LEAST_DAYS_TO_LEARN = 14
LEAST_HOURS_TO_CORRECT = 12

# A daily pattern from the last weeks. A weight is halved after so many days.
PATTERN_DAYS, PATTERN_HALVED = 84, 14
PATTERN_PENALTY = 5.0  # days without a difference, for an hour of the day with little data
HIGHEST_RECENT = 3  # times the fit. More than that does not count as a habit

BASE_TEMPERATURES = (12, 14, 16, 18, 20)  # in °C. Heating starts below it
CHARGING_W = 100  # a car charges
STOPPED_HOURS = 12  # a sensor that says exactly the same for so long has stopped
LEAST_HOURS_OF_24 = 12  # for a mean of the last 24 hours
HOUR_PENALTY, HEATING_PENALTY = 20.0, 1.0
CORRECTION = 0.8  # of the difference to the last days
LARGEST_CORRECTION = 2  # and half as the smallest
HIGHEST = 2  # times the highest load in the history
IMPOSSIBLE_W = -50  # something gives power that no sensor measures. Above it, it is only noise


class NotEnoughHistoryError(ValueError):
    """There is nothing to make a forecast from."""


class History(NamedTuple):
    """One value for every hour from `first`, with NaN where there is none."""

    first: int
    load: np.ndarray  # the house without the car
    # The highest power of any car charger. NaN: one of them may be charging.
    car: np.ndarray | None = None
    temperature: np.ndarray | None = None  # outdoors, in °C

    def before(self, now: int) -> "History":
        """What was known then, up to that hour even if the last values are missing."""
        count = max(now - self.first, 0)
        missing = np.full(max(count - len(self.load), 0), np.nan)
        return History(
            self.first,
            *(None if x is None else np.concatenate([x[:count], missing]) for x in self[1:]),
        )


class Forecast(NamedTuple):
    watts: np.ndarray  # one value for each hour ahead
    days: int  # with something to make it from


def house_load(
    grid_in: np.ndarray,
    grid_out: np.ndarray,
    solar: np.ndarray | None = None,
    battery: np.ndarray | None = None,
    car: np.ndarray | None = None,
) -> np.ndarray:
    """What the house uses without the car. `battery` is positive when discharging.

    NaN when one of them has no value, or when the sum is impossible, as with solar panels that
    were there before their sensor. `car` is the sum of all chargers.
    """
    load = grid_in - grid_out
    for power in (solar, battery):
        if power is not None:
            load = load + power
    if car is not None:
        load = load - car
    return np.where(load < IMPOSSIBLE_W, np.nan, np.clip(load, 0, None))


def average(history: History, now: int, hours: int, zone: tzinfo) -> Forecast:
    """The mean of each hour of the day over the last days."""
    history = history.before(now)
    use = usable_hours(history) & _last(history, AVERAGE_DAYS)
    if not use.any():
        raise NotEnoughHistoryError(
            f"The house has no usable history from the last {AVERAGE_DAYS} days"
        )
    hour = _hours_of_day(history.first, now + hours, zone)
    past, ahead = hour[: len(use)], hour[len(use) :]
    seen = np.unique(past[use])
    means = [history.load[use & (past == h)].mean() for h in seen]
    # An hour of the day without values, as when a car always charges then, lies between its
    # neighbours.
    return _forecast(np.interp(ahead, seen, means, period=DAY), history, use)


def learned(
    history: History,
    now: int,
    temperature_ahead: np.ndarray,
    zone: tzinfo,
    days: int = HISTORY_DAYS,
) -> Forecast | None:
    """One value for each hour in `temperature_ahead`, which starts at `now`.

    None if there is too little to learn from. An hour without a temperature gets the average.
    """
    history = history.before(now)
    if history.temperature is None or np.isnan(temperature_ahead).all():
        return None
    count = len(history.load)
    t = np.concatenate([without_stops(history.temperature), temperature_ahead])
    t24 = _mean_of_24_hours(t)
    # When the sensor has been silent, the first hours ahead have no such mean. Then the mean of
    # the first day ahead is close enough.
    first_day = temperature_ahead[:DAY][~np.isnan(temperature_ahead[:DAY])]
    if len(first_day) >= LEAST_HOURS_OF_24:
        t24[count:] = np.where(np.isnan(t24[count:]), first_day.mean(), t24[count:])

    known = ~(np.isnan(t) | np.isnan(t24))
    usable = usable_hours(history) & known[:count]
    train, recent = (usable & _last(history, d) for d in (days, CORRECTION_DAYS))
    if train.sum() < LEAST_DAYS_TO_LEARN * DAY:
        return None
    hour = _hours_of_day(history.first, now + len(t) - count, zone)
    fitted = _fit(history.load, train, hour, t, t24)
    # A sensor that shows far too much must not be remembered as a habit.
    load = np.minimum(history.load, HIGHEST_RECENT * fitted[:count])
    fitted = np.clip(fitted + _recent_pattern(load, train, hour, fitted), 0, None)
    watts = np.where(known, fitted, np.nan)[count:]
    if recent.sum() >= LEAST_HOURS_TO_CORRECT:
        ratio = load[recent].sum() / max(fitted[:count][recent].sum(), 1)
        ratio = np.clip(ratio, 1 / LARGEST_CORRECTION, LARGEST_CORRECTION)
        watts = watts * (1 + CORRECTION * (ratio - 1))
    if (missing := np.isnan(watts)).any():
        watts = np.where(missing, average(history, now, len(watts), zone).watts, watts)
    return _forecast(watts, history, train)


def _fit(
    load: np.ndarray, train: np.ndarray, hour: np.ndarray, t: np.ndarray, t24: np.ndarray
) -> np.ndarray:
    """What the model says for every hour, also the ones ahead.

    Ridge regression: a level for each hour of the day, and two heating terms that can never be
    negative. They are the degrees below a base temperature, now and as a mean over 24 hours. The
    base temperature that fits best is used.
    """
    rows = np.flatnonzero(train)
    seen, mean = np.unique(hour[rows]), load[rows].mean()
    best = np.inf, np.empty(0)
    for base in BASE_TEMPERATURES:
        below = [np.clip(base - x, 0, None) / 10 for x in (t, t24)]
        x = np.column_stack([np.eye(DAY)[hour], *below])
        used = list(range(DAY + 2))
        while True:
            a = x[np.ix_(rows, used)]
            penalty = [HOUR_PENALTY if i < DAY else HEATING_PENALTY for i in used]
            c = np.linalg.solve(a.T @ a + np.diag(penalty), a.T @ (load[rows] - mean))
            negative = [i for i, value in zip(used, c, strict=True) if i >= DAY and value < 0]
            if not negative:
                break
            used.remove(negative[0])
        # As in `average`, for an hour of the day that was never seen.
        c[:DAY] = np.interp(range(DAY), seen, c[seen], period=DAY)
        fitted = x[:, used] @ c + mean
        error = ((fitted[rows] - load[rows]) ** 2).mean()
        if error < best[0]:
            best = error, np.clip(fitted, 0, None)
    return best[1]


def _recent_pattern(
    load: np.ndarray, train: np.ndarray, hour: np.ndarray, fitted: np.ndarray
) -> np.ndarray:
    """What the last weeks add to the fit at each hour of the day, for every hour."""
    count = len(load)
    rows = np.flatnonzero(train)
    rows = rows[rows >= count - PATTERN_DAYS * DAY]
    weights = 0.5 ** ((count - 1 - rows) / (PATTERN_HALVED * DAY))
    difference = load[rows] - fitted[rows]

    def smooth_sum(values: np.ndarray) -> np.ndarray:
        x = np.bincount(hour[rows], values, minlength=DAY)
        return np.roll(x, 1) / 4 + x / 2 + np.roll(x, -1) / 4

    return (smooth_sum(weights * difference) / (smooth_sum(weights) + PATTERN_PENALTY))[hour]


def _forecast(watts: np.ndarray, history: History, use: np.ndarray) -> Forecast:
    days = len(np.unique((len(use) - 1 - np.flatnonzero(use)) // DAY))
    return Forecast(np.clip(watts, 0, HIGHEST * np.nanmax(history.load)), days)


def _hours_of_day(first: int, end: int, zone: tzinfo) -> np.ndarray:
    return np.array([datetime.fromtimestamp(h * HOUR, zone).hour for h in range(first, end)])


def _last(history: History, days: int) -> np.ndarray:
    count = len(history.load)
    return np.arange(count) >= count - days * DAY


def usable_hours(history: History) -> np.ndarray:
    """Hours with a load, and without a car that charges then, before or after.

    Chargers can report too low a power, and the rest would look like the house. When a charger's
    sensor has no value, the car may be charging.
    """
    known = ~np.isnan(history.load)
    if history.car is None:
        return known
    charging = np.isnan(history.car) | (history.car > CHARGING_W)
    near = charging.copy()
    near[1:] |= charging[:-1]
    near[:-1] |= charging[1:]
    return known & ~near


def without_stops(t: np.ndarray) -> np.ndarray:
    """NaN where the sensor has stopped."""
    t, first = t.copy(), 0
    for i in range(1, len(t) + 1):
        if i == len(t) or t[i] != t[first]:
            if i - first >= STOPPED_HOURS:
                t[first:i] = np.nan
            first = i
    return t


def _mean_of_24_hours(t: np.ndarray) -> np.ndarray:
    known = ~np.isnan(t)
    sums = np.cumsum(np.concatenate([[0.0], np.where(known, t, 0)]))
    counts = np.cumsum(np.concatenate([[0], known]))
    out = np.full(len(t), np.nan)
    if len(t) >= DAY:
        total, count = sums[DAY:] - sums[:-DAY], counts[DAY:] - counts[:-DAY]
        enough = count >= LEAST_HOURS_OF_24
        out[DAY - 1 :][enough] = total[enough] / count[enough]
    return out

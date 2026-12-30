---
title: Prices and forecasts
parent: Reference
nav_order: 1
---
<!-- {% raw %} -->

# Prices and forecasts

These are the fields under **Sources** in the form. With [Plan by itself](when-it-plans.md) on, all are needed except the two for the sun and the two for the power right now, and the load can be learned instead. With it off, everything is optional: what you leave out, your automation must send itself.

| Source | What it needs |
|---|---|
| Buy price, sell price | A price for each time, per kWh or MWh. The unit must use the currency in Home Assistant's own settings, such as `SEK/kWh` or `EUR/MWh`. `kr/kWh` and `öre/kWh` are refused |
| Load forecast | The power that the house will use at each time, without the car, in `W` or `kW`. Leave it empty to [let WattPlan learn the load](learned-load.md) |
| Solar forecast | One or more forecasts, which are added together, such as two roofs. From Solcast and Open-Meteo Solar Forecast, choose both today and tomorrow. From Forecast.Solar, one sensor is enough. Leave it empty if you have no solar panels |
| Solar correction | A number from 0 to 10 that the solar forecast is multiplied by |
| Battery level | The level now, in `%` |
| Reserve | The lowest level during the plan and at its end, in `%`. An entity, or a number under **Fixed reserve** |
| Highest charge power | A fixed number in W |
| Highest charge power now, highest discharge power now | What the inverter says that the battery can take or give right now, in `W` or `kW`. Both are optional, see [The power right now](#the-power-right-now) |

The prices and forecasts are read from an attribute of the entity:

- `plan`: a list of `{start, value}`, in the unit of the entity. Use this in your own template sensors, as in the [examples](../examples.md).
- `detailedForecast`, from Solcast.
- `wh_period_15m`, from Open-Meteo Solar Forecast 0.1.33 or later.

**Forecast.Solar** has no such attribute, but its sensors work anyway: WattPlan gets the same forecast as Home Assistant's energy dashboard. Any one of its sensors gives all of it, for all days, and choosing more of them changes nothing. Two roofs that are set up separately are two forecasts: choose one sensor from each. It has one value per hour or finer, and the free account only covers today and tomorrow. Other integrations that give the energy dashboard a solar forecast can work in the same way, but are not tested.

The times must have a time zone. A value applies until the next one starts, so quarter-hours, half-hours and hours all work. The plan ends where the first of the prices and the load ends, at most 36 hours ahead. It needs at least 2 hours.

## The power right now

A cold or nearly full battery can take less than usual. If your inverter reports the highest power right now, WattPlan can use it for the first part of the plan:

| Power | Used for |
|---|---|
| Charge | The quarter-hours that begin less than 30 minutes after the plan is made, and the one that has begun |
| Discharge | The same, but less than 2 hours |

- After that, the fixed numbers apply: **Highest charge power**, and **Highest discharge power** under **Battery and grid**. What an inverter reports now says little about later.
- The discharge power is before losses, like the fixed number.
- The power can be higher than the fixed number. The limits for the inverter and the grid still apply.
- A power below 5 % of the fixed number is not used. Many inverters say 0 when the battery is full, empty or resting, and it would then never start.
- If no plan is possible with the power right now, such as with much sun, a low export limit and a nearly full battery, WattPlan makes the plan with the fixed numbers instead. `message` in `sensor.wattplan_status` then says so, and why. Limits that you send yourself are never replaced: the answer is then an error.
- A new value does not give a new plan. The next plan uses it.

<!-- {% endraw %} -->

---
title: Sensors
parent: Reference
nav_order: 5
---
<!-- {% raw %} -->

# Sensors

| Sensor | Shows |
|---|---|
| `sensor.wattplan_battery_power` | Planned battery power now, in W. Positive when discharging |
| `sensor.wattplan_grid_power` | Planned grid power now, in W. Positive when you buy |
| `sensor.wattplan_soc` | Planned battery level at the end of this quarter-hour, in % |
| `sensor.wattplan_cost` | Cost of the whole plan, in your currency |
| `sensor.wattplan_ev_power` | Planned car power now, in W |
| `sensor.wattplan_load_forecast` | The learned load now, in W. Only there if you have chosen sensors to learn from |
| `sensor.wattplan_status` | How the last plan went |

With another **Name** in the form, such as "WattPlan test", they are called `sensor.wattplan_test_battery_power` and so on.

The sensors move to the next quarter-hour by themselves. All but the cost and the status have the whole plan in the attribute `plan`, which is not saved in the history. `status` changes last, so an automation that starts with it can read the other sensors at once.

| Status | Meaning |
|---|---|
| `waiting` | No plan yet |
| `optimal`, `feasible` | From the last plan. `feasible` means that time ran out before the plan was proven to be the cheapest |
| `error` | The last calculation failed. The other sensors still show the last good plan |
| `stale` | No good plan for 40 minutes, or the plan has run out. The other sensors are unavailable |

**Unavailable means that WattPlan does not know.** Let the battery run by itself then, and let the car charge.

`sensor.wattplan_status` has these attributes:

| Attribute | Shows |
|---|---|
| `calculated_at`, `solve_ms` | When the last good plan was made, and how long the calculation took |
| `message` | What it waits for, what went wrong, or something to know about the plan |
| `reason` | [Why the plan was made](when-it-plans.md). Only with **Plan by itself** on |
| `sources` | [Problems with your entities](unavailable-entities.md), if there are any |

`sensor.wattplan_cost` has `baseline_cost` and `savings`, and `sensor.wattplan_ev_power` has `mode`, `limit_w`, `energy_wh`, `sun_wh`, `shortfall_wh`, `waiting_wh`, `skipped_wh` and `cost`. They mean the same as in [the response](own-data.md).

`sensor.wattplan_load_forecast` has one value per hour in `plan`, and the attributes below. It is unavailable when there is no forecast, or when the last one is more than 6 hours old.

| Attribute | Shows |
|---|---|
| `method` | `learned` or `average` |
| `days_used` | How many days of history the forecast is made from |
| `made_at` | When the forecast was made |
| `error_percent` | How wrong the learned forecast of the total energy has been over the last 14 days |
| `average_error_percent` | The same for the 7-day average. Neither has a value until there are enough days to compare |

<!-- {% endraw %} -->

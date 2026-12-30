---
title: Send your own data
parent: Reference
nav_order: 7
---
<!-- {% raw %} -->

# Send your own data

With **Plan by itself** off, WattPlan makes a plan when an automation calls the action `wattplan.plan`. Do that every 15 minutes:

```yaml
alias: Make a plan
triggers:
  - trigger: time_pattern
    minutes: "/15"
    seconds: 20
actions:
  - action: wattplan.plan
```

You can also send some or all of the data yourself. **What you send always wins over the entities.** With everything in the request, no entity is read. This only works with **Plan by itself** off: with it on, every field but `ev` is refused.

```yaml
- action: wattplan.plan
  data:
    request: "{{ my_data }}"
  response_variable: wattplan_answer
```

`request` is an object with any of these fields. The names are the same as in EMHASS, so an existing payload can be reused:

```json
{
  "prediction_horizon": 96,
  "soc_init": 0.55,
  "soc_final": 0.20,
  "battery_minimum_state_of_charge": 0.10,
  "battery_charge_power_max": 8000,
  "load_power_forecast": [600, 550, ...],
  "pv_power_forecast": [0, 0, ...],
  "load_cost_forecast": [1.45, 1.40, ...],
  "prod_price_forecast": [0.60, 0.55, ...],
  "battery_discharge_availability": [1, 1, ...]
}
```

Powers are in W, prices in your currency per kWh and battery levels from 0 to 1. Every list has `prediction_horizon` values, one per quarter-hour. The first one is for the quarter-hour that begins at `start`. Names in bold are the fields in the form that are used instead.

| Field | Meaning |
|---|---|
| `prediction_horizon` | The number of quarter-hours in the plan, 8 to 144. *Left out: the prices and the load decide* |
| `soc_init` | The battery level now. *Left out: **Battery level*** |
| `soc_final` | The lowest battery level at the end of the plan. *Left out: **Reserve*** |
| `battery_minimum_state_of_charge` | The lowest battery level during the plan. *Left out: **Reserve*** |
| `battery_charge_power_max` | The highest charge power. *Left out: **Highest charge power*** |
| `load_power_forecast` | The load of the house, without the car. *Left out: **Load forecast**, or the learned load* |
| `pv_power_forecast` | The solar production. *Left out: **Solar forecast**, or 0* |
| `load_cost_forecast` | What you pay, with everything included. *Left out: **Buy price*** |
| `prod_price_forecast` | What you get for what you sell. *Left out: **Sell price*** |
| `battery_discharge_availability` | 0 where the battery must not discharge, otherwise 1. *Left out: it may always discharge* |
| `soc_min_forecast` | The lowest level at the end of each quarter-hour, instead of `battery_minimum_state_of_charge`. *Left out: the same level for the whole plan* |
| `charge_power_max_forecast` | The highest charge power in each quarter-hour, instead of `battery_charge_power_max`. *Left out: **Highest charge power now** for the first ones, unless you send `battery_charge_power_max`, which then applies to all* |
| `discharge_power_max_forecast` | The highest discharge power in each quarter-hour, before losses. *Left out: **Highest discharge power now** for the first ones, and then **Highest discharge power*** |
| `battery_power_now` | The battery's power now, positive when discharging. Only matters with a **Cost of changing power**. *Left out: the first power is free to choose* |
| `start` | When the first quarter-hour begins, with a time zone. It must be a whole quarter-hour. *Left out: the quarter-hour that it is now* |
| `planned_at` | When `soc_init` was read, with a time zone: from `start` until less than 15 minutes later. Only what is left of the first quarter-hour then counts. *Left out: the time now, if something is read from your entities and you did not send `start`. Otherwise the whole quarter-hour counts* |
| `ev` | [The car](../car.md). *Left out: no car* |

If a field is wrong, or is neither in the request nor among your sources, the action fails with a message that names it. If no plan can be made, as when an entity is unavailable, the action does not fail: `status` is then `error`, and `message` says why.

The sensors are updated before the action returns. The response is optional and has the whole plan:

| Field | Meaning |
|---|---|
| `status`, `message` | `optimal`, `feasible` or `error`, as for [the sensor](sensors.md), and what there is to say about it |
| `total_cost` | The cost of the plan, with wear |
| `baseline_cost` | The same with a battery that rests all the time |
| `savings` | The difference between them, corrected for the battery level at the end |
| `solve_ms` | How long the calculation took |
| `reserve_shortfall`, `soc_final_shortfall` | How far below the reserve the plan goes at most, and how far below `soc_final` it ends, from 0 to 1 |
| `ev_mode`, `ev_energy_wh`, `ev_sun_wh`, `ev_cost`, `ev_shortfall_wh`, `ev_waiting_wh`, `ev_skipped_wh` | About [the car](../car.md). `null` without `ev` |
| `schedule` | For each quarter-hour: `start`, `battery_w`, `grid_w`, `soc` at its end, `cost`, `ev_w` and `ev_limit_w` |
| `sources` | Only when there is a problem with [an entity](unavailable-entities.md) |
| `unknown_fields` | Only when something is read from your entities and the request has fields that WattPlan does not know. They are not used |

`battery_w` is positive when discharging, and `grid_w` when you buy.

<!-- {% endraw %} -->

---
title: Options
parent: Reference
nav_order: 6
---
<!-- {% raw %} -->

# Options

Select the gear on the integration's page to change the options. WattPlan reloads by itself. After a change of anything but **Plan by itself**, the status is `waiting` until there is a new plan.

Besides [When to plan](when-it-plans.md), [Sources](prices-and-forecasts.md) and [Learn the load](learned-load.md), the form has these numbers. The defaults are only examples, so set the first ones to fit your home.

| Battery and grid | Default | Meaning |
|---|---|---|
| Battery capacity | 22560 Wh | Usable energy in a full battery |
| Charge efficiency | 0.95 | Above 0, at most 1. With 0.95, 5 % is lost when charging |
| Discharge efficiency | 0.95 | The same when discharging |
| Highest discharge power | 13684 W | Before losses: at 0.95, this gives 13000 W to the house |
| Highest battery level | 1 | From 0 to 1, where 1 is full |
| Highest power from the grid | 13000 W | The most the house may take |
| Highest power to the grid | 13000 W | The most the house may send |
| Inverter limit | 13000 W | Highest power through the inverter, in both directions |

| Car | Default | Meaning |
|---|---|---|
| Highest car power | 11000 W | 16 A on three phases |
| Lowest car power | 4140 W | 6 A on three phases. The car cannot charge with less |
| Margin to keep the car charging | 0.05 per kWh | A car that already charges goes on if now costs at most this much more than later. 0 turns it off |

| Advanced | Default | Meaning |
|---|---|---|
| Battery wear | 0.2 per kWh | Cost for each discharged kWh |
| Lowest battery power | 500 W | The battery rests or runs at least at this power. Lowered by itself for a small solar surplus, a small load or a low power limit. 0 turns it off |
| Cost of changing power | 0 per kW | Cost of each change between two quarter-hours. Higher gives fewer switches between running and resting. 0 turns it off |
| Cost below the reserve | 0.1 per kWh and hour | For what is missing when the plan starts below the lowest level. Higher refills the battery sooner |
| Solver gap (relative) | 0.0001 | How far from the best plan the solver may stop, as a share of the cost |
| Solver gap (absolute) | 0.001 | The same, in your currency |
| Solver time limit | 20 s | After this, the best plan so far is used and marked as `feasible` |

Only the wear is a part of the shown costs. The other costs help to choose between plans.

## Currency

Any currency works, as long as every price uses the same one. Nothing is converted. The unit of `sensor.wattplan_cost` is the currency in Home Assistant's own settings. **If you change the currency there, reload WattPlan** from the menu on the integration's page, or the sensor keeps the old unit and your prices are refused.

The defaults for **Battery wear**, **Margin to keep the car charging** and **Cost below the reserve** suit SEK. With EUR, set them to about a tenth, or the battery will hardly be used.

<!-- {% endraw %} -->

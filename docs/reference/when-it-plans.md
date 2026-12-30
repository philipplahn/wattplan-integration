---
title: When WattPlan plans
parent: Reference
nav_order: 4
---
<!-- {% raw %} -->

# When WattPlan plans

With **Plan by itself** on, under **When to plan** in the form, WattPlan makes a new plan 10 seconds into every quarter-hour, and between them when something that matters has changed. There is at least a minute between two plans, and nothing is started in the last minute of a quarter-hour. The attribute `reason` of `sensor.wattplan_status` says why the last plan was made:

| Reason | When |
|---|---|
| `start` | Home Assistant has started, or you have changed the options |
| `quarter_hour` | A new quarter-hour has begun |
| `prices` | A price has changed by more than 0.001 per kWh, or there are prices for more or less time than before |
| `forecast` | The load and solar forecasts for the next 24 hours have changed by more than 5 % of the battery's capacity |
| `reserve` | The reserve has changed |
| `battery_level` | The battery level is more than 5 percentage points from the plan |
| `entity_back` | An entity that was missing in the last plan is back |
| `action` | `wattplan.plan` was called |

To get a new plan at once, call the action `wattplan.plan` without a request. The only thing that you can send with it is [the car](../car.md#tell-wattplan-about-the-car).

To decide yourself when to plan, turn **Plan by itself** off, and see [Send your own data](own-data.md).

<!-- {% endraw %} -->

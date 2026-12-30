# Changelog

## 0.9.3

- Solar forecasts from Home Assistant's own Forecast.Solar work. Choose one of its sensors under **Solar forecast**.
- A solar forecast that is not ready after a start no longer stops the plan. After 5 minutes, WattPlan plans without it and says so in the attribute `sources`, and makes a new plan when the forecast comes. This applies to all solar forecasts. An entity that does not exist, or has no forecast that WattPlan can read, is still an error.

## 0.9.2

- The learned load forecast follows recent habits better, hour by hour, for example during a week when the house is quieter in the daytime. How the load follows the temperature is still learned from the whole year.

## 0.9.1

- WattPlan can use the highest charge and discharge power that your inverter reports right now. Choose the entities under **Sources** in the options: **Highest charge power now** and **Highest discharge power now**. Both are optional, and nothing changes until you choose one. The charge power is used for the next half-hour of the plan and the discharge power for the next 2 hours. After that, and when an entity cannot be used or no plan is possible with what it says, the fixed numbers apply as before.
- Two new optional fields in a request: `charge_power_max_forecast` and `discharge_power_max_forecast`, with one power per quarter-hour.

## 0.9.0

- WattPlan can plan by itself: every quarter-hour, and when the prices, the forecasts, the reserve or the battery level change. No automation is then needed to make the plan, only to act on it. WattPlan still controls nothing. Turn on **Plan by itself** under **When to plan** in the options. After an update it is off, and everything works as before.
- With **Plan by itself** on, `wattplan.plan` can be called with only `ev` or without a request. The car must be sent at least every 15 minutes, and as `ev: null` when it is unplugged. Other fields are refused.
- `sensor.wattplan_status` has the attribute `reason` with why the plan was made, when WattPlan plans by itself.
- After a start, WattPlan then waits up to 5 minutes for entities that are not ready.
- A plan that is made in the middle of a quarter-hour from your entities only counts what is left of it. In a full request, the new field `planned_at` does the same. Without it, the answer is the same as before.
- The README is shorter, and shows how to get started. All details are in the new `DOCS.md`, with everything about the car, which was only in the app's documents before.
- The diagnostics have the last 20 plans, and the solar sensors and car chargers that count as replaced.
- Fixed: if Home Assistant cancelled the setup of WattPlan just when it was finishing, a timer for `sensor.wattplan_load_forecast` could go on until the next restart.

## 0.8.0

- WattPlan can learn how your house uses electricity from Home Assistant's statistics and the weather forecast, and make its own load forecast. Choose the sensors under **Learn the load** in the options. Everything there is optional. A load forecast in the request or from an entity under **Sources** is always used first.
- New sensor when you have chosen sensors to learn from: `sensor.wattplan_load_forecast`, with the method, how many days it is made from, and how wrong it has been.
- The diagnostics have the learned load.
- When a request is completed from your entities, fields that WattPlan does not know are named in `unknown_fields` in the answer, and once in the log. The plan is still made.
- Fixed: in the hour that comes twice when winter time starts, a plan without `start` could begin an hour too early, and an old battery level could be used for longer than 10 minutes.
- Fixed: a gap in a solar forecast from Solcast or Open-Meteo was filled with the value before it. Now the missing time counts as no sun.
- Fixed: when the options, or Home Assistant's currency or time zone, were changed, the old plan was still shown. Now `status` is `waiting` until there is a new plan. It is also `waiting` once after the update to this version.
- The README says when the car's charger needs load balancing of its own.

## 0.7.0

- WattPlan can read prices, forecasts, the battery level and the reserve from entities that you choose under **Sources** in the options. `wattplan.plan` can then be called without any data. Everything is optional, and an automation that sends a full request works as before.
- `request` may have only some of the fields. They always win over the entities.
- When an entity is unavailable, WattPlan goes on with its last value for a limited time. The new attribute `sources` of `sensor.wattplan_status` says which entity it is, and how old the data is.
- The diagnostics have the entities you chose, and the request that was built from them.

## 0.6.0

- The first version of the integration. It makes the same plans as the WattPlan app with the same version, and shows them as the same six sensors, without HTTP and MQTT.
- The actions `wattplan.plan` and `wattplan.evaluate`. `/ev/compare` is only in the app.
- The last plan is kept over a restart of Home Assistant.

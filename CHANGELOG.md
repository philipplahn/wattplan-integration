# Changelog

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

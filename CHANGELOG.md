# Changelog

## 0.7.0

- WattPlan can read prices, forecasts, the battery level and the reserve from entities that you choose under **Sources** in the options. `wattplan.plan` can then be called without any data. Everything is optional, and an automation that sends a full request works as before.
- `request` may have only some of the fields. They always win over the entities.
- When an entity is unavailable, WattPlan goes on with its last value for a limited time. The new attribute `sources` of `sensor.wattplan_status` says which entity it is, and how old the data is.
- The diagnostics have the entities you chose, and the request that was built from them.

## 0.6.0

- The first version of the integration. It makes the same plans as the WattPlan app with the same version, and shows them as the same six sensors, without HTTP and MQTT.
- The actions `wattplan.plan` and `wattplan.evaluate`. `/ev/compare` is only in the app.
- The last plan is kept over a restart of Home Assistant.

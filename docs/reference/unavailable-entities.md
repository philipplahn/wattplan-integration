---
title: When an entity is unavailable
parent: Reference
nav_order: 2
---
<!-- {% raw %} -->

# When an entity is unavailable

WattPlan goes on with the last value that it could read, and says so. How long depends on what it is:

| Source | For how long |
|---|---|
| Prices | As long as they reach |
| Load and solar forecast | 6 hours. After that there is no plan without a load forecast, but the solar production counts as 0 |
| Battery level and reserve | 10 minutes. After that there is no plan |
| Solar correction | No limit. If there never was a value, the forecast is used as it is |
| Highest charge and discharge power now | 10 minutes. After that, or if there never was a value, the fixed number is used. This never stops or delays a plan |

The time counts from when the entity could last be read. That it has said the same for a long time does not matter. An entity with the wrong unit or attribute counts as unavailable.

After a restart WattPlan remembers no values. With **Plan by itself**, it waits up to 5 minutes for your entities. Otherwise the status can be `error` until all of them are ready.

If a solar forecast is still not ready 5 minutes after the start, the plan is made without it, and `sources` says so. The sun counts as 0, or as what your other solar forecasts say. This also applies with **Plan by itself** off. When the forecast comes, it is used again. An entity that does not exist, or that has no forecast that WattPlan can read, is still an error.

`sensor.wattplan_status` has the attribute `sources` only when something is wrong. It names the entity, the problem, and how old the data in use is:

```json
{"solar": {"entity_id": "sensor.x", "problem": "unavailable", "using_data_from": "2026-12-29T04:30:00+01:00"}}
```

<!-- {% endraw %} -->

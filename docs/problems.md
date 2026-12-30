---
title: When something is wrong
nav_order: 6
---
<!-- {% raw %} -->

# When something is wrong

Look at `message` in `sensor.wattplan_status` first. Then select **Download diagnostics** in the menu on the integration's page. The file has your options with the entity IDs you chose, the last request as it was built from them, the last answer, the last error, the time and reason of the last 20 plans, and the learned load with the weather forecast that it used. Under `replaced` it says which solar sensors and car chargers have ended and count as 0, because another one came after them.

That is your own data, such as how much electricity you use and when. It only leaves Home Assistant when you download it, so think before you share it.

## The most common messages

`X` is the name of an entity.

| `message` | What to do |
|---|---|
| `No plan since WattPlan started` | With **Plan by itself** on, wait a minute. With it off, something must [call `wattplan.plan`](reference/own-data.md) |
| `Waiting until everything is ready` | Nothing, for up to 5 minutes after a start. The rest of the message says what it waits for |
| `X is unavailable`, `X is unknown` | Look at the integration that the entity comes from. WattPlan [goes on with the last value](reference/unavailable-entities.md) for a while |
| `X does not exist` | The entity has another name, or is gone. Choose it again in the options |
| `its last value from ... is too old` | The entity has been unavailable for too long. A battery level or a reserve can only be 10 minutes old |
| `its unit is ..., not ...` | Give the sensor a unit that WattPlan knows. Prices must have the currency in Home Assistant's own settings, such as `SEK/kWh` |
| `it has none of the attributes plan, ...` | The entity has no list of prices or powers for the time ahead. Choose another one, or [make a template sensor](examples.md) |
| `its integration gives no solar forecast that can be used right now` | The integration, such as Forecast.Solar, does not work right now. Look at it under **Settings > Devices & services**. 5 minutes after a start, the plan is made [without it](reference/unavailable-entities.md) |
| `X has no value from ..., and the plan needs at least 8 quarter-hours` | The list ends too soon. Prices for tomorrow are usually published in the early afternoon, so look for why there are none |
| `The house is still being learned` | WattPlan needs [2 days of history](reference/learned-load.md). Until then, use a load forecast of your own |
| `The house cannot be learned` | The message names the sensor and the problem with it |
| `The load needs more than max_import_w` | **Highest power from the grid** is lower than what the house needs. Check it, and the load forecast |
| `The solar surplus is more than max_export_w`, `The solar production is more than inverter_max_w` | The same for **Highest power to the grid** and **Inverter limit** |
| `The reserve is higher than soc_max` | **Highest battery level** must be above the reserve |
| `below the reserve` | Nothing. The battery starts below the reserve, or cannot reach it in time |
| `No plan found within` | The computer is too slow, or is busy with something else. Raise **Solver time limit** |
| `No new plan for 40 minutes` | Something has stopped the plans. The Home Assistant log may say what |

## The plan looks strange

- **The battery is hardly used.** Look at **Battery wear** and the other costs, which [suit SEK](reference/options.md#currency). The difference between the highest and the lowest price must be more than the losses and the wear.
- **It does not charge from the sun.** Open the solar sensor under **Developer tools > States**, and look at `sources` in `sensor.wattplan_status`. A forecast that is missing after a start [counts as 0](reference/unavailable-entities.md).
- **The plan ends at midnight.** There are no prices for tomorrow yet.
- **The battery does not do what the plan says.** WattPlan controls nothing. Look at your own automation, and its **Traces**.

<!-- {% endraw %} -->

---
title: Let WattPlan learn the load
parent: Reference
nav_order: 3
---
<!-- {% raw %} -->

# Let WattPlan learn the load

WattPlan can make the load forecast itself. It learns how your house uses electricity from the statistics that Home Assistant already has, and follows the weather forecast. Choose the sensors under **Learn the load** in the form:

| Field | What it needs |
|---|---|
| Total load of the house | The grid, solar and battery sensors are then not used. If this sensor is new, and those for the grid go back much longer, choose the grid, solar and battery instead, so that WattPlan can learn from the longer history |
| Power from the grid, power to the grid | Both, if you do not choose a sensor for the total load. They are never negative: one sensor that is negative when you sell cannot be used for them |
| Solar power, battery power | If you have solar panels or a battery. For the battery, also say if the power is positive when charging or discharging |
| Car chargers | One or more. Left out of the house's load, because the car is planned separately. Keep everything else in the load, such as a sauna or a hot tub, since nothing else plans it |
| Outdoor temperature, weather | Both are needed to follow the weather. The weather entity must have an hourly forecast |

- All but the weather must be sensors with **long-term statistics**, which means that they have a `state_class`. They must measure power in W or kW, not energy in kWh. The form names a sensor that cannot be used.
- **Measure solar and battery power on the AC side.** Otherwise the inverter's losses end up in the load of the house. A sensor for the total load avoids this. What the inverter itself uses at rest does belong in the load: if an AC sensor for the battery shows a small negative power at rest, that use is hidden when it is added to the grid power.
- If you have replaced a solar sensor or a charger, choose both the old and the new one.

A load forecast that you [send yourself](own-data.md), or from an entity under **Sources**, is always used before the learned one.

| History | Forecast |
|---|---|
| Under 2 days | None. The message says that the house is still being learned |
| Under 14 days, or no outdoor temperature or weather | The average of each hour over the last 7 days |
| 14 days or more | Learned, from up to 400 days |

What is learned follows recent habits for each hour of the day, mostly those of the last weeks, and the level of the last three days. How the load follows the temperature is learned from the whole history.

A new forecast is made every hour. Once a day, WattPlan compares what it has learned with the 7-day average, and uses the average while that is clearly better. `sensor.wattplan_load_forecast` shows how wrong both of them have been.

**What is not tested:** the model is tested on one house, with a ground-source heat pump, during one autumn, and with the measured temperature instead of a weather forecast. Summer, air conditioning, direct electric heating and district heating are not tested. A better load forecast does not have to give lower costs.

<!-- {% endraw %} -->

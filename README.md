# WattPlan for Home Assistant

WattPlan calculates the cheapest charge and discharge schedule for a home battery, quarter-hour by quarter-hour, from the electricity prices and your forecasts of load and solar production. It can also work out when an electric car should charge.

**WattPlan never controls anything.** It shows a plan as sensors, and your own automations decide what to do with it.

This is the integration. It makes the same plans as [the app](https://github.com/philipplahn/wattplan-app), but needs neither HTTP nor MQTT. You only need one of them.

## A hobby project

WattPlan is a hobby project, free for anyone to use, change and share under the MIT licence. It comes with no warranty and no promise of support or updates, and the repository may be removed at any time. If you depend on it, keep your own copy.

WattPlan only suggests a plan and never controls anything. What you do with the plan, and how your battery or charger is controlled, is your own responsibility.

## Install

You need Home Assistant 2026.12 or later.

1. In HACS, open the top-right menu, select **Custom repositories**, and add `https://github.com/philipplahn/wattplan-integration` with the type **Integration**. Then download **WattPlan**. Without HACS, copy the folder `custom_components/wattplan` to the folder `custom_components` next to your `configuration.yaml`.
2. Restart Home Assistant.
3. Go to **Settings > Devices & services > Add integration** and select **WattPlan**.
4. Fill in your battery and your grid connection. The default values are only examples.

**Restart Home Assistant after every update too.** Until then, the old version keeps running. The last plan is still there after the restart, except after the update to 0.8.0.

To try it next to the app, give it another name in the form, such as "WattPlan test". Its sensors are then called `sensor.wattplan_test_battery_power` and so on.

## Choose your entities

WattPlan can read what it needs from entities that you choose under **Sources** in the form. Everything there is optional: what you leave out, your automation must send itself.

| Source | What it needs |
|---|---|
| Buy price, sell price | A price for each time, per kWh or MWh. The unit must use the currency in Home Assistant's own settings, such as `SEK/kWh` or `EUR/MWh`. `kr/kWh` and `öre/kWh` are refused |
| Load forecast | The power that the house will use at each time, without the car, in `W` or `kW`. Leave it empty to [let WattPlan learn the load](#let-wattplan-learn-the-load) |
| Solar forecast | One or more forecasts, which are added together: two roofs, or today and tomorrow. Leave it empty if you have no solar panels |
| Solar correction | A number from 0 to 10 that the solar forecast is multiplied by |
| Battery level | The level now, in `%` |
| Reserve | The lowest level during the plan and at its end, in `%`. An entity, or a fixed number |
| Highest charge power | A fixed number in W |

The prices and forecasts are read from an attribute of the entity:

- `plan`: a list of `{start, value}`. Use this in your own template sensors.
- `detailedForecast`, from Solcast.
- `wh_period_15m`, from Open-Meteo Solar Forecast 0.1.33 or later.

The times must have a time zone. A value applies until the next one starts, so quarter-hours, half-hours and hours all work. The plan ends where the first of the prices and the load ends, at most 36 hours ahead.

A template sensor for the buy price can look like this. Here `sensor.my_prices` has the attribute `prices`, a list with `start` and `price`, and 25 % tax and a grid fee of 0.80 are added:

```yaml
template:
  - sensor:
      - name: Buy price
        unit_of_measurement: SEK/kWh
        state: "{{ (states('sensor.my_prices') | float * 1.25 + 0.80) | round(4) }}"
        availability: "{{ has_value('sensor.my_prices') }}"
        attributes:
          plan: >
            {% set found = namespace(rows=[]) %}
            {% for row in state_attr('sensor.my_prices', 'prices') or [] %}
              {% set value = (row.price * 1.25 + 0.80) | round(4) %}
              {% set found.rows = found.rows + [{'start': row.start | string, 'value': value}] %}
            {% endfor %}
            {{ found.rows }}
```

### When an entity is unavailable

WattPlan goes on with the last value that it could read, and says so. How long depends on what it is:

| Source | For how long |
|---|---|
| Prices | As long as they reach |
| Load and solar forecast | 6 hours. After that there is no plan without a load forecast, but the solar production counts as 0 |
| Battery level and reserve | 10 minutes. After that there is no plan |
| Solar correction | No limit. If there never was a value, the forecast is used as it is |

The time counts from when the entity could last be read. That it has said the same for a long time does not matter. An entity with the wrong unit or attribute counts as unavailable. After a restart WattPlan remembers no values, so the status can be `error` until all your entities are ready.

`sensor.wattplan_status` has the attribute `sources` only when something is wrong. It names the entity, the problem, and how old the data in use is:

```json
{"solar": {"entity_id": "sensor.x", "problem": "unavailable", "using_data_from": "2026-12-29T04:30:00+01:00"}}
```

## Let WattPlan learn the load

WattPlan can make the load forecast itself. It learns how your house uses electricity from the statistics that Home Assistant already has, and follows the weather forecast. Choose the sensors under **Learn the load** in the form:

| Field | What it needs |
|---|---|
| Total load of the house | The grid, solar and battery sensors are then not used. If this sensor is new, and those for the grid go back much longer, choose the grid, solar and battery instead, so that WattPlan can learn from the longer history |
| Power from the grid, power to the grid | Both, if you do not choose a sensor for the total load. They are never negative: one sensor that is negative when you sell cannot be used for them |
| Solar power, battery power | If you have solar panels or a battery. For the battery, also say if the power is positive when charging or discharging |
| Car chargers | One or more. Left out of the house's load, because the car is planned separately. Keep everything else in the load, such as a sauna or a hot tub, since nothing else plans it |
| Outdoor temperature, weather | Both are needed to follow the weather. The weather entity must have an hourly forecast |

- All but the weather must be sensors with **long-term statistics**, which means that they have a `state_class`. They must measure power in W or kW, not energy in kWh. The form names a sensor that cannot be used.
- **Measure solar and battery power on the AC side.** Otherwise the inverter's losses end up in the load of the house. A sensor for the total load avoids this.
- If you have replaced a solar sensor or a charger, choose both the old and the new one.

A load forecast in the request, or from an entity under **Sources**, is always used before the learned one.

| History | Forecast |
|---|---|
| Under 2 days | None. The message says that the house is still being learned |
| Under 14 days, or no outdoor temperature or weather | The average of each hour over the last 7 days |
| 14 days or more | Learned, from up to 400 days |

Once a day, WattPlan compares what it has learned with the 7-day average, and uses the average while that is clearly better. `sensor.wattplan_load_forecast` shows how wrong both of them have been.

**What is not tested:** the model is tested on one house, with a ground-source heat pump, during one autumn, and with the measured temperature instead of a weather forecast. Summer, air conditioning, direct electric heating and district heating are not tested. A better load forecast does not have to give lower costs.

## Make a plan

WattPlan makes a plan when an automation calls the action `wattplan.plan`. Do that every 15 minutes:

```yaml
triggers:
  - trigger: time_pattern
    minutes: "/15"
    seconds: 20
actions:
  - action: wattplan.plan
```

You can also send some or all of the data yourself. **What you send always wins over the entities.** With everything in the request, no entity is read:

```yaml
- action: wattplan.plan
  data:
    request: "{{ my_data }}"
  response_variable: wattplan_answer
```

`request` is an object with any of these fields:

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

- Every list has `prediction_horizon` values (8 to 144), one per quarter-hour. The first one is for the quarter-hour we are in now. Leave out `prediction_horizon` to let the prices and the load decide how long the plan is.
- Powers are in W, prices in your currency per kWh and battery levels from 0 to 1.
- `load_cost_forecast` is what you pay with everything included, and `prod_price_forecast` is what you get for what you sell.
- `soc_final` is the lowest battery level at the end of the plan.
- `battery_discharge_availability` is 0 where the battery must not discharge, otherwise 1. Leave it out if the battery may always discharge.

If you have an electric car, add the object `ev`. It is the same as in the app, see [The car](https://github.com/philipplahn/wattplan-app/blob/main/wattplan/DOCS.md#the-car).

**With `"power_adjustable": false`, which is the default, the charger needs load balancing of its own.** The plan keeps the whole house below `Highest power from the grid` and may then count on less than the car's full power. WattPlan cannot tell the charger that, so it charges at full power unless something else holds it back, and the main fuse can blow.

The sensors are updated before the action returns. The response is optional and has the whole plan. If a field is wrong, or is neither in the request nor among your sources, the action fails with a message that names it. If no plan can be made, as when an entity is unavailable, the action does not fail: `status` is then `error`, and `message` says why.

### What would another schedule cost?

`wattplan.evaluate` prices a schedule of your own with the same rules. It takes the same `request`, and `battery_w`: a list of battery powers in W, positive when discharging. What is not in the request is read from your entities here too. It never changes the sensors.

## Read the result

| Sensor | Shows |
|---|---|
| `sensor.wattplan_battery_power` | Planned battery power now, in W. Positive when discharging |
| `sensor.wattplan_grid_power` | Planned grid power now, in W. Positive when you buy |
| `sensor.wattplan_soc` | Planned battery level at the end of this quarter-hour, in % |
| `sensor.wattplan_cost` | Cost of the whole plan, in your currency |
| `sensor.wattplan_ev_power` | Planned car power now, in W |
| `sensor.wattplan_load_forecast` | The learned load now, in W. Only there if you have chosen sensors to learn from |
| `sensor.wattplan_status` | How the last plan went |

The sensors move to the next quarter-hour by themselves. Most have the whole plan in the attribute `plan`, which is not saved in the history.

`sensor.wattplan_load_forecast` has one value per hour in `plan`, and these attributes too. It is unavailable when there is no forecast, or when the last one is more than 6 hours old.

| Attribute | Shows |
|---|---|
| `method` | `learned` or `average` |
| `days_used` | How many days of history the forecast is made from |
| `made_at` | When the forecast was made |
| `error_percent` | How wrong the learned forecast of the total energy has been over the last 14 days |
| `average_error_percent` | The same for the 7-day average. Neither has a value until there are enough days to compare |

| Status | Meaning |
|---|---|
| `waiting` | No plan yet |
| `optimal`, `feasible` | From the last plan. `feasible` means that time ran out before the plan was proven to be the cheapest |
| `error` | The last calculation failed. The other sensors still show the last good plan |
| `stale` | No good plan for 40 minutes, or the plan has run out. The other sensors are unavailable |

`status` changes last, so an automation that starts with it can read the other sensors at once. [The app's page](https://github.com/philipplahn/wattplan-app#act-on-it) has examples of automations for a battery and a car. They work here too.

**Unavailable means that WattPlan does not know.** Let the battery run by itself then, and let the car charge.

## Options

Select the gear on the integration's page to change the options. WattPlan reloads by itself. After a change, the status is `waiting` until there is a new plan.

Any currency works, as long as every price uses the same one. Nothing is converted. The unit of `sensor.wattplan_cost` is the currency in Home Assistant's own settings. **If you change the currency there, reload WattPlan** from the menu on the integration's page, or the sensor keeps the old unit and your prices are refused.

The defaults for `Battery wear`, `Margin to keep the car charging` and `Cost below the reserve` suit SEK. With EUR, set them to about a tenth, or the battery will hardly be used.

## When something is wrong

Select **Download diagnostics** in the menu on the integration's page. The file has your options with the entity IDs you chose, the last request as it was built from them, the last answer, the last error, and the learned load with the weather forecast that it used. That is your own data, such as how much electricity you use and when. It only leaves Home Assistant when you download it, so think before you share it.

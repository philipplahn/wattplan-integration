# WattPlan: the reference

Start with the [README](README.md). This page has the details:

- [Prices and forecasts](#prices-and-forecasts)
- [When an entity is unavailable](#when-an-entity-is-unavailable)
- [Let WattPlan learn the load](#let-wattplan-learn-the-load)
- [When WattPlan plans](#when-wattplan-plans)
- [The car](#the-car)
- [Send your own data](#send-your-own-data)
- [What would another schedule cost?](#what-would-another-schedule-cost)
- [Sensors](#sensors)
- [Options](#options)
- [Updates](#updates)
- [When something is wrong](#when-something-is-wrong)

## Prices and forecasts

These are the fields under **Sources** in the form. With [Plan by itself](#when-wattplan-plans) on, all are needed except the two for the sun and the two for the power right now, and the load can be learned instead. With it off, everything is optional: what you leave out, your automation must send itself.

| Source | What it needs |
|---|---|
| Buy price, sell price | A price for each time, per kWh or MWh. The unit must use the currency in Home Assistant's own settings, such as `SEK/kWh` or `EUR/MWh`. `kr/kWh` and `öre/kWh` are refused |
| Load forecast | The power that the house will use at each time, without the car, in `W` or `kW`. Leave it empty to [let WattPlan learn the load](#let-wattplan-learn-the-load) |
| Solar forecast | One or more forecasts, which are added together: two roofs, or today and tomorrow. Leave it empty if you have no solar panels |
| Solar correction | A number from 0 to 10 that the solar forecast is multiplied by |
| Battery level | The level now, in `%` |
| Reserve | The lowest level during the plan and at its end, in `%`. An entity, or a number under **Fixed reserve** |
| Highest charge power | A fixed number in W |
| Highest charge power now, highest discharge power now | What the inverter says that the battery can take or give right now, in `W` or `kW`. Both are optional, see below |

The prices and forecasts are read from an attribute of the entity:

- `plan`: a list of `{start, value}`, in the unit of the entity. Use this in your own template sensors, as in [the README's example](README.md#get-started).
- `detailedForecast`, from Solcast.
- `wh_period_15m`, from Open-Meteo Solar Forecast 0.1.33 or later.

The times must have a time zone. A value applies until the next one starts, so quarter-hours, half-hours and hours all work. The plan ends where the first of the prices and the load ends, at most 36 hours ahead. It needs at least 2 hours.

### The power right now

A cold or nearly full battery can take less than usual. If your inverter reports the highest power right now, WattPlan can use it for the first part of the plan:

| Power | Used for |
|---|---|
| Charge | The quarter-hours that begin less than 30 minutes after the plan is made, and the one that has begun |
| Discharge | The same, but less than 2 hours |

- After that, the fixed numbers apply: **Highest charge power**, and **Highest discharge power** under **Battery and grid**. What an inverter reports now says little about later.
- The discharge power is before losses, like the fixed number.
- The power can be higher than the fixed number. The limits for the inverter and the grid still apply.
- A power below 5 % of the fixed number is not used. Many inverters say 0 when the battery is full, empty or resting, and it would then never start.
- If no plan is possible with the power right now, such as with much sun, a low export limit and a nearly full battery, WattPlan makes the plan with the fixed numbers instead. `message` in `sensor.wattplan_status` then says so, and why. Limits that you send yourself are never replaced: the answer is then an error.
- A new value does not give a new plan. The next plan uses it.

## When an entity is unavailable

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
- **Measure solar and battery power on the AC side.** Otherwise the inverter's losses end up in the load of the house. A sensor for the total load avoids this. What the inverter itself uses at rest does belong in the load: if an AC sensor for the battery shows a small negative power at rest, that use is hidden when it is added to the grid power.
- If you have replaced a solar sensor or a charger, choose both the old and the new one.

A load forecast that you send, or from an entity under **Sources**, is always used before the learned one.

| History | Forecast |
|---|---|
| Under 2 days | None. The message says that the house is still being learned |
| Under 14 days, or no outdoor temperature or weather | The average of each hour over the last 7 days |
| 14 days or more | Learned, from up to 400 days |

What is learned follows recent habits for each hour of the day, mostly those of the last weeks, and the level of the last three days. How the load follows the temperature is learned from the whole history.

A new forecast is made every hour. Once a day, WattPlan compares what it has learned with the 7-day average, and uses the average while that is clearly better. `sensor.wattplan_load_forecast` shows how wrong both of them have been.

**What is not tested:** the model is tested on one house, with a ground-source heat pump, during one autumn, and with the measured temperature instead of a weather forecast. Summer, air conditioning, direct electric heating and district heating are not tested. A better load forecast does not have to give lower costs.

## When WattPlan plans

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

To get a new plan at once, call the action `wattplan.plan` without a request. The only thing that you can send with it is the car, see below.

To decide yourself when to plan, turn **Plan by itself** off, and see [Send your own data](#send-your-own-data).

## The car

WattPlan never starts or stops the car. It only says when the car should charge. Two automations of your own do the rest: one tells WattPlan about the car, and one controls the charger.

### Tell WattPlan about the car

Call `wattplan.plan` with only `ev` in the request:

- **Call at least every 15 minutes**, about 20 seconds after each quarter-hour, and when something changes for the car. WattPlan uses the last `ev` in its own plans for at most 20 minutes, or until `ready_by`. Around a new quarter-hour it waits up to 40 seconds for your call. A single call is not enough: later plans are then made without the car.
- **Work out the energies again for every call.** WattPlan knows nothing about the car's battery level or target level.
- **Send `ev: null` when the car is unplugged.** WattPlan cannot know it otherwise.

After 20 minutes without a call, or when `ready_by` has passed, the plans are made without the car, and the attribute `sources` says so under `car`.

This automation does all of that, for a car with a battery of 60 kWh that must be ready at 07:00. A tenth is added for losses when charging. With no car connected, it only calls once, when the car is unplugged. Otherwise every call would make a plan that is not needed:

```yaml
alias: Tell WattPlan about the car
mode: queued
triggers:
  - trigger: time_pattern
    minutes: "/15"
    seconds: 20
  - trigger: state
    entity_id: binary_sensor.my_car_connected
    to: null
    id: connected
  - trigger: state
    entity_id:
      - binary_sensor.my_car_charging
      - input_number.my_car_target
    to: null
conditions:
  - condition: or
    conditions:
      - condition: state
        entity_id: binary_sensor.my_car_connected
        state: "on"
      - condition: trigger
        id: connected
actions:
  - action: wattplan.plan
    data:
      request: >
        {% if is_state('binary_sensor.my_car_connected', 'on') %}
          {% set missing = states('input_number.my_car_target') | float
             - states('sensor.my_car_level') | float %}
          {% set ready = today_at('07:00') %}
          {% if ready <= now() %}{% set ready = ready + timedelta(days=1) %}{% endif %}
          {{ {'ev': {
            'mode': 'planned',
            'charging_now': is_state('binary_sensor.my_car_charging', 'on'),
            'energy_needed_wh': ([missing, 0] | max / 100 * 60000 * 1.1) | round,
            'ready_by': ready.isoformat()
          }} }}
        {% else %}
          {{ {'ev': none} }}
        {% endif %}
```

With **Plan by itself** off, `ev` is only used in the plan that you send it for. Then add it to your own automation, and leave it out when no car is connected.

**With `ev`, the load must be the house without the car**, and `battery_discharge_availability` must not be 0 because of the car. WattPlan adds both. If the car is in the load forecast too, it is counted twice. The answer has the car in `grid_w` and `cost`, and by itself in `ev_w`.

In every quarter-hour when the car charges, the home battery does not discharge. Send `"battery_may_supply": true` to allow it.

### `external`: something else decides

Use this when the charger, the car or your electricity supplier decides when to charge. WattPlan plans the battery around what the car does now, and does not guess what it will do later. `ev` is then:

```json
{"mode": "external", "charging_now": true, "power_now_w": 7000}
```

A car that charges is expected to go on for this quarter-hour and the next three. Call again when the car starts or stops, and when the power has settled: with 0 W, the car counts as not charging.

### `planned`: WattPlan decides when

| Field | Meaning |
|---|---|
| `charging_now` | `true` if the car charges now. Needed in both modes |
| `energy_needed_wh` | What the car must have got by `ready_by`, whatever it costs. Charged when it is cheapest |
| `energy_now_wh` | The part of `energy_needed_wh` to charge at once, whatever it costs. Default 0 |
| `energy_extra_wh` | More on top of that, only when it is cheap enough. Default 0 |
| `extra_price_limit` | Highest price per kWh for the extra energy. Needed when there is any |
| `ready_by` | When the car must be ready, with a time zone offset |
| `extra_ready_by` | When the extra energy must be done, if that is later than `ready_by`. Default: the same as `ready_by` |
| `power_adjustable` | `true` when your automation can set the charge power. Default `false` |

- Energies are in Wh, measured at the charger. When all are 0, the car is done.
- Solar surplus costs what it could have been sold for.
- If `ready_by` is after the last known price, only what cannot wait is planned. The rest is `ev_waiting_wh`, and extra energy always waits.
- If there is too little time, every possible quarter-hour is used and `ev_shortfall_wh` is what is missing. Extra energy that was too expensive or did not fit is `ev_skipped_wh`.

**With `"power_adjustable": false`, which is the default, the charger needs load balancing of its own.** The plan keeps the whole house below **Highest power from the grid** and may then count on less than the car's full power. WattPlan cannot tell the charger that, so it charges at full power unless something else holds it back, and the main fuse can blow.

### Wait for tomorrow

With `extra_ready_by`, the extra energy may wait past `ready_by`, for tomorrow's sun or cheap hours. The needed energy is still done by `ready_by`.

**Send `extra_ready_by` only when you know that the car stays connected until then**, for example when it stays at home tomorrow. WattPlan does not guess. If the car leaves earlier, it leaves without the energy that was planned for later. Hours without a known price are not used.

### Follow the sun

With `"power_adjustable": true`, WattPlan may plan a lower charge power when that means less bought energy: as much as the solar surplus, but never below the option **Lowest car power**. When that is not enough before `ready_by`, it uses more power. `energy_now_wh` is always charged at full power.

This is cheaper on average, but not every day. At a lower power the car charges for longer. Meanwhile the home battery gets less of the sun and does not discharge, and some days that costs more than the car saves.

Each quarter-hour in the answer has two powers:

- `ev_w` is the **average** power in the quarter-hour. It can be low because the car only needs a part of it.
- `ev_limit_w` is the **charge power to set**. `null` means that WattPlan sets no limit, so charge at full power. It never means 0.

`ev_sun_wh` is how much of the car's energy comes from solar surplus.

### Control the charger

`sensor.wattplan_ev_power` is the car's planned power now, in W. Only let it control a charger when its attribute `mode` is `planned`. In `external` mode it only shows what the car is expected to do.

| State | Meaning | What to do |
|---|---|---|
| Above 0 | Charge now | Let the car charge |
| 0 | Wait: a cheaper time is planned, or the car is done | Stop the car |
| `unavailable` or `unknown` | **WattPlan does not know** | **Let the car charge** |

**The automation must let the car charge when the sensor is unavailable.** That happens when the last plan was made without the car, when there has been no good plan for 40 minutes, and when WattPlan is not running or has no plan yet. Never treat it as 0, or the car may be empty in the morning. A template such as `states('sensor.wattplan_ev_power') | float(0)` makes exactly that mistake.

Use this automation only if you send `ev` with `mode` set to `planned`, and nothing else controls the charger. Test it while you watch. The sensor moves to the next quarter-hour before the new plan arrives, so waiting a minute avoids stopping and starting the car for nothing:

```yaml
alias: Car follows WattPlan
mode: queued
triggers:
  - trigger: state
    entity_id: sensor.wattplan_ev_power
    to: null
    for: "00:01:00"
actions:
  - choose:
      - conditions:
          - condition: state
            entity_id: sensor.wattplan_ev_power
            state: [unavailable, unknown]
        sequence:
          - action: switch.turn_on
            target:
              entity_id: switch.my_car_charger
      - conditions:
          - condition: state
            entity_id: sensor.wattplan_ev_power
            attribute: mode
            state: planned
        sequence:
          - action: "switch.turn_{{ 'on' if states('sensor.wattplan_ev_power') | float > 0 else 'off' }}"
            target:
              entity_id: switch.my_car_charger
```

If you send `power_adjustable`, the automation must also set the charge power. Use the attribute `limit_w`, not the state, which is an average:

| `limit_w` | What to do |
|---|---|
| A number | Set this charge power, in W. Round down to what the charger can do |
| `null` (`none` in a template) | WattPlan sets no limit: **go back to full power** |
| Missing, because the sensor is `unavailable` or `unknown` | The same: **go back to full power**, and let the car charge |

**Never keep the last limit.** Otherwise the next charge is slow, and nobody notices until the car is not ready. `limit_w` is `null` also when the state is 0. It changes at the quarter-hour, together with the state, and also when a new plan arrives. The state can stay the same when only `limit_w` changes, so let the automation react to both.

**Only one system may control the charger at a time.** Before you use `planned` mode, turn off smart charging in the car, the charger and your supplier's app. If another system controls the charger, use `external`.

## Send your own data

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
| `ev` | [The car](#the-car). *Left out: no car* |

If a field is wrong, or is neither in the request nor among your sources, the action fails with a message that names it. If no plan can be made, as when an entity is unavailable, the action does not fail: `status` is then `error`, and `message` says why.

The sensors are updated before the action returns. The response is optional and has the whole plan:

| Field | Meaning |
|---|---|
| `status`, `message` | `optimal`, `feasible` or `error`, as for [the sensor](#sensors), and what there is to say about it |
| `total_cost` | The cost of the plan, with wear |
| `baseline_cost` | The same with a battery that rests all the time |
| `savings` | The difference between them, corrected for the battery level at the end |
| `solve_ms` | How long the calculation took |
| `reserve_shortfall`, `soc_final_shortfall` | How far below the reserve the plan goes at most, and how far below `soc_final` it ends, from 0 to 1 |
| `ev_mode`, `ev_energy_wh`, `ev_sun_wh`, `ev_cost`, `ev_shortfall_wh`, `ev_waiting_wh`, `ev_skipped_wh` | About [the car](#the-car). `null` without `ev` |
| `schedule` | For each quarter-hour: `start`, `battery_w`, `grid_w`, `soc` at its end, `cost`, `ev_w` and `ev_limit_w` |
| `sources` | Only when there is a problem with [an entity](#when-an-entity-is-unavailable) |
| `unknown_fields` | Only when something is read from your entities and the request has fields that WattPlan does not know. They are not used |

`battery_w` is positive when discharging, and `grid_w` when you buy.

## What would another schedule cost?

`wattplan.evaluate` prices a schedule of your own with the same rules. It takes `battery_w`, a list of battery powers in W, positive when discharging, and `request` with the same fields as above. All of them are accepted here, also with **Plan by itself** on. What is not in the request is read from your entities. A car that you have sent to `wattplan.plan` is not used, so send `ev` here too. This prices a battery that rests for two hours:

```yaml
- action: wattplan.evaluate
  data:
    battery_w: "{{ [0] * 8 }}"
  response_variable: wattplan_price
```

The response has the costs, the car and the `schedule` as above, and `violations`: each limit that the schedule breaks, with its `limit`, `start`, `value` and `bound`. It never changes the sensors.

## Sensors

| Sensor | Shows |
|---|---|
| `sensor.wattplan_battery_power` | Planned battery power now, in W. Positive when discharging |
| `sensor.wattplan_grid_power` | Planned grid power now, in W. Positive when you buy |
| `sensor.wattplan_soc` | Planned battery level at the end of this quarter-hour, in % |
| `sensor.wattplan_cost` | Cost of the whole plan, in your currency |
| `sensor.wattplan_ev_power` | Planned car power now, in W |
| `sensor.wattplan_load_forecast` | The learned load now, in W. Only there if you have chosen sensors to learn from |
| `sensor.wattplan_status` | How the last plan went |

With another **Name** in the form, such as "WattPlan test", they are called `sensor.wattplan_test_battery_power` and so on.

The sensors move to the next quarter-hour by themselves. All but the cost and the status have the whole plan in the attribute `plan`, which is not saved in the history. `status` changes last, so an automation that starts with it can read the other sensors at once.

| Status | Meaning |
|---|---|
| `waiting` | No plan yet |
| `optimal`, `feasible` | From the last plan. `feasible` means that time ran out before the plan was proven to be the cheapest |
| `error` | The last calculation failed. The other sensors still show the last good plan |
| `stale` | No good plan for 40 minutes, or the plan has run out. The other sensors are unavailable |

**Unavailable means that WattPlan does not know.** Let the battery run by itself then, and let the car charge.

`sensor.wattplan_status` has these attributes:

| Attribute | Shows |
|---|---|
| `calculated_at`, `solve_ms` | When the last good plan was made, and how long the calculation took |
| `message` | What it waits for, what went wrong, or something to know about the plan |
| `reason` | [Why the plan was made](#when-wattplan-plans). Only with **Plan by itself** on |
| `sources` | [Problems with your entities](#when-an-entity-is-unavailable), if there are any |

`sensor.wattplan_cost` has `baseline_cost` and `savings`, and `sensor.wattplan_ev_power` has `mode`, `limit_w`, `energy_wh`, `sun_wh`, `shortfall_wh`, `waiting_wh`, `skipped_wh` and `cost`. They mean the same as in [the response](#send-your-own-data).

`sensor.wattplan_load_forecast` has one value per hour in `plan`, and the attributes below. It is unavailable when there is no forecast, or when the last one is more than 6 hours old.

| Attribute | Shows |
|---|---|
| `method` | `learned` or `average` |
| `days_used` | How many days of history the forecast is made from |
| `made_at` | When the forecast was made |
| `error_percent` | How wrong the learned forecast of the total energy has been over the last 14 days |
| `average_error_percent` | The same for the 7-day average. Neither has a value until there are enough days to compare |

## Options

Select the gear on the integration's page to change the options. WattPlan reloads by itself. After a change of anything but **Plan by itself**, the status is `waiting` until there is a new plan.

Besides [When to plan](#when-wattplan-plans), [Sources](#prices-and-forecasts) and [Learn the load](#let-wattplan-learn-the-load), the form has these numbers. The defaults are only examples, so set the first ones to fit your home.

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

### Currency

Any currency works, as long as every price uses the same one. Nothing is converted. The unit of `sensor.wattplan_cost` is the currency in Home Assistant's own settings. **If you change the currency there, reload WattPlan** from the menu on the integration's page, or the sensor keeps the old unit and your prices are refused.

The defaults for **Battery wear**, **Margin to keep the car charging** and **Cost below the reserve** suit SEK. With EUR, set them to about a tenth, or the battery will hardly be used.

## Updates

**Restart Home Assistant after every update.** Until then, the old version keeps running. The last plan is still there after the restart, except when you update from a version before 0.8.0.

**Plan by itself** came in 0.9.0. If you have updated from an earlier version, it is off until you turn it on in the options. Then remove the automation that calls `wattplan.plan`. If you have a car, keep it but send [only `ev`](#tell-wattplan-about-the-car).

If you come from [the app](https://github.com/philipplahn/wattplan-app): `wattplan.plan` takes the same fields as `/plan`, and gives the same answer without HTTP or MQTT. There is no action for `/ev/compare`.

## When something is wrong

Look at `message` in `sensor.wattplan_status` first. Then select **Download diagnostics** in the menu on the integration's page. The file has your options with the entity IDs you chose, the last request as it was built from them, the last answer, the last error, the time and reason of the last 20 plans, and the learned load with the weather forecast that it used. Under `replaced` it says which solar sensors and car chargers have ended and count as 0, because another one came after them.

That is your own data, such as how much electricity you use and when. It only leaves Home Assistant when you download it, so think before you share it.

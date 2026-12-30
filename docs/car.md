---
title: The car
nav_order: 5
---
<!-- {% raw %} -->

# The car

WattPlan never starts or stops the car. It only says when the car should charge. Two automations of your own do the rest: one tells WattPlan about the car, and one controls the charger.

## Tell WattPlan about the car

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

With **Plan by itself** off, `ev` is only used in the plan that you send it for. Then add it to [your own automation](reference/own-data.md), and leave it out when no car is connected.

**With `ev`, the load must be the house without the car**, and `battery_discharge_availability` must not be 0 because of the car. WattPlan adds both. If the car is in the load forecast too, it is counted twice. [The answer](reference/own-data.md) has the car in `grid_w` and `cost`, and by itself in `ev_w`.

In every quarter-hour when the car charges, the home battery does not discharge. Send `"battery_may_supply": true` to allow it.

## `external`: something else decides

Use this when the charger, the car or your electricity supplier decides when to charge. WattPlan plans the battery around what the car does now, and does not guess what it will do later. `ev` is then:

```json
{"mode": "external", "charging_now": true, "power_now_w": 7000}
```

A car that charges is expected to go on for this quarter-hour and the next three. Call again when the car starts or stops, and when the power has settled: with 0 W, the car counts as not charging.

## `planned`: WattPlan decides when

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

## Wait for tomorrow

With `extra_ready_by`, the extra energy may wait past `ready_by`, for tomorrow's sun or cheap hours. The needed energy is still done by `ready_by`.

**Send `extra_ready_by` only when you know that the car stays connected until then**, for example when it stays at home tomorrow. WattPlan does not guess. If the car leaves earlier, it leaves without the energy that was planned for later. Hours without a known price are not used.

## Follow the sun

With `"power_adjustable": true`, WattPlan may plan a lower charge power when that means less bought energy: as much as the solar surplus, but never below the option **Lowest car power**. When that is not enough before `ready_by`, it uses more power. `energy_now_wh` is always charged at full power.

This is cheaper on average, but not every day. At a lower power the car charges for longer. Meanwhile the home battery gets less of the sun and does not discharge, and some days that costs more than the car saves.

Each quarter-hour in [the answer](reference/own-data.md) has two powers:

- `ev_w` is the **average** power in the quarter-hour. It can be low because the car only needs a part of it.
- `ev_limit_w` is the **charge power to set**. `null` means that WattPlan sets no limit, so charge at full power. It never means 0.

`ev_sun_wh` is how much of the car's energy comes from solar surplus.

## Control the charger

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

<!-- {% endraw %} -->

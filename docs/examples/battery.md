---
title: The battery follows the plan
parent: Examples
nav_order: 3
---
<!-- {% raw %} -->

# The battery follows the plan

An automation that lets the battery follow the plan in a real home. The [README](https://github.com/philipplahn/wattplan-integration#act-on-the-plan) has a short one. This one also:

- checks every five minutes that the inverter does what it was told
- stops discharging at the reserve
- lets the battery supply the house during a power cut
- hands control back to the inverter when there is no valid plan
- has a switch that turns off all control.

{: .warning }
> This controls real equipment. The limits of the battery, the inverter and the grid connection must be right for your home, and that is your responsibility. If you are unsure, ask your installer.

## You need

| Entity | What it is |
|---|---|
| `script.my_inverter` | A script that you write for your inverter. The table after this one says what it must do. There is one for [Sigenergy](sigenergy.md) |
| `sensor.my_inverter_mode` | What the inverter does now, with the same words as the script: `charge`, `self_consumption`, `discharge`, `rest` or `automatic`. Make a template sensor from what your inverter reports |
| `binary_sensor.my_grid` | `on` when there is power from the grid, `off` during a power cut |
| `sensor.my_battery_level` | The battery level in per cent |
| `sensor.my_reserve` | The reserve in per cent, the same as in WattPlan. See [Change the reserve](reserve.md) |

**The script** gets `mode`, `power` and `export`:

| `mode` | What the inverter should do |
|---|---|
| `charge` | Charge the battery with `power`, in W |
| `self_consumption` | Cover the house's own load |
| `discharge` | Discharge with `power`, and send at most `export` to the grid, both in W |
| `rest` | Neither charge nor discharge |
| `automatic` | Go back to the inverter's own mode |

The same call can come several times. Let the script write to the inverter only when something is different.

## The automation

Save this as `packages/battery.yaml`:

```yaml
input_boolean:
  wattplan_control:
    name: WattPlan controls the battery
    icon: mdi:home-battery

template:
  - binary_sensor:
      - name: Battery at the reserve
        unique_id: battery_at_the_reserve
        availability: "{{ has_value('sensor.my_battery_level') and has_value('sensor.my_reserve') }}"
        state: >
          {% set above = states('sensor.my_battery_level') | float
             - states('sensor.my_reserve') | float %}
          {{ above <= 0 or (above < 1 and this.state == 'on') }}

automation:
  - alias: Battery follows the plan
    id: battery_follows_the_plan
    mode: queued
    triggers:
      - trigger: state
        entity_id:
          - sensor.wattplan_battery_power
          - sensor.wattplan_grid_power
          - binary_sensor.my_grid
          - binary_sensor.battery_at_the_reserve
        to: null
      - trigger: state
        entity_id: input_boolean.wattplan_control
        from: ["on", "off"]
        to: ["on", "off"]
        id: switch
      - trigger: homeassistant
        event: start
      - trigger: time_pattern
        minutes: "/5"
        seconds: 30
        id: check
    conditions:
      - condition: or
        conditions:
          - condition: state
            entity_id: input_boolean.wattplan_control
            state: "on"
          - condition: trigger
            id: switch
    actions:
      - delay: "00:00:01"
      - wait_template: >
          {{ is_state('binary_sensor.my_grid', 'off') or
             (has_value('binary_sensor.my_grid') and has_value('sensor.wattplan_battery_power')) }}
        timeout: "00:01:00"
      - variables:
          battery: "{{ states('sensor.wattplan_battery_power') }}"
          grid: "{{ states('sensor.wattplan_grid_power') | float(0) }}"
          wanted: >
            {% if not is_state('input_boolean.wattplan_control', 'on') %}automatic
            {% elif not has_value('binary_sensor.my_grid') %}automatic
            {% elif is_state('binary_sensor.my_grid', 'off') %}self_consumption
            {% elif not is_number(battery) %}automatic
            {% elif battery | float < 0 %}charge
            {% elif battery | float == 0 %}rest
            {% elif not is_state('binary_sensor.battery_at_the_reserve', 'off') %}rest
            {% elif grid < -100 %}discharge
            {% else %}self_consumption{% endif %}
      - condition: template
        value_template: >
          {{ trigger.id != 'check' or not is_state('sensor.my_inverter_mode', wanted) }}
      - action: script.my_inverter
        data:
          mode: "{{ wanted }}"
          power: "{{ battery | float(0) | abs }}"
          export: "{{ [0, 0 - grid] | max }}"
      - wait_template: "{{ is_state('sensor.my_inverter_mode', wanted) }}"
        timeout: "00:01:00"
      - if: "{{ wait.completed }}"
        then:
          - action: persistent_notification.dismiss
            data:
              notification_id: battery_follows_the_plan
        else:
          - action: persistent_notification.create
            data:
              title: The inverter does not do as it is told
              message: >
                It should be in the mode {{ wanted }}, but it is in
                {{ states('sensor.my_inverter_mode') }}.
              notification_id: battery_follows_the_plan
```

## Line by line

- **`input_boolean`** is the switch. It is off until you turn it on. When you turn it off, the inverter gets `automatic` once, and then WattPlan's plan is not used for anything.
- **Battery at the reserve** is `on` when the level is at the reserve, and `off` again when it is one percentage point above it. Without that point, the battery could start and stop all the time. The plan already respects the reserve, but in `self_consumption` the house can use more than was forecast.
- **`triggers`**: a new value from WattPlan, a power cut or its end, the reserve, the switch, a start of Home Assistant, and a check every five minutes.
- **`mode: queued`**: one call at a time, in order. Two calls in the middle of each other could leave the inverter half changed.
- **`delay`**: one second, so that the battery's and the grid's power are from the same plan.
- **The first `wait_template`**: up to a minute for sensors that are late after a start, so that the inverter does not change back and forth for nothing.
- **`wanted`** is the mode, from the top and down:
  1. The switch is off, or nothing is known about the grid: `automatic`.
  2. A power cut: `self_consumption`, so that the battery supplies the house. The reserve and the plan do not matter then.
  3. There is no valid plan: `automatic`. WattPlan's sensors are then unavailable.
  4. Below 0 is `charge`, and 0 is `rest`.
  5. At the reserve, or if the level is not known: `rest` instead of discharging.
  6. More than 100 W to the grid is `discharge`. Otherwise it is `self_consumption`.
- **`condition`**: the check every five minutes stops here if the inverter already is in the right mode.
- **The last part** waits a minute for the inverter to say that it is in the right mode, and otherwise tells you. The next check tries again.

The check compares the mode, and not the power. Look now and then at how much the battery really gives and takes.

## What to change

- The names of the entities in the table above.
- 100 W, if your grid power often is a little below 0.
- `persistent_notification.create`, if you want the message on your phone. See [Tell me when there is no plan](no-plan.md).

## If Home Assistant stops

Then nobody tells the inverter anything, and it can stay in its last mode. Find out what yours does, and how to take back control in its own app, before you start. Some inverters can go back by themselves after a while without contact.

If you have used the automation in the README, remove it. Only one may control the battery.

## Test it

Stay at home and watch the first time.

1. Leave the switch off. Under **Developer tools > Actions**, call `script.my_inverter` with one mode at a time and a low power. Check that `sensor.my_inverter_mode` follows, and that the battery really does it.
2. End with `automatic`, and check that the inverter is back in its own mode.
3. Turn on the switch. Compare the inverter with `sensor.wattplan_battery_power`, also just after a quarter-hour when the plan changes.
4. Turn off the switch, and check that the inverter goes back.

<!-- {% endraw %} -->

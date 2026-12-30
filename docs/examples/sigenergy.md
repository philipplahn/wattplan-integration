---
title: Sigenergy
parent: Examples
nav_order: 7
---
<!-- {% raw %} -->

# Control a Sigenergy battery

How the plan can control a Sigenergy battery through the integration [Sigenergy ESS](https://github.com/TypQxQ/Sigenergy-Local-Modbus) by TypQxQ. It is not made by Sigenergy, and neither is WattPlan.

{: .warning }
> **This controls real equipment.** The limits for the battery, the inverter and the grid connection must be right for your home, and that is your responsibility. If you are unsure, ask your installer.
>
> **If Home Assistant stops, the inverter may stay in the last mode.** That has not been tested. It could then go on charging from the grid, or keep the battery resting. Know how to take back control in the mySigen app before you start.
>
> It builds on experience from one home, with a SigenStor Neo EC 12.0 TP and firmware SPC103, in December 2026. The exact examples on this page have only been tested with invented entities. A planned sale has not been followed from start to end in a home.

## What is known about the inverter

| What | From |
|---|---|
| **SigenStor Neo with SPC103:** ignored the battery's charging limit during commanded charging, but followed the grid import limit | One home |
| **SigenStor Neo with SPC103:** ignored the battery's discharging limit during commanded discharging, but followed the grid export limit. With a limit of 3 kW, the export was 3.0 kW after 10–20 seconds, after a short peak of 5–6 kW | One home |
| **SigenStor:** an EC 15.0 TP with SPC117 followed the battery's limits in the command modes. An EC 10.0 SP with SPC117 followed its charging limit once **Apply ESS and PV limits in all EMS modes** was on | [Sigenergy ESS](https://github.com/TypQxQ/Sigenergy-Local-Modbus/blob/main/docs/MODBUS_ENTITIES.md#power-limits-and-battery-charge-levels) |
| **SigenStor:** SPC109 or later is the usual starting point for that model | [Sigenergy ESS](https://github.com/TypQxQ/Sigenergy-Local-Modbus/blob/main/docs/USAGE.md#model-and-firmware-notes) |
| The backup level did not stop the discharging in a test. So the example keeps the reserve itself | One home |
| When Remote EMS is turned off, the inverter can end up in Maximum Self Consumption, and not in the mode it had before | One home, and [Sigenergy ESS](https://github.com/TypQxQ/Sigenergy-Local-Modbus/blob/main/docs/MODBUS_ENTITIES.md#remote-ems-modes) |
| Controls are off from the start: turn off read-only mode, and enable the entities that are used | [Sigenergy ESS](https://github.com/TypQxQ/Sigenergy-Local-Modbus/blob/main/docs/USAGE.md#controls-and-remote-ems) |
| The import limit is for all three phases together. One phase can carry more than a third | [Sigenergy ESS](https://github.com/TypQxQ/Sigenergy-Local-Modbus/blob/main/docs/MODBUS_ENTITIES.md#power-limits-and-battery-charge-levels) |

The number after SPC cannot be compared between the models. What to do:

- **SigenStor:** follow the firmware guidance in Sigenergy ESS, and check once that the battery's limits are followed.
- **SigenStor Neo:** expect that the battery's limits may be ignored, and rely on the grid limits.
- **Everyone:** the example sets both kinds of limit, so it is the same for both models. [Try it step by step](#try-it-step-by-step) says how to see which ones are followed.

## What it does

`script.my_inverter` is the script that [The battery follows the plan](battery.md) calls. Do that example too, since it decides the mode.

| `mode` | Remote EMS control mode | Limits |
|---|---|---|
| `charge` | Command Charging (PV First) | Battery charging: the planned power. Grid import: the house's load + the planned power − the solar power, at least 0.5 kW and at most your highest import |
| `self_consumption` | Maximum Self Consumption | The battery's highest powers |
| `discharge` | Command Discharging (PV First) | Battery discharging: the planned power. Grid export: the planned export, or the solar surplus if that is more, at most your highest export |
| `rest` | Standby. After 5 minutes with over 0.2 kW more sun than the house uses: Maximum Self Consumption with battery discharging 0, so that the surplus is stored | The battery's highest powers in Standby |
| `automatic` | Remote EMS off | The battery's highest powers, and your normal grid limits |

- **The grid limit follows the house** while it charges or sells. It is only written when it differs by at least 0.4 kW.
- **Standby comes first** when the mode changes. Lower limits are written before the new mode, and higher ones after the inverter has confirmed it. If a limit cannot be written, no charging or sale starts.
- **A normal grid limit is never exceeded**, also when it is lower than the highest value that you have written.
- **When the house alone needs more than your highest import**, the battery helps with Maximum Self Consumption, also below the reserve. It cannot turn off anything in the house.
- **During a power cut**, it uses Maximum Self Consumption with the highest discharging power if Remote EMS is on. If Remote EMS is off, it stays off until the grid is back.
- **If the grid status is unknown** for 30 seconds, it hands back control.
- **When something is not confirmed**, you get a message, and it tries again within five minutes.

A car that charges can be supplied by the battery in `self_consumption`. [The car](../car.md) says how to tell WattPlan about it, so that the plan knows.

## You need

1. [Sigenergy ESS](https://github.com/TypQxQ/Sigenergy-Local-Modbus), with sensors that agree with the mySigen app. The example is written for version 2.1.2.
2. These entities. The names are those that the integration makes in English for a plant called **Sigen Plant**. If yours are different, replace them everywhere in the example. Those marked with * are disabled from the start.

| Entity | What it is |
|---|---|
| `switch.sigen_plant_remote_ems_controlled_by_home_assistant` * | Remote EMS |
| `select.sigen_plant_remote_ems_control_mode` * | The mode. It is unavailable until Remote EMS is on |
| `number.sigen_plant_ess_maximum_charging_power_limit` * | Battery charging |
| `number.sigen_plant_ess_maximum_discharging_power_limit` * | Battery discharging |
| `number.sigen_plant_grid_import_power_limit` * | Grid import |
| `number.sigen_plant_grid_export_power_limit` * | Grid export |
| `sensor.sigen_plant_grid_connection_status` | On or off grid |
| `sensor.sigen_plant_total_load_power` | The load of the house, with a car on Sigenergy's own charger |
| `sensor.sigen_plant_pv_power` | The solar power |
| `sensor.sigen_plant_battery_power` | The battery's power, positive when charging |

All of them must be in kW, as they are from the start.

Do not use **Consumed power** instead of **Total load power**: it leaves out a car on Sigenergy's own AC charger. The import limit would then be lower than what is really used, and the battery could discharge to keep it.

If **Total load power** is `unknown` all the time, your inverter does not report it. The example then stays in Standby instead of charging.

## The example

Save this as `packages/sigenergy.yaml`:

```yaml
input_text:
  sigenergy_highest_charge:
    name: "Sigenergy: highest charging power (kW)"
  sigenergy_highest_discharge:
    name: "Sigenergy: highest discharging power (kW)"
  sigenergy_highest_import:
    name: "Sigenergy: highest import (kW)"
  sigenergy_highest_export:
    name: "Sigenergy: highest export (kW)"
  sigenergy_normal_import:
    name: "Sigenergy: normal import limit (kW, or none)"
  sigenergy_normal_export:
    name: "Sigenergy: normal export limit (kW, or none)"
  sigenergy_told:
    name: "Sigenergy: what it was told last. Do not change"

template:
  - binary_sensor:
      # On when all six values are filled in.
      - name: Sigenergy is ready
        unique_id: sigenergy_is_ready
        state: >
          {% set ns = namespace(ok=true) %}
          {% for name in ['highest_charge', 'highest_discharge', 'highest_import',
                          'highest_export', 'normal_import', 'normal_export'] %}
            {% set value = states('input_text.sigenergy_' ~ name) %}
            {% if not (is_number(value) and value | float >= 0)
                  and not (name.startswith('normal') and value == 'none') %}
              {% set ns.ok = false %}
            {% endif %}
          {% endfor %}
          {% for entity in ['sensor.sigen_plant_total_load_power', 'sensor.sigen_plant_pv_power',
                            'sensor.sigen_plant_battery_power'] %}
            {% if state_attr(entity, 'unit_of_measurement') not in ['kW', none] %}
              {% set ns.ok = false %}
            {% endif %}
          {% endfor %}
          {{ ns.ok }}

      # Off at once if the battery discharges, since an inverter can ignore the limit 0.
      - name: Sigenergy has solar surplus
        unique_id: sigenergy_has_solar_surplus
        delay_on: "00:05:00"
        availability: >
          {{ is_number(states('sensor.sigen_plant_total_load_power'))
             and is_number(states('sensor.sigen_plant_pv_power')) }}
        state: >
          {% set surplus = states('sensor.sigen_plant_pv_power') | float
             - states('sensor.sigen_plant_total_load_power') | float %}
          {{ surplus > (0 if this.state == 'on' else 0.2)
             and states('sensor.sigen_plant_battery_power') | float(0) > -0.1 }}

      - name: Sigenergy house needs the battery
        unique_id: sigenergy_house_needs_the_battery
        state: >
          {% set needed = states('sensor.sigen_plant_total_load_power') | float(0)
             - states('sensor.sigen_plant_pv_power') | float(0) %}
          {% set highest = states('input_text.sigenergy_highest_import') | float(0) %}
          {% set normal = states('input_text.sigenergy_normal_import') | float(highest) %}
          {{ needed > [highest, normal] | min - (1 if this.state == 'on' else 0) }}

      # Not at once, since it can be the last one to get a value after a start.
      - name: Sigenergy grid is unknown
        unique_id: sigenergy_grid_is_unknown
        delay_on: "00:00:30"
        state: >
          {{ has_value('switch.sigen_plant_remote_ems_controlled_by_home_assistant')
             and states('sensor.sigen_plant_grid_connection_status')
             not in ['on_grid', 'off_grid_auto', 'off_grid_manual', 'on_generator'] }}

      - name: Sigenergy differs
        unique_id: sigenergy_differs
        state: >
          {% set wanted = states('sensor.sigenergy_wanted') %}
          {% if wanted == 'off' %}{{ true }}
          {% elif wanted in ['nothing', 'unknown', 'unavailable'] %}{{ false }}
          {% else %}
            {{ is_state('switch.sigen_plant_remote_ems_controlled_by_home_assistant', 'off')
               or not is_state('select.sigen_plant_remote_ems_control_mode', wanted)
               or (state_attr('sensor.sigenergy_limits', 'changes') or []) | count > 0 }}
          {% endif %}

      # For "The battery follows the plan"
      - name: My grid
        unique_id: my_grid
        availability: >
          {{ states('sensor.sigen_plant_grid_connection_status')
             in ['on_grid', 'off_grid_auto', 'off_grid_manual', 'on_generator'] }}
        state: "{{ is_state('sensor.sigen_plant_grid_connection_status', 'on_grid') }}"

  - sensor:
      # The mode that the inverter should have now, or `off` for Remote EMS off.
      - name: Sigenergy wanted
        unique_id: sigenergy_wanted
        state: >
          {% set told = states('input_text.sigenergy_told').split() %}
          {% set ems = states('switch.sigen_plant_remote_ems_controlled_by_home_assistant') %}
          {% set grid = states('sensor.sigen_plant_grid_connection_status') %}
          {% set ready = states('binary_sensor.sigenergy_is_ready') %}
          {% if ems not in ['on', 'off'] or ready not in ['on', 'off'] or told | count != 3 %}
            nothing
          {% elif told[0] == 'automatic' or ready == 'off' %}
            off
          {% elif grid in ['off_grid_auto', 'off_grid_manual', 'on_generator'] %}
            {{ 'Maximum Self Consumption' if ems == 'on' else 'nothing' }}
          {% elif grid != 'on_grid' %}
            {{ 'off' if is_state('binary_sensor.sigenergy_grid_is_unknown', 'on') else 'nothing' }}
          {% elif told[0] == 'self_consumption'
                or is_state('binary_sensor.sigenergy_house_needs_the_battery', 'on') %}
            Maximum Self Consumption
          {% elif told[0] == 'discharge' %}
            Command Discharging (PV First)
          {% elif not has_value('binary_sensor.sigenergy_has_solar_surplus') %}
            Standby
          {% elif told[0] == 'charge' %}
            Command Charging (PV First)
          {% elif is_state('binary_sensor.sigenergy_has_solar_surplus', 'on') %}
            Maximum Self Consumption
          {% else %}
            Standby
          {% endif %}
        attributes:
          told: "{{ states('input_text.sigenergy_told') }}"

      # Which limits must be changed for that mode.
      - name: Sigenergy limits
        unique_id: sigenergy_limits
        state: "{{ states('sensor.sigenergy_wanted') }}"
        attributes:
          told: "{{ state_attr('sensor.sigenergy_wanted', 'told') }}"
          changes: >
            {% set wanted = states('sensor.sigenergy_wanted') %}
            {% set told = (state_attr('sensor.sigenergy_wanted', 'told') or '') | string %}
            {% set mode, power, export = told.split() if told.split() | count == 3
               else ['', 0, 0] %}
            {% set power, export = power | float / 1000, export | float / 1000 %}
            {% set cut = states('sensor.sigen_plant_grid_connection_status')
               in ['off_grid_auto', 'off_grid_manual', 'on_generator'] %}
            {% set load = states('sensor.sigen_plant_total_load_power') %}
            {% set solar = states('sensor.sigen_plant_pv_power') %}
            {% set needed = load | float - solar | float
               if is_number(load) and is_number(solar) else 0 %}
            {% set charge = states('input_text.sigenergy_highest_charge') | float(none) %}
            {% set discharge = states('input_text.sigenergy_highest_discharge') | float(none) %}
            {% set imports = states('input_text.sigenergy_highest_import') | float(0) %}
            {% set exports = states('input_text.sigenergy_highest_export') | float(0) %}
            {% set normal_import = states('input_text.sigenergy_normal_import') %}
            {% set normal_export = states('input_text.sigenergy_normal_export') %}
            {% set imports = [imports, normal_import | float(imports)] | min %}
            {% set exports = [exports, normal_export | float(exports)] | min %}
            {% set charges = wanted == 'Command Charging (PV First)' %}
            {% set sells = wanted == 'Command Discharging (PV First)' %}
            {% set rests = wanted == 'Maximum Self Consumption' and mode == 'rest' and not cut
               and not is_state('binary_sensor.sigenergy_house_needs_the_battery', 'on') %}
            {% if charges %}
              {% set charge = [charge, power] | min %}
              {% set normal_import =
                 [[needed + charge, 0.5] | max | round(1), imports] | min %}
            {% elif sells %}
              {% set discharge = [discharge, power] | min %}
              {% set normal_export = [[export, 0 - needed] | max | round(1), exports] | min %}
            {% elif rests %}
              {% set discharge = 0 %}
            {% endif %}
            {% set ns = namespace(found=[]) %}
            {% for name, value, least in [
                 ('ess_maximum_charging', charge, 0.01),
                 ('ess_maximum_discharging', discharge, 0.01),
                 ('grid_import', normal_import, 0.4 if charges else 0.01),
                 ('grid_export', normal_export, 0.4 if sells else 0.01)]
               if wanted != 'nothing' and not (cut and name.startswith('grid')) %}
              {% set entity = 'number.sigen_plant_' ~ name ~ '_power_limit' %}
              {% set current = states(entity) %}
              {% if value == 'none' %}
                {% if is_number(current) %}
                  {% set ns.found = ns.found + [
                     {'entity': entity, 'value': 'none', 'lower': false}] %}
                {% endif %}
              {% elif is_number(value) %}
                {% set value = value | float | round(2) %}
                {% set most = {'grid_import': imports, 'grid_export': exports}[name]
                   if least == 0.4 else 1000 %}
                {% if not is_number(current) or current | float > most
                      or (current | float - value) | abs >= least - 0.001 %}
                  {% set ns.found = ns.found + [{'entity': entity, 'value': value,
                     'lower': not is_number(current) or value < current | float}] %}
                {% endif %}
              {% endif %}
            {% endfor %}
            {{ ns.found }}

      # For "The battery follows the plan"
      - name: My inverter mode
        unique_id: my_inverter_mode
        availability: >
          {{ has_value('switch.sigen_plant_remote_ems_controlled_by_home_assistant') }}
        state: >
          {% set told = states('input_text.sigenergy_told').split() %}
          {% set mode = states('select.sigen_plant_remote_ems_control_mode') %}
          {% set none_left = states('number.sigen_plant_ess_maximum_discharging_power_limit')
             | float(1) == 0 %}
          {% if told | count == 3 and is_state('binary_sensor.sigenergy_differs', 'off') %}
            {{ told[0] }}
          {% elif is_state('switch.sigen_plant_remote_ems_controlled_by_home_assistant', 'off') %}
            automatic
          {% else %}
            {{ {'Command Charging (PV First)': 'charge',
                'Command Discharging (PV First)': 'discharge',
                'Maximum Self Consumption': 'rest' if none_left else 'self_consumption',
                'Standby': 'rest'}.get(mode, 'other') }}
          {% endif %}

script:
  my_inverter:
    alias: Control the Sigenergy battery
    mode: queued
    fields:
      mode:
        description: charge, self_consumption, discharge, rest or automatic
      power:
        description: The battery's power in W
      export:
        description: The planned export in W
    sequence:
      # Without a mode, it only corrects what differs.
      - if: "{{ mode is defined }}"
        then:
          - if: "{{ mode != 'automatic' and is_state('binary_sensor.sigenergy_is_ready', 'off') }}"
            then:
              - action: script.sigenergy_tell
                data:
                  message: >
                    Nothing starts until the four highest powers and the two normal limits
                    are filled in, and the sensors are in kW.
              - stop: Not ready
          - action: input_text.set_value
            target:
              entity_id: input_text.sigenergy_told
            data:
              value: >
                {{ [mode, power | default(0) | float(0) | round | int,
                    export | default(0) | float(0) | round | int] | join(' ') }}
      - wait_template: >
          {{ state_attr('sensor.sigenergy_limits', 'told') == states('input_text.sigenergy_told')
             and is_state('sensor.sigenergy_limits', states('sensor.sigenergy_wanted'))
             and not is_state('number.sigen_plant_ess_maximum_charging_power_limit', 'unavailable')
             and not is_state('number.sigen_plant_ess_maximum_discharging_power_limit', 'unavailable')
             and not is_state('number.sigen_plant_grid_import_power_limit', 'unavailable')
             and not is_state('number.sigen_plant_grid_export_power_limit', 'unavailable') }}
        timeout: "00:00:10"
      - repeat:
          while: "{{ is_state('binary_sensor.sigenergy_differs', 'on') and repeat.index <= 10 }}"
          sequence:
            - variables:
                wanted: "{{ states('sensor.sigenergy_wanted') }}"
                cut: "{{ not is_state('binary_sensor.my_grid', 'on') }}"
                starts: >
                  {{ is_state('switch.sigen_plant_remote_ems_controlled_by_home_assistant', 'off') }}
            - if: "{{ wanted == 'off' }}"
              then:
                - action: script.sigenergy_hand_back
                - stop: Handed back
            - if: "{{ starts }}"
              then:
                - variables:
                    began: "{{ now().timestamp() }}"
                - action: switch.turn_on
                  target:
                    entity_id: switch.sigen_plant_remote_ems_controlled_by_home_assistant
                  continue_on_error: true
                - wait_template: >
                    {{ is_state('switch.sigen_plant_remote_ems_controlled_by_home_assistant', 'on')
                       and has_value('select.sigen_plant_remote_ems_control_mode') }}
                  timeout: "{{ [began + 60 - now().timestamp(), 1] | max }}"
                - if: "{{ not wait.completed }}"
                  then:
                    - action: input_text.set_value
                      target:
                        entity_id: input_text.sigenergy_told
                      data:
                        value: automatic 0 0
                    - action: switch.turn_off
                      target:
                        entity_id: switch.sigen_plant_remote_ems_controlled_by_home_assistant
                      continue_on_error: true
                    - action: script.sigenergy_tell
                      data:
                        message: Remote EMS did not start, so it was turned off again.
                    - stop: Remote EMS did not start
            # Also after a start, so that the mode from the last time does not start anything.
            - if: >
                {{ starts or not
                   (cut or is_state('select.sigen_plant_remote_ems_control_mode', wanted)) }}
              then:
                - action: script.sigenergy_mode
                  data:
                    option: Standby
                  response_variable: standby
                - if: "{{ not standby.ok }}"
                  then:
                    - action: script.sigenergy_tell
                      data:
                        message: The inverter has not confirmed Standby.
                    - stop: Not confirmed
            - if: "{{ not cut }}"
              then:
                - action: script.sigenergy_write_limits
                  data:
                    wanted: "{{ wanted }}"
                    lower: true
                  response_variable: lower
                - if: "{{ not lower.ok }}"
                  then:
                    - action: script.sigenergy_tell
                      data:
                        message: A limit could not be written, so {{ wanted }} was not started.
                    - stop: Not confirmed
            # If something else is wanted by now, or a limit must be lower still, start again.
            - if: >
                {{ is_state('sensor.sigenergy_limits', wanted)
                   and (cut or state_attr('sensor.sigenergy_limits', 'changes')
                               | selectattr('lower') | list | count == 0) }}
              then:
                - action: script.sigenergy_mode
                  data:
                    option: "{{ wanted }}"
                  response_variable: changed
                - if: "{{ not changed.ok }}"
                  then:
                    - action: script.sigenergy_tell
                      data:
                        message: The inverter has not confirmed {{ wanted }}.
                    - stop: Not confirmed
                - repeat:
                    for_each: "{{ [true, false] if cut else [false] }}"
                    sequence:
                      - action: script.sigenergy_write_limits
                        data:
                          wanted: "{{ wanted }}"
                          lower: "{{ repeat.item }}"
                        response_variable: higher
                      - if: "{{ not higher.ok }}"
                        then:
                          - action: script.sigenergy_tell
                            data:
                              message: A limit could not be written in {{ wanted }}.
                          - stop: Not confirmed
      - if: "{{ is_state('binary_sensor.sigenergy_differs', 'off') }}"
        then:
          - action: persistent_notification.dismiss
            data:
              notification_id: sigenergy

  sigenergy_mode:
    alias: "Sigenergy: choose a mode, and wait until it is confirmed"
    mode: queued
    sequence:
      - variables:
          began: "{{ now().timestamp() }}"
      - if: "{{ not is_state('select.sigen_plant_remote_ems_control_mode', option) }}"
        then:
          - action: select.select_option
            target:
              entity_id: select.sigen_plant_remote_ems_control_mode
            data:
              option: "{{ option }}"
            continue_on_error: true
      - wait_template: "{{ is_state('select.sigen_plant_remote_ems_control_mode', option) }}"
        timeout: "{{ [began + 60 - now().timestamp(), 1] | max }}"
      - variables:
          result:
            ok: "{{ wait.completed }}"
      - stop: Done
        response_variable: result

  sigenergy_write_limits:
    alias: "Sigenergy: write the limits that must be lower, or those that must be higher"
    mode: queued
    sequence:
      - variables:
          changes: >
            {{ state_attr('sensor.sigenergy_limits', 'changes') | selectattr('lower', 'eq', lower)
               | list if is_state('sensor.sigenergy_limits', wanted) else [] }}
      - repeat:
          for_each: "{{ changes }}"
          sequence:
            - if: "{{ repeat.item.value == 'none' }}"
              then:
                - action: sigen.clear_power_limit
                  target:
                    entity_id: "{{ repeat.item.entity }}"
                  continue_on_error: true
              else:
                - action: number.set_value
                  target:
                    entity_id: "{{ repeat.item.entity }}"
                  data:
                    value: "{{ repeat.item.value }}"
                  continue_on_error: true
      # What was written, and not what is wanted by now: the house can have changed.
      - wait_template: >
          {% set ns = namespace(left=0) %}
          {% for change in changes %}
            {% set current = states(change.entity) %}
            {% set done = not is_number(current) if change.value == 'none'
               else (current | float(-1) - change.value) | abs < 0.005 %}
            {% set ns.left = ns.left + (0 if done else 1) %}
          {% endfor %}
          {{ ns.left == 0 }}
        timeout: "00:00:30"
      - variables:
          result:
            ok: "{{ wait.completed }}"
      - stop: Done
        response_variable: result

  sigenergy_hand_back:
    alias: "Sigenergy: hand back control"
    sequence:
      - if: "{{ states('select.sigen_plant_remote_ems_control_mode').startswith('Command') }}"
        then:
          - action: script.sigenergy_mode
            data:
              option: Maximum Self Consumption
            response_variable: changed
      # No limit is raised while the inverter still charges or sells.
      - if: "{{ not states('select.sigen_plant_remote_ems_control_mode').startswith('Command') }}"
        then:
          - repeat:
              for_each: [true, false]
              sequence:
                - action: script.sigenergy_write_limits
                  data:
                    wanted: "off"
                    lower: "{{ repeat.item }}"
                  response_variable: written
      - if: >
          {{ not is_state('switch.sigen_plant_remote_ems_controlled_by_home_assistant', 'off') }}
        then:
          - variables:
              began: "{{ now().timestamp() }}"
          - action: switch.turn_off
            target:
              entity_id: switch.sigen_plant_remote_ems_controlled_by_home_assistant
            continue_on_error: true
          - wait_template: >
              {{ is_state('switch.sigen_plant_remote_ems_controlled_by_home_assistant', 'off') }}
            timeout: "{{ [began + 60 - now().timestamp(), 1] | max }}"
      - if: >
          {{ is_state('switch.sigen_plant_remote_ems_controlled_by_home_assistant', 'off')
             and is_state('sensor.sigenergy_limits', 'off')
             and state_attr('sensor.sigenergy_limits', 'changes') | count == 0 }}
        then:
          - action: input_text.set_value
            target:
              entity_id: input_text.sigenergy_told
            data:
              value: ""
          - action: persistent_notification.dismiss
            data:
              notification_id: sigenergy
        else:
          - action: script.sigenergy_tell
            data:
              message: >
                Control is not handed back yet. Remote EMS is
                {{ states('switch.sigen_plant_remote_ems_controlled_by_home_assistant') }}, and
                {{ state_attr('sensor.sigenergy_limits', 'changes') | count }} limits are not back
                to normal. It tries again within five minutes.

  sigenergy_tell:
    alias: "Sigenergy: tell me"
    sequence:
      - action: persistent_notification.create
        data:
          title: Sigenergy does not do as it is told
          message: "{{ message }}"
          notification_id: sigenergy

automation:
  - alias: Sigenergy keeps up with the house
    id: sigenergy_keeps_up_with_the_house
    mode: queued
    max: 2
    max_exceeded: silent
    variables:
      asked: "{{ now().timestamp() }}"
    triggers:
      - trigger: state
        entity_id: binary_sensor.sigenergy_differs
        to: "on"
      - trigger: time_pattern
        minutes: "/5"
      - trigger: homeassistant
        event: start
    conditions:
      - condition: state
        entity_id: binary_sensor.sigenergy_differs
        state: "on"
    actions:
      # The script corrects most by itself, but not what changes just as it ends.
      - wait_template: "{{ is_state('script.my_inverter', 'off') }}"
        timeout: "00:05:00"
        continue_on_timeout: false
      - condition: state
        entity_id: binary_sensor.sigenergy_differs
        state: "on"
      # If it has just failed, wait for the next check instead of trying again and again.
      - condition: template
        value_template: >
          {{ as_timestamp(state_attr('script.sigenergy_tell', 'last_triggered'), 0) < asked }}
      # Without waiting for it, so that a new change is not missed.
      - action: script.turn_on
        target:
          entity_id: script.my_inverter
```

## Fill in your values

After a restart, find these under **Settings > Devices & services > Helpers**. Write a number in kW with a point, such as `4.5`. **Nothing starts until all six are filled in.**

| Helper | What to write |
|---|---|
| Highest charging power, highest discharging power | From the data sheet of your battery and inverter. The lower one of the two |
| Highest import | What your main fuse can carry with a margin, for all three phases together. One phase can carry more than a third |
| Highest export | What your grid company allows, and never more than the inverter can give |
| Normal import limit, normal export limit | What the two grid limits must go back to. **Look at what the two number entities show before you use the example for the first time**, and write that. Some homes have a limit from the installer or the grid company, and it must never be removed |

Write `none` as a normal limit only if you know that there is none. It is then removed with `sigen.clear_power_limit` each time. A number entity that shows `unknown` can mean that no limit is set, but also that it could not be read, so ask your installer if you are unsure.

## Connect it to the plan

Save [The battery follows the plan](battery.md) too. This page makes `script.my_inverter`, `sensor.my_inverter_mode` and `binary_sensor.my_grid`. Replace `sensor.my_battery_level` there with `sensor.sigen_plant_battery_state_of_charge`, and `sensor.my_reserve` with your reserve.

To stop, turn off the switch **WattPlan controls the battery**. Do not only disable the automations: the inverter then stays in its last mode.

## Try it step by step

Do this while you are at home and watch, with the mySigen app open. Leave the switch **WattPlan controls the battery** off until step 9.

**To stop at any time**, run `script.my_inverter` with `mode: automatic`. If that does not help, turn off Remote EMS in Home Assistant, and then take back control in the mySigen app.

1. **Only read.** Leave Sigenergy ESS in read-only mode. Compare the battery's power and level, the solar power, the load and the grid with mySigen for a day. If you have a car on a Sigenergy charger, check that **Total load power** goes up when it charges. `binary_sensor.my_grid` should be on, and `sensor.my_inverter_mode` should say `automatic`.
2. **Fill in** the six values. `binary_sensor.sigenergy_is_ready` should be on.
3. **Turn off read-only mode.** Write down the mode in mySigen, and what the two grid limits show.
4. **Rest.** In **Developer tools > Actions**, run this. Within a minute, Remote EMS should be on, the mode Standby, and the battery's power close to 0:

   ```yaml
   action: script.my_inverter
   data:
     mode: rest
   ```

5. **Hand back** with `mode: automatic`. Remote EMS should be off, and the grid limits as you wrote them down. Check the mode in mySigen: it can now be Maximum Self Consumption, and you may have to choose your own again there.
6. **Self-consumption** with `mode: self_consumption`. The battery should cover the house, and the grid be close to 0.
7. **Charging, with a low power.** Run this. The mode should be Command Charging (PV First), and the grid import limit about the house's load + 1 kW − the sun:

   ```yaml
   action: script.my_inverter
   data:
     mode: charge
     power: 1000
   ```

   Wait a minute. **Which limits are followed?** To see it, turn on something that uses 2 kW, such as a kettle, and turn it off again. Until the grid limit is written again, an inverter that follows the battery's limit goes on charging with about 1 kW. One that ignores it charges with more for a short while. The grid must never go above your highest import.
8. **A sale, with a low power**, if you may sell. The mode should be Command Discharging (PV First). The grid export should be about 0.5 kW after 10–20 seconds, but there can be a short peak before that. If the battery gives clearly more than 1 kW while the house uses more than 0.5 kW, the battery's limit is ignored:

   ```yaml
   action: script.my_inverter
   data:
     mode: discharge
     power: 1000
     export: 500
   ```

   Hand back with `mode: automatic`, and check both grid limits once more.
9. **The plan.** Turn on the switch **WattPlan controls the battery**, and follow a few changes of the plan. Then turn it off, and check that Remote EMS is off within a minute or two.
10. **A restart.** Turn on the switch, and restart Home Assistant while the battery charges. Watch what the inverter does meanwhile. After the start, it should go on with the plan. Then turn off the switch, and check the grid limits.

<!-- {% endraw %} -->

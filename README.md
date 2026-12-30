# WattPlan for Home Assistant

WattPlan plans when your home battery should charge, discharge and rest, so that your electricity costs as little as possible. It is for homes with prices that change over the day, with or without solar panels and an electric car, and can learn how much electricity the house uses. **WattPlan never controls anything:** it shows a plan as sensors, and your own automations control the equipment.

## An example

![A winter day. The battery charges at night and around noon, when the price is low, and covers the house in the morning and the evening, when it is high.](pictures/winter.png)

In winter, the battery charges from the grid when the price is low, and covers the house when it is high.

![A summer day. The battery charges from the sun when the price is lowest, and discharges in the evening, when it is highest.](pictures/summer.png)

In summer, it leaves room for the sun, waits for the lowest price before it charges, and sells in the evening.

The prices, the house and the sun are invented. The plans are WattPlan's own, for a battery of 10 kWh and 5 kW that may go down to 10 %.

## Is it for you?

You need:

- a battery that Home Assistant can control
- entities with the prices ahead, both what you pay and what you get when you sell
- an automation that acts on the plan. There is an example below, to fit to your inverter.

WattPlan is not a finished control for a certain brand. It plans one battery, and does not know about fees for your highest power.

It has only been used in one home, on an amd64 machine. The learned load is tested on one house, with a ground-source heat pump, during one autumn. Summer, air conditioning, direct electric heating and district heating are not tested.

## Install

You need Home Assistant 2026.12 or later.

1. Go to **Settings > Marketplace**, select **Add from link** in the upper-right corner, and enter `https://github.com/philipplahn/wattplan-integration`. Home Assistant asks you to connect GitHub if you have not done that. Then open **WattPlan** and select **Install**. Without the Marketplace, copy the folder `custom_components/wattplan` to the folder `custom_components` next to your `configuration.yaml`.
2. Restart Home Assistant. Do that after every update too.

## Get started

**1. Prepare the prices.** WattPlan reads the attribute `plan` of a sensor: a list where each item has a `start`, with a time zone, and a `value`. Make template sensors with it from the prices that you have. In this one, for what you pay, `sensor.my_prices` has the attribute `prices`, a list with `start` and `price`, and 25 % tax and a grid fee of 0.80 are added:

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

Put it in `configuration.yaml`, with the currency in Home Assistant's settings. Add another one under the same `sensor:` for what you get when you sell, and restart. There are ready examples for [Nord Pool and Tibber](https://philipplahn.github.io/wattplan-integration/examples.html).

**2. Add WattPlan.** Go to **Settings > Devices & services > Add integration** and select **WattPlan**. Fill in:

- **Battery and grid:** your own values. The ones that are there are only examples.
- **When to plan:** leave **Plan by itself** on.
- **Sources:** the two prices, the battery level now, the reserve that the battery must not go below (an entity or a fixed number), and its highest charge power. With solar panels, add a solar forecast. Those from Solcast, Open-Meteo Solar Forecast and Forecast.Solar work as they are. If your inverter reports the highest charge and discharge power right now, you can add them too.
- **Load forecast**, also under **Sources:** a sensor like the ones for the prices, in W or kW. Without one, choose your power sensors under **Learn the load** instead. WattPlan needs 2 days of their history before it can plan.
- **Car** and **Advanced:** the costs suit SEK. With EUR, set **Margin to keep the car charging**, **Battery wear** and **Cost below the reserve** to about a tenth, or the battery will hardly be used.

**3. Look at the plan.** `sensor.wattplan_status` becomes `optimal` within a minute. If it says `waiting` or `error`, its attribute `message` says why: select the sensor, and then **Details** in its menu. The other sensors show what is planned now, and the attribute `plan` has the rest. WattPlan makes a new plan every quarter-hour, and when something changes.

## Act on the plan

`battery_power` is `sensor.wattplan_battery_power`, and `grid_power` is `sensor.wattplan_grid_power`, both in W.

| The plan | What the inverter should do |
|---|---|
| `battery_power` is below 0 | Charge with that power |
| Above 0, and `grid_power` is not below 0 | Cover the house's own load (self-consumption) |
| Above 0, and `grid_power` is below 0 | Discharge to the grid too, limited to the planned export |
| 0 | Rest: neither charge nor discharge |
| Unavailable | Go back to the inverter's own mode |

Every inverter is different, so `script.my_inverter` is a script that you write yourself. It gets a `mode`, which is one of `charge`, `self_consumption`, `discharge`, `rest` and `automatic` (the inverter's own), the battery's `power` for `charge` and `discharge`, and the highest `export` for `discharge`, both in W. Paste this in a new automation with **Edit in YAML**, and test it while you watch. It counts an export below 100 W as none:

```yaml
alias: Battery follows WattPlan
mode: queued
triggers:
  - trigger: state
    entity_id:
      - sensor.wattplan_battery_power
      - sensor.wattplan_grid_power
    to: null
  - trigger: homeassistant
    event: start
actions:
  - delay: "00:00:01"  # so that both sensors are from the same plan
  - action: script.my_inverter
    data:
      mode: >
        {% set power = states('sensor.wattplan_battery_power') %}
        {% set grid = states('sensor.wattplan_grid_power') | float(0) %}
        {% if not is_number(power) %}automatic
        {% elif power | float < 0 %}charge
        {% elif power | float == 0 %}rest
        {% elif grid < -100 %}discharge
        {% else %}self_consumption{% endif %}
      power: "{{ states('sensor.wattplan_battery_power') | float(0) | abs }}"
      export: "{{ [0, 0 - states('sensor.wattplan_grid_power') | float(0)] | max }}"
```

## How it works

Everything runs inside Home Assistant, and nothing is sent anywhere. The solver [HiGHS](https://highs.dev) looks for the cheapest plan for the time that has known prices, at most 36 hours. It counts with losses, wear, the reserve, and the limits of the battery, the inverter and the grid connection. A car is planned before the battery, and is then a part of the load. When there is no valid plan, the sensors say so instead of showing an old one as new.

## More

[WattPlan's site](https://philipplahn.github.io/wattplan-integration/) has examples to paste, also for an automation with more checks and for a card with the plan, and the reference: all formats and options, the learned load, the car, how to send your own data, and what to do when something is wrong.

## A hobby project

WattPlan is a hobby project, free for anyone to use, change and share under the MIT licence. It comes with no warranty and no promise of support or updates, and the repository may be removed at any time. If you depend on it, keep your own copy.

WattPlan only suggests a plan and never controls anything. What you do with the plan, and how your battery or charger is controlled, is your own responsibility.

## Licence

MIT, see [LICENSE](LICENSE).

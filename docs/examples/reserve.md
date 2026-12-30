---
title: Change the reserve
parent: Examples
nav_order: 5
---
<!-- {% raw %} -->

# Change the reserve

A reserve with two levels: a normal one, and a higher one before a storm. A switch chooses between them.

**Charging for a storm only helps if your system has island operation**, which means that the battery can supply the house during a power cut. Many systems cannot do that without extra equipment. If you are unsure, ask your installer.

{: .warning }
> **This does not charge the battery at once.** The plan can wait for hours for a lower price.
>
> If the storm is close, charge now instead: turn off the switch **WattPlan controls the battery** from [The battery follows the plan](battery.md), and charge in the inverter's own app until the battery is full. Turn the switch on again after the storm.

**You need** only WattPlan. Save this as `packages/reserve.yaml`:

```yaml
input_boolean:
  storm_is_coming:
    name: Storm is coming
    icon: mdi:weather-lightning

template:
  - sensor:
      - name: My reserve
        unique_id: my_reserve
        unit_of_measurement: "%"
        state: "{{ 80 if is_state('input_boolean.storm_is_coming', 'on') else 15 }}"
```

Then choose `sensor.my_reserve` as **Reserve** under **Sources** in WattPlan's options, and remove the number under **Fixed reserve**.

## What to change

The two levels, in per cent. The first one is for the storm.

## What happens

WattPlan makes a new plan within a minute or so when the reserve changes. If the battery is below the new level, the plan charges it as soon as it is worth it. The option **Cost below the reserve** decides how much that may cost: with a higher cost, the battery is filled sooner.

The reserve is a part of the plan. It is not a limit in the inverter, so see [The battery follows the plan](battery.md) for how to stop at it.

## Test it

Turn on the switch **Storm is coming**, and look at [the plan](dashboard.md) after a minute. `reason` in `sensor.wattplan_status` says `reserve`.

<!-- {% endraw %} -->

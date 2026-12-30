---
title: What would another schedule cost?
parent: Reference
nav_order: 8
---
<!-- {% raw %} -->

# What would another schedule cost?

`wattplan.evaluate` prices a schedule of your own with the same rules as a plan. It takes `battery_w`, a list of battery powers in W, positive when discharging, and `request` with [the same fields as for a plan](own-data.md). All of them are accepted here, also with **Plan by itself** on. What is not in the request is read from your entities. A car that you have sent to `wattplan.plan` is not used, so send `ev` here too. This prices a battery that rests for two hours:

```yaml
- action: wattplan.evaluate
  data:
    battery_w: "{{ [0] * 8 }}"
  response_variable: wattplan_price
```

The response has the costs, the car and the `schedule`, with [the same names as for a plan](own-data.md), and `violations`: each limit that the schedule breaks, with its `limit`, `start`, `value` and `bound`. It never changes the sensors.

<!-- {% endraw %} -->

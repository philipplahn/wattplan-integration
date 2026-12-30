---
title: Home
nav_order: 1
---
<!-- {% raw %} -->

# WattPlan

WattPlan plans when your home battery should charge, discharge and rest, so that your electricity costs as little as possible. It runs inside Home Assistant, and is for homes with prices that change over the day, with or without solar panels and an electric car.

**WattPlan never controls anything.** It shows a plan as sensors, and your own automations control the equipment.

![A winter day. The battery charges at night and around noon, when the price is low, and covers the house in the morning and the evening, when it is high.](pictures/winter.png)

The prices, the house and the sun in the picture are invented. The plan is WattPlan's own, for a battery of 10 kWh and 5 kW that may go down to 10 %.

## Where to start

1. [Get started](get-started.md): from the installation to the first plan.
2. [Examples](examples.md): prices from Nord Pool or Tibber, an automation for the battery, and more.
3. [The car](car.md), if you have one.

[Reference](reference.md) has all the details, and [When something is wrong](problems.md) the most common messages.

The [README](https://github.com/philipplahn/wattplan-integration#readme) says what WattPlan needs, what has not been tested, and that it is a hobby project without a promise of support.

<!-- {% endraw %} -->

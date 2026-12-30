---
title: Get started
nav_order: 2
---
<!-- {% raw %} -->

# Get started

This takes you from the installation to the first plan. You need Home Assistant 2026.12 or later, a battery with a sensor for its level, and prices for the hours ahead.

## 1. Install

Follow **Install** in the [README](https://github.com/philipplahn/wattplan-integration#install), and restart Home Assistant.

## 2. Prepare the prices

WattPlan needs two sensors: one for what you pay, and one for what you get when you sell. Each has the attribute `plan`, with a price for each time ahead.

- With Nord Pool's prices, use the example [Prices from Nord Pool](examples/nord-pool.md). It makes both.
- With Tibber, use the example [Prices from Tibber](examples/tibber.md).
- With something else, make template sensors as in the [README](https://github.com/philipplahn/wattplan-integration#get-started). The formats are under [Prices and forecasts](reference/prices-and-forecasts.md).

Check them before you go on: open **Developer tools > States**, and look for `plan` among the attributes of each sensor.

## 3. Add WattPlan

Go to **Settings > Devices & services > Add integration** and select **WattPlan**. The form has these parts:

| Part | What to fill in |
|---|---|
| Battery and grid | Your own values, from the data sheets of your battery and inverter and from your main fuse. The numbers that are there are only examples. [What each one means](reference/options.md) |
| When to plan | Leave **Plan by itself** on |
| Sources | The two prices, the battery level, the reserve and the highest charge power. With solar panels, also a solar forecast. [What each one needs](reference/prices-and-forecasts.md) |
| Learn the load | Your power sensors, unless you have a load forecast of your own under **Sources**. WattPlan then [learns how much the house uses](reference/learned-load.md). It needs 2 days of history |
| Car, Advanced | These can stay as they are. The costs suit SEK, so read about [other currencies](reference/options.md#currency) if you have another one |

**The reserve** is the level that the battery must not go below. Type a number, or use an entity to be able to [change it before a storm](examples/reserve.md).

## 4. Look at the plan

`sensor.wattplan_status` becomes `optimal` within a minute. If it says `waiting` or `error`, its attribute `message` says why, and [When something is wrong](problems.md) says what to do.

To see the whole plan, add the [card for the dashboard](examples/dashboard.md). Look at it for a few days before you let anything act on it. Does it charge when the price is low, and is the load about right?

## 5. Let the battery follow it

Nothing happens to the battery until you make an automation for it. Start with [The battery follows the plan](examples/battery.md). There is also a page about [Sigenergy](examples/sigenergy.md).

## Updates
**Restart Home Assistant after every update.** Until then, the old version keeps running. The last plan is still there after the restart, except when you update from a version before 0.8.0.

**Plan by itself** came in 0.9.0. If you have updated from an earlier version, it is off until you turn it on in the options. Then remove the automation that calls `wattplan.plan`. If you have a car, keep it but send [only `ev`](car.md#tell-wattplan-about-the-car).

If you come from [the app](https://github.com/philipplahn/wattplan-app): `wattplan.plan` takes the same fields as `/plan`, and gives the same answer without HTTP or MQTT. There is no action for `/ev/compare`.

<!-- {% endraw %} -->

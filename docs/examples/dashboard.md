---
title: See the plan
parent: Examples
nav_order: 6
---
<!-- {% raw %} -->

# See the plan

A card with the plan for the next 24 hours: the price, what the battery does, and its level at the end of each hour. It only uses what is built into Home Assistant.

**You need** WattPlan, and a buy price with the attribute `plan`, as in [Prices from Nord Pool](nord-pool.md). On your dashboard, select **Edit > Add card > Manual**, and paste this:

```yaml
type: markdown
title: The plan
content: |
  {% set battery = state_attr('sensor.wattplan_battery_power', 'plan') or [] %}
  {% set levels = state_attr('sensor.wattplan_soc', 'plan') or [] %}
  {% set prices = state_attr('sensor.buy_price', 'plan') or [] %}
  {% set this_hour = now().replace(minute=0, second=0, microsecond=0) %}
  {% if battery %}
  | Time | Price | Battery | Level |
  |:-----|------:|:--------|------:|
  {%- for i in range(24) %}
    {%- set start = this_hour + timedelta(hours=i) %}
    {%- set hour = namespace(watts=[], prices=[], level='') %}
    {%- for row in battery if start <= as_datetime(row.start) < start + timedelta(hours=1) %}
      {%- set hour.watts = hour.watts + [row.value] %}
    {%- endfor %}
    {%- for row in levels if start <= as_datetime(row.start) < start + timedelta(hours=1) %}
      {%- set hour.level = row.value | round %}
    {%- endfor %}
    {%- for row in prices if start <= as_datetime(row.start) < start + timedelta(hours=1) %}
      {%- set hour.prices = hour.prices + [row.value] %}
    {%- endfor %}
    {%- if hour.watts %}
      {%- set kw = (average(hour.watts) / 1000) | round(1) %}
      {%- set price = average(hour.prices) | round(2) if hour.prices else '' %}
      {%- set does = 'rest' if kw == 0 else ('charge' if kw < 0 else 'discharge') %}
  | {{ start.strftime('%H:%M') }} | {{ price }} | {{ does }} {{ kw | abs if kw else '' }} | {{ hour.level }} % |
    {%- endif %}
  {%- endfor %}

  The price is per kWh, and the battery's power is the average of the hour in kW.
  {% else %}
  There is no plan: {{ state_attr('sensor.wattplan_status', 'message') }}
  {% endif %}
```

## What to change

`sensor.buy_price`, if your sensor has another name.

## A chart

Home Assistant's own cards for history and statistics only show what has been, and not the plan in the attribute `plan`. For a chart of the hours ahead, you need a card that can read a list from an attribute. ApexCharts Card is one. It is made by others, has to be installed separately, and is not tested with WattPlan.

## Test it

Compare the first row with `sensor.wattplan_battery_power`. They can differ a little, since the row is for all of the hour.

<!-- {% endraw %} -->

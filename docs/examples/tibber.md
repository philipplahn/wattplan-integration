---
title: Prices from Tibber
parent: Examples
nav_order: 2
---
<!-- {% raw %} -->

# Prices from Tibber

A sensor for what you pay, with the attribute `plan`, from Home Assistant's own Tibber integration. Another one, `sensor.tibber_prices`, keeps what was fetched last.

**You need** the [Tibber](https://www.home-assistant.io/integrations/tibber/) integration, and an electricity contract with Tibber.

Save this as `packages/prices.yaml`:

```yaml
template:
  # The prices as they were fetched last, for the sensor below.
  - triggers:
      - trigger: time_pattern
        minutes: "/15"
      - trigger: homeassistant
        event: start
      - trigger: event
        event_type: event_template_reloaded
    actions:
      - action: tibber.get_prices
        data:
          start: "{{ today_at() }}"
          end: "{{ today_at() + timedelta(days=2) }}"
        response_variable: tibber
        continue_on_error: true
      - variables:
          rows: "{{ tibber.prices.values() | first if tibber is defined else [] }}"
    sensor:
      - name: Tibber prices
        unique_id: my_tibber_prices
        device_class: timestamp
        conditions: "{{ rows | count > 1 }}"
        state: "{{ now() }}"
        attributes:
          # The last price is as long as the one before it.
          until: >
            {% set last = as_datetime(rows[-1].start_time) %}
            {{ last + (last - as_datetime(rows[-2].start_time)) }}
          rows: >
            {% set found = namespace(rows=[]) %}
            {% for row in rows %}
              {% set found.rows = found.rows + [{'start': row.start_time, 'price': row.price}] %}
            {% endfor %}
            {{ found.rows }}

  - variables:
      grid_fee: 0.80  # per kWh, with everything that is not on the bill from Tibber
    sensor:
      - name: Buy price
        unique_id: my_buy_price
        unit_of_measurement: SEK/kWh
        availability: "{{ now().timestamp() < as_timestamp(state_attr('sensor.tibber_prices', 'until'), 0) }}"
        state: >
          {% set rows = state_attr('sensor.tibber_prices', 'rows') or [] %}
          {% set begun = rows | map(attribute='start') | map('as_datetime')
             | select('<=', now()) | list | count %}
          {% set row = rows[[begun - 1, 0] | max] %}
          {{ (row.price + grid_fee) | round(4) }}
        attributes:
          plan: >
            {% set found = namespace(rows=[]) %}
            {% for row in state_attr('sensor.tibber_prices', 'rows') or [] %}
              {% set value = (row.price + grid_fee) | round(4) %}
              {% set found.rows = found.rows + [{'start': row.start, 'value': value}] %}
            {% endfor %}
            {{ found.rows }}
```

## What to change

- `grid_fee`. The number is invented. Tibber's price has tax and its own fees in it, but not what you pay to the grid company.
- `SEK/kWh`, if you have another currency.
- If you have several homes in Tibber, replace `tibber.prices.values() | first` with `tibber.prices['The name of the home']`.

## The sell price

Tibber's action only gives the price that you pay, with tax. What you get when you sell is usually close to the price without tax, so make that sensor from [Nord Pool's prices](nord-pool.md), in a file of its own: remove `Buy price` from that example, and set `sell_extra`. If you get a fixed price, or nothing, make a sensor with the same times and that value:

```yaml
template:
  - sensor:
      - name: Sell price
        unique_id: my_sell_price
        unit_of_measurement: SEK/kWh
        availability: "{{ has_value('sensor.buy_price') }}"
        state: "0.60"
        attributes:
          plan: >
            {% set found = namespace(rows=[]) %}
            {% for row in state_attr('sensor.buy_price', 'plan') or [] %}
              {% set found.rows = found.rows + [{'start': row.start, 'value': 0.60}] %}
            {% endfor %}
            {{ found.rows }}
```

## Tomorrow's prices

They are published in the early afternoon. Until then, the plan reaches to midnight, and that is not an error. WattPlan makes a longer plan by itself when they arrive. If Tibber cannot be reached, the sensor keeps the prices that it has. It becomes unavailable when the last known price has ended.

## Test it

1. Under **Developer tools > States**, `sensor.buy_price` has a price now, and a list in `plan`.
2. Compare it with the price in Tibber's app, plus your grid fee.
3. Choose it under **Sources** in WattPlan's options.

<!-- {% endraw %} -->

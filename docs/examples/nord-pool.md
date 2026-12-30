---
title: Prices from Nord Pool
parent: Examples
nav_order: 1
---
<!-- {% raw %} -->

# Prices from Nord Pool

Two sensors with the attribute `plan`: what you pay, and what you get when you sell. A third one, `sensor.nord_pool_prices`, keeps what was fetched last. They use Home Assistant's own Nord Pool integration.

**You need** the [Nord Pool](https://www.home-assistant.io/integrations/nordpool/) integration, set up with your area and your currency. The currency must be the same as in Home Assistant's own settings.

Save this as `packages/prices.yaml`:

```yaml
template:
  # The prices as they were fetched last, for the two sensors below.
  - triggers:
      - trigger: time_pattern
        minutes: "/15"
      - trigger: homeassistant
        event: start
      - trigger: event
        event_type: event_template_reloaded
    actions:
      - variables:
          area: SE3
          current_price: sensor.nord_pool_se3_current_price
          hours_ahead: 0  # of Central European Time: 1 in Finland, -1 in Portugal
          first_day: "{{ (now() - timedelta(hours=hours_ahead)).date() }}"
          last_day: >
            {% set time = now() - timedelta(hours=hours_ahead) %}
            {{ (time + timedelta(days=1 if time.hour >= 13 else 0)).date() }}
      - action: nordpool.get_prices_for_date
        data:
          config_entry: "{{ config_entry_id(current_price) }}"
          date: "{{ first_day }}"
          areas: "{{ area }}"
        response_variable: today
        continue_on_error: true
      - action: nordpool.get_prices_for_date
        data:
          config_entry: "{{ config_entry_id(current_price) }}"
          date: "{{ last_day }}"
          areas: "{{ area }}"
        response_variable: tomorrow
        continue_on_error: true
      - variables:
          rows: >
            {% if today is defined and tomorrow is defined and today[area] %}
              {{ today[area] + (tomorrow[area] if last_day != first_day else []) }}
            {% else %}{{ [] }}{% endif %}
    sensor:
      - name: Nord Pool prices
        unique_id: my_nord_pool_prices
        device_class: timestamp
        conditions: "{{ rows | count > 0 }}"
        state: "{{ now() }}"
        attributes:
          until: "{{ rows[-1].end }}"
          rows: >
            {% set found = namespace(rows=[]) %}
            {% for row in rows %}
              {% set found.rows = found.rows + [{'start': row.start, 'price': row.price / 1000}] %}
            {% endfor %}
            {{ found.rows }}

  - variables:
      markup: 0.05      # your supplier's, per kWh, without tax
      tax: 0.25         # 0.25 is 25 %, on the price and the markup
      grid_fee: 0.80    # per kWh, with everything included
      sell_extra: 0.00  # what you get on top of the price when you sell, per kWh
    sensor:
      - name: Buy price
        unique_id: my_buy_price
        unit_of_measurement: SEK/kWh
        availability: "{{ now().timestamp() < as_timestamp(state_attr('sensor.nord_pool_prices', 'until'), 0) }}"
        state: >
          {% set rows = state_attr('sensor.nord_pool_prices', 'rows') or [] %}
          {% set begun = rows | map(attribute='start') | map('as_datetime')
             | select('<=', now()) | list | count %}
          {% set row = rows[[begun - 1, 0] | max] %}
          {{ ((row.price + markup) * (1 + tax) + grid_fee) | round(4) }}
        attributes:
          plan: >
            {% set found = namespace(rows=[]) %}
            {% for row in state_attr('sensor.nord_pool_prices', 'rows') or [] %}
              {% set value = ((row.price + markup) * (1 + tax) + grid_fee) | round(4) %}
              {% set found.rows = found.rows + [{'start': row.start, 'value': value}] %}
            {% endfor %}
            {{ found.rows }}
      - name: Sell price
        unique_id: my_sell_price
        unit_of_measurement: SEK/kWh
        availability: "{{ now().timestamp() < as_timestamp(state_attr('sensor.nord_pool_prices', 'until'), 0) }}"
        state: >
          {% set rows = state_attr('sensor.nord_pool_prices', 'rows') or [] %}
          {% set begun = rows | map(attribute='start') | map('as_datetime')
             | select('<=', now()) | list | count %}
          {% set row = rows[[begun - 1, 0] | max] %}
          {{ (row.price + sell_extra) | round(4) }}
        attributes:
          plan: >
            {% set found = namespace(rows=[]) %}
            {% for row in state_attr('sensor.nord_pool_prices', 'rows') or [] %}
              {% set value = (row.price + sell_extra) | round(4) %}
              {% set found.rows = found.rows + [{'start': row.start, 'value': value}] %}
            {% endfor %}
            {{ found.rows }}
```

## What to change

- `area`, and `current_price` to the sensor **Current price** of your Nord Pool integration.
- `markup`, `tax`, `grid_fee` and `sell_extra`. The numbers are invented. Look at your bills, and remember energy tax and other fees per kWh. A fee per month does not belong here.
- `SEK/kWh` in both sensors, if you have another currency.

## Tomorrow's prices

They are published in the early afternoon. Until then, the plan reaches to midnight, and that is not an error. WattPlan makes a longer plan by itself when they arrive.

If Nord Pool cannot be reached, the sensors keep the prices that they have. They become unavailable when the last known price has ended.

## Test it

1. Under **Developer tools > States**, `sensor.buy_price` and `sensor.sell_price` have a price now, and a list in `plan`.
2. Compare the price now with your supplier's.
3. Choose them under **Sources** in WattPlan's options.

<!-- {% endraw %} -->

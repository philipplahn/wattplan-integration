---
title: Tell me when there is no plan
parent: Examples
nav_order: 4
---
<!-- {% raw %} -->

# Tell me when there is no plan

A notification when WattPlan has not had a good plan for 20 minutes, with the reason in the text.

**You need** only WattPlan. Save this as `packages/no_plan.yaml`:

```yaml
template:
  - binary_sensor:
      - name: WattPlan has no plan
        unique_id: wattplan_has_no_plan
        device_class: problem
        delay_on: "00:20:00"
        state: "{{ states('sensor.wattplan_status') not in ['optimal', 'feasible'] }}"

automation:
  - alias: Tell me when there is no plan
    id: tell_me_when_there_is_no_plan
    triggers:
      - trigger: state
        entity_id: binary_sensor.wattplan_has_no_plan
        to: "on"
    actions:
      - action: persistent_notification.create
        data:
          title: WattPlan has no plan
          message: >
            The status is {{ states('sensor.wattplan_status') }}.
            {{ state_attr('sensor.wattplan_status', 'message') or 'There is no message.' }}
          notification_id: wattplan_no_plan
```

## What to change

`persistent_notification.create` shows the message inside Home Assistant. To get it on your phone, use the action of the app instead, such as `notify.mobile_app_my_phone`, and remove `notification_id`.

## How it works

The time is in a sensor of its own, and not in the automation, so that it is also counted from a restart. A change between `error` and `stale` does not start it again.

## Test it

Disable WattPlan under **Settings > Devices & services**, and wait 20 minutes. Then enable it again.

<!-- {% endraw %} -->

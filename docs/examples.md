---
title: Examples
nav_order: 3
---
<!-- {% raw %} -->

# Examples

All entity names are invented, except those that start with `wattplan_` or belong to an integration that the example is about. Replace them with your own.

## Where to paste the YAML

- **An automation** that starts with `alias:` goes in **Settings > Automations & scenes > Create automation > Edit in YAML**.
- **Everything else** goes in a file. Make a folder `packages` next to your `configuration.yaml`, and save each example there under a name of its own, such as `packages/prices.yaml`. Add these lines to `configuration.yaml` once. If there already is a line with `homeassistant:`, put the last two below it:

```yaml
homeassistant:
  packages: !include_dir_named packages
```

Check the files under **Developer tools > YAML > Check configuration**, and restart Home Assistant.

<!-- {% endraw %} -->

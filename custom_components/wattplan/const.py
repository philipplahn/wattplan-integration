"""Names, and what the form needs to know that Settings does not say."""

DOMAIN = "wattplan"
DEFAULT_NAME = "WattPlan"

# The sections of the form, and the unit of each option. Defaults and limits come from Settings,
# and the display names from the translations.
SECTIONS: dict[str, dict[str, str | None]] = {
    "battery_and_grid": {
        "battery_capacity_wh": "Wh",
        "charge_efficiency": None,
        "discharge_efficiency": None,
        "max_discharge_w": "W",
        "soc_max": None,
        "max_import_w": "W",
        "max_export_w": "W",
        "inverter_max_w": "W",
    },
    "car": {
        "ev_max_power_w": "W",
        "ev_min_power_w": "W",
        "ev_keep_charging_margin": "{currency}/kWh",
    },
    "advanced": {
        "wear_cost_per_kwh": "{currency}/kWh",
        "min_battery_power_w": "W",
        "power_change_cost": "{currency}/kW",
        "reserve_shortfall_cost": "{currency}/kWh/h",
        "mip_gap": None,
        "mip_gap_abs": "{currency}",
        "solver_timeout_s": "s",
    },
}
COLLAPSED = "advanced"

STORAGE_VERSION = 1

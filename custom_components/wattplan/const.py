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

# Where to read what is not in a request. Both the section in the form and the key in the entry's
# options. The fields are those of the model Sources, and each is an entity or a number.
SOURCES = "sources"
_SERIES = ("sensor",)
_NUMBER = ("sensor", "input_number", "number")
SOURCE_DOMAINS = {
    "buy_price": _SERIES,
    "sell_price": _SERIES,
    "load": _SERIES,
    "solar": _SERIES,
    "solar_correction": _NUMBER,
    "battery_level": _NUMBER,
    "reserve": _NUMBER,
    "charge_power": _NUMBER,
    "discharge_power": _NUMBER,
}
SOURCE_UNITS = {"reserve_percent": "%", "max_charge_w": "W"}

# The sensors to learn the load from. Used in the same way as SOURCES, and the fields are those of
# the model HouseSensors.
HOUSE = "house"
ENTITIES_BEFORE = "car"  # the section that comes after both of them

# If WattPlan plans by itself. Both the section in the form and the key in the entry's options, with
# the fields of Planning.
PLANNING = "planning"

STORAGE_VERSION = 1

# Not the app's text: here the traceback is in Home Assistant's own log.
INTERNAL_ERROR = "Internal error, see the Home Assistant log"

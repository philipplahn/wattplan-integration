"""One form, used for setup and for later changes."""

from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    Selector,
    SelectSelector,
    SelectSelectorConfig,
)
from homeassistant.helpers.translation import async_get_translations
from pydantic import ValidationError

from .const import (
    COLLAPSED,
    DEFAULT_NAME,
    DOMAIN,
    ENTITIES_BEFORE,
    HOUSE,
    PLANNING,
    SECTIONS,
    SOURCE_DOMAINS,
    SOURCE_UNITS,
    SOURCES,
)
from .coordinator import build_house, build_planning, build_settings, build_sources
from .core.models import HouseSensors, Planning, Settings, Sources
from .core.sources import POWER_UNITS, READING_COUNTS
from .load_forecast import async_find_faults


class ShownLimits(NumberSelector):
    """The form shows the limits, but Settings refuses the values.

    Home Assistant can only show an error from a selector in a section as a general error.
    """

    def __call__(self, data: Any) -> float:
        return vol.Coerce(float)(data)


# In a section, Home Assistant sends a field that the user has emptied as empty text.
class OptionalNumber(ShownLimits):
    def __call__(self, data: Any) -> float | None:
        return None if data in ("", None) else super().__call__(data)


class OptionalEntity(EntitySelector):
    def __call__(self, data: Any) -> str | list[str] | None:
        return None if data in ("", None) else super().__call__(data)


class OptionalChoice(SelectSelector):
    def __call__(self, data: Any) -> str | None:
        return None if data in ("", None) else super().__call__(data)


class Problem(NamedTuple):
    """The first option that cannot be used."""

    section: str
    error: str  # a key in the translations
    placeholders: dict[str, str]


def _unit(hass: HomeAssistant, name: str) -> str:
    units = {name: unit for options in SECTIONS.values() for name, unit in options.items()}
    units |= SOURCE_UNITS
    return (units[name] or "").format(currency=hass.config.currency)


def _selector(hass: HomeAssistant, name: str) -> NumberSelector:
    config = NumberSelectorConfig(mode=NumberSelectorMode.BOX, step="any")
    if unit := _unit(hass, name):
        config["unit_of_measurement"] = unit
    for rule in Settings.model_fields[name].metadata:
        for kind, limit in (("ge", "min"), ("gt", "min"), ("le", "max"), ("lt", "max")):
            if (value := getattr(rule, kind, None)) is not None:
                config[limit] = value
    return ShownLimits(config)


def _source_selector(name: str) -> EntitySelector | NumberSelector:
    if name in SOURCE_DOMAINS:
        return OptionalEntity(
            EntitySelectorConfig(domain=list(SOURCE_DOMAINS[name]), multiple=name == "solar")
        )
    config = NumberSelectorConfig(
        mode=NumberSelectorMode.BOX, step="any", unit_of_measurement=SOURCE_UNITS[name]
    )
    limits = Sources.model_json_schema()["properties"][name]["anyOf"][0]
    return OptionalNumber(config | {"min": limits["minimum"], "max": limits["maximum"]})


def _house_selector(name: str) -> EntitySelector | SelectSelector:
    if name == "battery_power_positive":
        return OptionalChoice(
            SelectSelectorConfig(options=["charging", "discharging"], translation_key=name)
        )
    domain = "weather" if name == "weather" else "sensor"
    return OptionalEntity(
        EntitySelectorConfig(domain=domain, multiple=name in ("solar_power", "car_power"))
    )


def _optional_fields(
    model: type[Sources | HouseSensors], selector: Callable[[str], Selector], values: Any
) -> section:
    """Suggested values and not defaults, because a default comes back when it is removed."""
    values = values if isinstance(values, Mapping) else {}
    fields = {
        vol.Optional(name, description={"suggested_value": values.get(name)}): selector(name)
        for name in model.model_fields
    }
    return section(vol.Schema(fields), {"collapsed": False})


def _planning_fields(values: Any, *, is_new: bool) -> section:
    """On for a new setup. Without a saved value, as before 0.9.0, it is off."""
    values = values if isinstance(values, Mapping) else {}
    by_itself = values.get("by_itself", is_new) is True
    fields = {vol.Required("by_itself", default=by_itself): BooleanSelector()}
    return section(vol.Schema(fields), {"collapsed": False})


def _fields(
    hass: HomeAssistant, values: Mapping[str, Any], problem: Problem | None, *, is_new: bool
) -> dict:
    """The sections, filled in with these values, or else the defaults."""
    fields = {}
    for key, options in SECTIONS.items():
        if key == ENTITIES_BEFORE:
            fields[vol.Required(PLANNING)] = _planning_fields(values.get(PLANNING), is_new=is_new)
            fields[vol.Optional(SOURCES)] = _optional_fields(
                Sources, _source_selector, values.get(SOURCES)
            )
            fields[vol.Optional(HOUSE)] = _optional_fields(
                HouseSensors, _house_selector, values.get(HOUSE)
            )
        numbers = {
            vol.Required(
                name, default=values.get(name, Settings.model_fields[name].default)
            ): _selector(hass, name)
            for name in options
        }
        collapsed = key == COLLAPSED and (problem is None or problem.section != key)
        fields[vol.Required(key)] = section(vol.Schema(numbers), {"collapsed": collapsed})
    return fields


def _options(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """As they are saved: the options of Settings, and the entities that are filled in."""
    found = {name: user_input[key][name] for key, options in SECTIONS.items() for name in options}
    for key in (SOURCES, HOUSE):
        fields = user_input.get(key, {}).items()
        if chosen := {name: value for name, value in fields if value not in (None, [])}:
            found[key] = chosen
    return found | {PLANNING: dict(user_input[PLANNING])}


def _wrong_power(hass: HomeAssistant, sources: Sources) -> tuple[str, str, str | None] | None:
    """The first field, its entity and the unit, if that is not one for power.

    An entity that is not there yet, or has no value and no unit, may still be right.
    """
    for name in READING_COUNTS:
        entity_id = getattr(sources, name)
        if entity_id is None or (state := hass.states.get(entity_id)) is None:
            continue
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if unit is None and state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            continue
        if unit not in POWER_UNITS:
            return name, entity_id, unit
    return None


async def _find_problem(hass: HomeAssistant, options: Mapping[str, Any]) -> Problem | None:
    key_of = {name: key for key, options in SECTIONS.items() for name in options}
    key_of |= dict.fromkeys(Sources.model_fields, SOURCES)
    key_of |= dict.fromkeys(HouseSensors.model_fields, HOUSE)
    key_of |= dict.fromkeys(Planning.model_fields, PLANNING)
    first, missing, wrong_power, faults = None, None, None, {}
    try:
        build_settings(hass, options)
        sources, house = build_sources(options), build_house(options)
        planning = build_planning(options)
    except ValidationError as err:
        first = err.errors()[0]
    else:
        missing = planning.missing(sources, house)
        if missing is None:
            wrong_power = _wrong_power(hass, sources)
        if missing is None and wrong_power is None and house.learns:
            faults = await async_find_faults(hass, house)
        if missing is None and wrong_power is None and not faults:
            return None

    texts = await async_get_translations(hass, hass.config.language, "config", {DOMAIN})

    def display_name(name: str) -> str:
        key = f"component.{DOMAIN}.config.step.user.sections.{key_of[name]}.data.{name}"
        return texts.get(key, name)

    def with_unit(value: float) -> str:
        number = int(value) if value == int(value) else value
        return f"{number} {_unit(hass, name)}".strip()

    if missing is not None:
        kind = "missing_load" if missing == "load" else "missing"
        return Problem(
            SOURCES, kind, {"field": display_name(missing), "option": display_name("by_itself")}
        )

    if wrong_power is not None:
        name, entity_id, unit = wrong_power
        placeholders = {"field": display_name(name), "entity": entity_id, "unit": unit or ""}
        return Problem(SOURCES, "not_power" if unit else "no_unit", placeholders)

    if first is None:
        name, entity_id = next(both for both in house.with_statistics if both[1] in faults)
        fault = faults[entity_id]
        placeholders = {"field": display_name(name), "entity": entity_id, "unit": fault.unit}
        return Problem(HOUSE, fault.kind, placeholders)

    if not first["loc"]:  # about several of the sensors to learn from
        names = {"total": "house_power", "field": "grid_import_power", "other": "grid_export_power"}
        names |= first.get("ctx", {})
        entity_id = names.pop("entity", "")
        placeholders = {key: display_name(name) for key, name in names.items()}
        return Problem(HOUSE, first["type"], placeholders | {"entity": entity_id})

    name, kind = first["loc"][0], first["type"]
    placeholders = {"field": display_name(name)}
    limits = {"greater_than": "gt", "greater_than_equal": "ge", "less_than": "lt"}
    limits["less_than_equal"] = "le"
    if kind in limits:
        placeholders["limit"] = with_unit(first["ctx"][limits[kind]])
    elif name == "ev_min_power_w" and kind == "value_error":
        kind = "above_other"
        placeholders["other"] = display_name("ev_max_power_w")
        placeholders["limit"] = with_unit(options["ev_max_power_w"])
    elif name == "reserve_percent" and kind == "value_error":
        kind = "one_of_two"
        placeholders["other"] = display_name("reserve")
    elif name == "grid_export_power" and kind == "value_error":
        kind = "both"
        placeholders["other"] = display_name("grid_import_power")
    elif name == "battery_power_positive" and kind == "value_error":
        kind = "sign"
        placeholders["other"] = display_name("battery_power")
    elif name in ("solar", "solar_power", "car_power") and kind == "value_error":
        kind = "twice"
    else:
        kind = "invalid"
    return Problem(key_of[name], kind, placeholders)


def _error_arguments(problem: Problem | None) -> dict[str, Any]:
    """On the section, because Home Assistant does not show errors on the fields inside one.

    The section can be out of view, so there is a line at the top of the form too.
    """
    if problem is None:
        return {}
    return {
        "errors": {"base": "check_section", problem.section: problem.error},
        "description_placeholders": problem.placeholders,
    }


class WattPlanConfigFlow(ConfigFlow, domain=DOMAIN):
    """Asks for the name too. Home Assistant can change it later."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return WattPlanOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        name, values, problem = DEFAULT_NAME, {}, None
        if user_input is not None:
            name, values = user_input["name"].strip() or DEFAULT_NAME, _options(user_input)
            problem = await _find_problem(self.hass, values)
            if problem is None:
                return self.async_create_entry(title=name, data={}, options=values)
        schema = {
            vol.Required("name", default=name): str,
            **_fields(self.hass, values, problem, is_new=True),
        }
        return self.async_show_form(
            step_id="user", data_schema=vol.Schema(schema), **_error_arguments(problem)
        )


class WattPlanOptionsFlow(OptionsFlowWithReload):
    """Also works when the saved options stopped WattPlan from loading."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        values, problem = self.config_entry.options, None
        if user_input is not None:
            values = _options(user_input)
            problem = await _find_problem(self.hass, values)
            if problem is None:
                return self.async_create_entry(data=values)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(_fields(self.hass, values, problem, is_new=False)),
            **_error_arguments(problem),
        )

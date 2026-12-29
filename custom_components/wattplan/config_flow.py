"""One form, used for setup and for later changes."""

from collections.abc import Mapping
from typing import Any, NamedTuple

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import NumberSelector, NumberSelectorConfig, NumberSelectorMode
from homeassistant.helpers.translation import async_get_translations
from pydantic import ValidationError

from .const import COLLAPSED, DEFAULT_NAME, DOMAIN, SECTIONS
from .coordinator import build_settings
from .core.models import Settings


class ShownLimits(NumberSelector):
    """The form shows the limits, but Settings refuses the values.

    Home Assistant can only show an error from a selector in a section as a general error.
    """

    def __call__(self, data: Any) -> float:
        return vol.Coerce(float)(data)


class Problem(NamedTuple):
    """The first option that Settings refused."""

    section: str
    error: str  # a key in the translations
    placeholders: dict[str, str]


def _unit(hass: HomeAssistant, name: str) -> str:
    units = {name: unit for options in SECTIONS.values() for name, unit in options.items()}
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


def _fields(hass: HomeAssistant, values: Mapping[str, Any], problem: Problem | None) -> dict:
    """The sections, filled in with these values, or else the defaults."""
    fields = {}
    for key, options in SECTIONS.items():
        numbers = {
            vol.Required(
                name, default=values.get(name, Settings.model_fields[name].default)
            ): _selector(hass, name)
            for name in options
        }
        collapsed = key == COLLAPSED and (problem is None or problem.section != key)
        fields[vol.Required(key)] = section(vol.Schema(numbers), {"collapsed": collapsed})
    return fields


def _options(user_input: Mapping[str, Any]) -> dict[str, float]:
    return {name: user_input[key][name] for key, options in SECTIONS.items() for name in options}


async def _find_problem(hass: HomeAssistant, options: Mapping[str, float]) -> Problem | None:
    try:
        build_settings(hass, options)
    except ValidationError as err:
        first = err.errors()[0]
    else:
        return None

    texts = await async_get_translations(hass, hass.config.language, "config", {DOMAIN})
    key_of = {name: key for key, options in SECTIONS.items() for name in options}

    def display_name(name: str) -> str:
        key = f"component.{DOMAIN}.config.step.user.sections.{key_of[name]}.data.{name}"
        return texts.get(key, name)

    def with_unit(value: float) -> str:
        number = int(value) if value == int(value) else value
        return f"{number} {_unit(hass, name)}".strip()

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
        schema = {vol.Required("name", default=name): str, **_fields(self.hass, values, problem)}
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
            data_schema=vol.Schema(_fields(self.hass, values, problem)),
            **_error_arguments(problem),
        )

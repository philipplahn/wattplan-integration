"""WattPlan: the cheapest schedule for a home battery. It plans, it never controls."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from pydantic import ValidationError

from .const import DOMAIN
from .coordinator import Coordinator, WattPlanConfigEntry, plan_store
from .core.models import explain_errors
from .load_forecast import load_store
from .services import async_register_actions

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.SENSOR]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_register_actions(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: WattPlanConfigEntry) -> bool:
    try:
        coordinator = Coordinator(hass, entry)
    except ValidationError as err:  # saved by another version, with other rules
        problem, _ = explain_errors((item["loc"], item["msg"]) for item in err.errors())
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="invalid_options",
            translation_placeholders={"problem": problem},
        ) from None
    entry.runtime_data = coordinator
    await coordinator.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WattPlanConfigEntry) -> bool:
    # First, so that a plan that is being made reaches the sensors and the file.
    await entry.runtime_data.async_stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: WattPlanConfigEntry) -> None:
    await plan_store(hass, entry).async_remove()
    await load_store(hass, entry).async_remove()

"""Solar forecasts that an integration only gives to the energy dashboard, as Forecast.Solar does.

Each answer is the whole curve of a config entry, however many of its entities are chosen. Nothing
is fetched from the internet here: the integrations answer with what they have.
"""

import asyncio
import logging
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration

from .core.series import has_known_format
from .core.sources import COUNTED, EntityState, SourceReader, read_power

_LOGGER = logging.getLogger(__name__)

LONGEST_WAIT = 10  # seconds


class SolarCurves:
    def __init__(self, hass: HomeAssistant, entity_ids: list[str], reader: SourceReader) -> None:
        self._hass = hass
        self._entity_ids = entity_ids
        self._reader = reader
        # By config entry, because the attributes are gone while an entity is unavailable.
        self._with_curve: set[str] = set()
        self._with_attribute: set[str] = set()
        self._failed: set[str] = set()  # those that are in the log

    async def async_read(self) -> dict[str, EntityState]:
        """What to use instead of the states of some of the entities, by entity ID."""
        registry = er.async_get(self._hass)
        chosen: dict[str, list[str]] = {}
        for entity_id in self._entity_ids:
            if (found := registry.async_get(entity_id)) and found.config_entry_id:
                chosen.setdefault(found.config_entry_id, []).append(entity_id)
        curves: dict[str, EntityState] = {}
        fetches = []
        for entry_id, ids in chosen.items():
            states = [state for id_ in ids if (state := self._hass.states.get(id_))]
            # Never both ways for one config entry, or its forecast could be counted twice.
            if entry_id not in self._with_attribute and any(
                has_known_format(state.attributes) for state in states
            ):
                self._with_attribute.add(entry_id)
                if entry_id in self._with_curve:
                    self._reader.forget_solar(ids)
            if entry_id in self._with_attribute:
                continue
            if any(x.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN) for x in states):
                fetches.append(self._async_read_entry(entry_id, ids))
            elif entry_id in self._with_curve:  # go on with the last one
                curves |= dict.fromkeys(ids[1:], COUNTED)
        if fetches:
            for found in await asyncio.gather(*fetches):
                curves |= found
        return curves

    async def _async_read_entry(self, entry_id: str, ids: list[str]) -> dict[str, EntityState]:
        """The curve belongs to the first entity. Nothing if the integration never has any."""
        curve = EntityState("", {"wh_hours": None})
        try:
            async with asyncio.timeout(LONGEST_WAIT):
                entry = self._hass.config_entries.async_get_known_entry(entry_id)
                integration = await async_get_integration(self._hass, entry.domain)
                if not integration.platforms_exists(["energy"]):
                    return {}
                platform = await integration.async_get_platform("energy")
                if not hasattr(platform, "async_get_solar_forecast"):
                    return {}
                self._with_curve.add(entry_id)
                answer: Any = await platform.async_get_solar_forecast(self._hass, entry_id)
            found = EntityState("", {"wh_hours": answer["wh_hours"]})
            read_power(found)  # raises if it cannot be used
            curve = found
            self._failed.discard(entry_id)
        # Whatever another integration does, there must be a plan. It can also have cancelled
        # something that it waited for itself.
        except (Exception, asyncio.CancelledError) as err:
            if asyncio.current_task().cancelling():
                raise  # this task is the one that is cancelled
            if entry_id not in self._failed:
                self._failed.add(entry_id)
                _LOGGER.warning("No solar forecast for %s from its integration: %r", ids[0], err)
        return {ids[0]: curve, **dict.fromkeys(ids[1:], COUNTED)}

"""The same six sensors as the app has, and the learned load forecast. What they say is decided in
core/sensors.py."""

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify

from .const import DOMAIN
from .coordinator import WattPlanConfigEntry
from .core import __version__
from .core.sensors import STATUSES, SensorView
from .load_forecast import LOAD_FORECAST

PARALLEL_UPDATES = 0


def _power(key: str) -> SensorEntityDescription:
    return SensorEntityDescription(
        key=key,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    )


# In the order they are written, with status last.
SENSORS = (
    _power("battery_power"),
    _power("grid_power"),
    # No device class "battery": it is a plan, not the state of a real battery.
    SensorEntityDescription(
        key="soc",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="cost", device_class=SensorDeviceClass.MONETARY, suggested_display_precision=2
    ),
    _power("ev_power"),
    SensorEntityDescription(key="status", device_class=SensorDeviceClass.ENUM, options=STATUSES),
)


def entity_id_prefix(name: str) -> str:
    """Every entity ID starts with wattplan_, whatever the entry is called."""
    slug = slugify(name)
    return slug if slug == DOMAIN or slug.startswith(f"{DOMAIN}_") else f"{DOMAIN}_{slug}"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WattPlanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    currency = hass.config.currency
    async_add_entities(WattPlanSensor(entry, description, currency) for description in SENSORS)
    if entry.runtime_data.forecaster is not None:
        async_add_entities([LoadForecastSensor(entry, _power(LOAD_FORECAST), currency)])


class WattPlanSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    # A long plan can pass the recorder's limit, and then no attributes at all are stored.
    _unrecorded_attributes = frozenset({"plan"})

    def __init__(
        self, entry: WattPlanConfigEntry, description: SensorEntityDescription, currency: str
    ) -> None:
        self.entity_description = description
        self._coordinator = entry.runtime_data
        self._view: SensorView | None = None
        key = description.key
        # In English in every language. Only used the first time: then the registry decides.
        self.entity_id = f"sensor.{entity_id_prefix(entry.title)}_{key}"
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        if key == "cost":
            self._attr_native_unit_of_measurement = currency
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            entry_type=DeviceEntryType.SERVICE,
            sw_version=__version__,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            self._coordinator.async_add_sensor(self.entity_description.key, self._show)
        )

    @callback
    def _show(self, view: SensorView, always: bool) -> None:
        """State and attributes together. `always`: a change event even if they are the same."""
        if view == self._view and not always:
            return
        self._view = view
        self._attr_available = view.state is not None
        self._attr_native_value = view.state
        self._attr_extra_state_attributes = view.attributes or {}
        self._attr_force_update = always
        self.async_write_ha_state()
        self._attr_force_update = False


class LoadForecastSensor(WattPlanSensor):
    """Only there when the user has chosen sensors to learn from."""

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._coordinator.forecaster.async_add_sensor(self._show))

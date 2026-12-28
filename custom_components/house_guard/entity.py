"""What the switch and the sensors share."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .engine import SIGNAL_UPDATE, HouseGuardEngine


class HouseGuardEntity(Entity):
    """Follows the engine."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, engine: HouseGuardEngine, entry_id: str, key: str) -> None:
        """Keep the engine."""
        self._engine = engine
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={(DOMAIN, entry_id)},
            name="House Guard",
        )

    async def async_added_to_hass(self) -> None:
        """Follow changes."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_UPDATE, self.async_write_ha_state
            )
        )

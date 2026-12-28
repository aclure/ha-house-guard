"""The House Guard switch, for dashboards and automations."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .engine import HouseGuardEngine
from .entity import HouseGuardEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[HouseGuardEngine],
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the switch."""
    async_add_entities(
        [HouseGuardSwitch(entry.runtime_data, entry.entry_id, "house_guard")]
    )


class HouseGuardSwitch(HouseGuardEntity, SwitchEntity):
    """Turns House Guard on and off."""

    _attr_name = None

    @property
    def is_on(self) -> bool:
        """Return whether House Guard is on."""
        return self._engine.active

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        await self._engine.async_set_active(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self._engine.async_set_active(False)

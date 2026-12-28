"""Which watch is on, and the last report."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import AWAY, NIGHT, VACATION
from .engine import HouseGuardEngine
from .entity import HouseGuardEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[HouseGuardEngine],
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    engine = entry.runtime_data
    async_add_entities(
        [
            WatchSensor(engine, entry.entry_id, "watch"),
            ReportSensor(engine, entry.entry_id, "last_report"),
        ]
    )


class WatchSensor(HouseGuardEntity, SensorEntity):
    """The watch that is on now."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["off", "standby", NIGHT, AWAY, VACATION]

    @property
    def native_value(self) -> str:
        """Return the watch."""
        if not self._engine.active:
            return "off"
        return self._engine.on_duty() or "standby"


class ReportSensor(HouseGuardEntity, SensorEntity):
    """When the last report was written, with its text."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _unrecorded_attributes = frozenset({"summary"})

    @property
    def native_value(self) -> datetime | None:
        """Return the time."""
        report = self._engine.last_report
        return dt_util.utc_from_timestamp(report["written"]) if report else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the words of the report."""
        if not (report := self._engine.last_report):
            return None
        return {
            "title": report["title"],
            "headline": report["headline"],
            "summary": report["summary"],
            "events": len(report["events"]),
            "alerts": report["alerts"],
        }

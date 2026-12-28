"""Hands the AI the exact picture that is kept and sent."""

from __future__ import annotations

from homeassistant.components.media_source import (
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .const import DOMAIN


async def async_get_media_source(hass: HomeAssistant) -> HouseGuardMediaSource:
    """Set up the media source."""
    return HouseGuardMediaSource(hass)


class HouseGuardMediaSource(MediaSource):
    """The pictures that are being judged right now. There is nothing to browse."""

    name = "House Guard"

    def __init__(self, hass: HomeAssistant) -> None:
        """Keep Home Assistant."""
        super().__init__(DOMAIN)
        self.hass = hass

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        """Find the file of a picture."""
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.state is ConfigEntryState.LOADED:
                if path := entry.runtime_data.pictures.get(item.identifier):
                    return PlayMedia("", "image/jpeg", path=path)
        raise Unresolvable("This picture is gone")

"""Constants and the settings schema."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.helpers import config_validation as cv

DOMAIN = "house_guard"
PANEL_URL = "house-guard"
STATIC_URL = "/house_guard_static"
IMAGE_URL = "/api/house_guard/image"
STORAGE_KEY = DOMAIN
STORAGE_VERSION = 1

NIGHT = "night"
AWAY = "away"
VACATION = "vacation"

NO_ANSWER = (None, STATE_UNAVAILABLE, STATE_UNKNOWN)

UNCHECKED = "unchecked"
ALERT_LEVELS = ("medium", "high", UNCHECKED)


def _time(value: Any) -> str:
    """Accept HH:MM or HH:MM:SS and keep HH:MM:SS."""
    return cv.time(value).strftime("%H:%M:%S")


def _whole(low: int, high: int) -> vol.All:
    return vol.All(vol.Coerce(int), vol.Range(min=low, max=high))


def _optional_entity(domain: str | list[str]) -> vol.Any:
    return vol.Any(None, vol.All("", lambda _: None), cv.entity_domain(domain))


def _check_night(night: dict[str, Any]) -> dict[str, Any]:
    if night["start"] == night["stop"]:
        raise vol.Invalid("The night watch can't start and end at the same time")
    return night


SETTINGS_SCHEMA = vol.Schema(
    {
        vol.Optional("night", default=dict): vol.All(
            vol.Schema(
                {
                    vol.Optional("enabled", default=True): cv.boolean,
                    vol.Optional("start", default="22:00:00"): _time,
                    vol.Optional("stop", default="06:00:00"): _time,
                }
            ),
            _check_night,
        ),
        vol.Optional("away", default=dict): vol.Schema(
            {
                vol.Optional("enabled", default=True): cv.boolean,
                vol.Optional("people", default=list): cv.entities_domain("person"),
                vol.Optional("all_cameras", default=False): cv.boolean,
                vol.Optional("leave_out", default=list): cv.entities_domain("camera"),
                vol.Optional("vacation", default=None): _optional_entity(
                    ["switch", "input_boolean"]
                ),
            }
        ),
        vol.Optional("cameras", default=dict): vol.Schema(
            {
                vol.Optional("enabled", default=True): cv.boolean,
                vol.Optional("items", default=list): [
                    vol.Schema(
                        {
                            vol.Required("camera"): cv.entity_domain("camera"),
                            vol.Optional("enabled", default=True): cv.boolean,
                            vol.Optional("sensors", default=list): cv.entities_domain(
                                "binary_sensor"
                            ),
                            vol.Optional("name", default=""): cv.string,
                            vol.Optional("when", default="both"): vol.In(
                                ["both", AWAY]
                            ),
                            vol.Optional("note", default=""): cv.string,
                        }
                    )
                ],
                vol.Optional("ai_task", default=None): _optional_entity("ai_task"),
                vol.Optional("ai_backup", default=None): _optional_entity("ai_task"),
                vol.Optional("cooldown", default=2): _whole(0, 60),
            }
        ),
        vol.Optional("doors", default=dict): vol.Schema(
            {
                vol.Optional("enabled", default=True): cv.boolean,
                vol.Optional("items", default=list): [
                    vol.Schema(
                        {
                            vol.Required("lock"): cv.entity_domain("lock"),
                            vol.Optional("sensor", default=None): _optional_entity(
                                "binary_sensor"
                            ),
                        }
                    )
                ],
                vol.Optional("recheck", default=60): _whole(10, 480),
                vol.Optional("delay", default=10): _whole(1, 60),
            }
        ),
        vol.Optional("alerts", default=dict): vol.Schema(
            {
                vol.Optional("notify", default=list): [cv.slug],
                vol.Optional("quiet", default=5): _whole(0, 60),
                vol.Optional("lights", default=list): cv.entities_domain(
                    ["light", "switch"]
                ),
            }
        ),
        vol.Optional("reports", default=dict): vol.Schema(
            {
                vol.Optional("enabled", default=True): cv.boolean,
                vol.Optional("ai_task", default=None): _optional_entity("ai_task"),
                vol.Optional("tell", default=True): cv.boolean,
                vol.Optional("shortest", default=15): _whole(0, 720),
                vol.Optional("keep", default=30): _whole(1, 365),
            }
        ),
    },
    extra=vol.REMOVE_EXTRA,
)

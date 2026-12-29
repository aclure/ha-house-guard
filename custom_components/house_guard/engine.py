"""What House Guard does during a watch."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable, Coroutine
from datetime import datetime, time, timedelta
import logging
from pathlib import Path
import tempfile
from typing import Any
import uuid

from homeassistant.components.camera import async_get_image
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    STATE_HOME,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .cameras import all_cameras
from .const import (
    ALERT_LEVELS,
    AWAY,
    DOMAIN,
    IMAGE_URL,
    NIGHT,
    NO_ANSWER,
    PANEL_URL,
    SETTINGS_SCHEMA,
    STORAGE_KEY,
    STORAGE_VERSION,
    UNCHECKED,
    VACATION,
)
from .database import GuardDatabase
from .report import build_report

_LOGGER = logging.getLogger(__name__)

SIGNAL_UPDATE = f"{DOMAIN}_update"
LOCK_TIMEOUT = 90
# Seconds. A picture goes to the backup AI in time to be of use.
PICTURE_LIMIT = 90
AI_LIMIT = 600
AWAY_GRACE = timedelta(minutes=5)
UNLOCKED_RETRY = timedelta(minutes=30)

AI_STRUCTURE = {
    "found": {
        "description": "What is clearly visible",
        "required": True,
        "selector": {
            "select": {"options": ["nothing", "person", "vehicle", "animal", "other"]}
        },
    },
    "level": {
        "description": "Threat level",
        "required": True,
        "selector": {"select": {"options": ["none", "low", "medium", "high"]}},
    },
    "summary": {
        "description": "Two or three sentences: what is visible, where, its looks",
        "required": True,
        "selector": {"text": {}},
    },
}


class HouseGuardEngine:
    """Watches the cameras and doors, and writes the reports."""

    def __init__(self, hass: HomeAssistant, database: GuardDatabase) -> None:
        """Set up empty state. Call async_load next."""
        self.hass = hass
        self.database = database
        self.settings: dict[str, Any] = SETTINGS_SCHEMA({})
        self.active = True
        self.watches: dict[str, dict[str, Any]] = {}
        self.last_report: dict[str, Any] | None = None
        self.log: deque[dict[str, str]] = deque(maxlen=50)
        self.pictures: dict[str, Path] = {}
        # Whether each AI gave a usable answer the last time it was asked.
        self.ai_answered: dict[str, bool] = {}
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._unsubs: list[Callable[[], None]] = []
        self._unsub_start: Callable[[], None] | None = None
        self._ready = False
        self._tasks: set[asyncio.Task[None]] = set()
        self._camera_last: dict[str, datetime] = {}
        self._moved: datetime | None = None
        self._last_round: datetime | None = None
        self._door_tried: dict[str, datetime] = {}
        self._door_told: dict[str, str] = {}
        self._locking: set[str] = set()
        self._round_lock = asyncio.Lock()
        # A home AI does one picture at a time. The pictures are taken at once.
        self._ai_turn = asyncio.Semaphore(2)

    # ---- loading, saving, on and off -------------------------------------

    async def async_load(self) -> None:
        """Read the settings and start listening."""
        data = await self._store.async_load() or {}
        self.settings = SETTINGS_SCHEMA(data.get("settings", {}))
        self.active = bool(data.get("active", True))
        for kind, watch in (data.get("watches") or {}).items():
            self.watches[kind] = {
                "start": dt_util.parse_datetime(watch["start"]),
                "ended": dt_util.parse_datetime(watch.get("ended") or ""),
                "vacation": bool(watch.get("vacation")),
            }
        self.last_report = await self.hass.async_add_executor_job(
            self.database.last_report
        )
        self._listen()
        # A report needs the AI, cameras and locks, which may still be loading.
        self._unsub_start = async_at_started(self.hass, self._started)

    @callback
    def _started(self, hass: HomeAssistant) -> None:
        self._ready = True
        # Every camera is known now.
        self._listen()
        self._update_watches(dt_util.now())

    def _data(self) -> dict[str, Any]:
        return {
            "settings": self.settings,
            "active": self.active,
            "watches": {
                kind: {
                    "start": watch["start"].isoformat(),
                    "ended": watch["ended"].isoformat() if watch["ended"] else None,
                    "vacation": watch["vacation"],
                }
                for kind, watch in self.watches.items()
            },
        }

    async def async_set_settings(self, settings: dict[str, Any]) -> None:
        """Validate and save new settings. They apply at once."""
        self.settings = SETTINGS_SCHEMA(settings)
        await self._store.async_save(self._data())
        self._listen()
        self._update_watches(dt_util.now())
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    async def async_set_active(self, active: bool) -> None:
        """Turn House Guard on or off."""
        if active == self.active:
            return
        self.active = active
        self._note("House Guard turned " + ("on" if active else "off"))
        self._update_watches(dt_util.now())
        await self._store.async_save(self._data())
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    async def async_unload(self) -> None:
        """Stop everything."""
        if self._unsub_start:
            self._unsub_start()
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self._store.async_save(self._data())
        await self.hass.async_add_executor_job(self.database.close)

    def _listen(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs = [
            async_track_time_change(self.hass, self._async_minute, second=0),
            async_track_time_change(
                self.hass, self._async_clean_up, hour=4, minute=10, second=0
            ),
        ]
        cameras = [*self.cameras(NIGHT), *self.cameras(AWAY)]
        doors = self.settings["doors"]["items"]
        away = self.settings["away"]
        for entity_ids, action in (
            ({s for item in cameras for s in item["sensors"]}, self._camera_sensor),
            ({door["lock"] for door in doors}, self._lock_changed),
            ({*away["people"], away["vacation"]} - {None}, self._people_changed),
        ):
            if entity_ids:
                self._unsubs.append(
                    async_track_state_change_event(self.hass, entity_ids, action)
                )

    # ---- small helpers ----------------------------------------------------

    def cameras(self, kind: str) -> list[dict[str, Any]]:
        """The cameras that are checked during a watch."""
        items, away = self.settings["cameras"]["items"], self.settings["away"]
        if kind != NIGHT and away["all_cameras"]:
            return all_cameras(self.hass, items, away["leave_out"])
        return [
            item
            for item in items
            if item["enabled"] and (kind != NIGHT or item["when"] != AWAY)
        ]

    def _note(self, text: str) -> None:
        self.log.appendleft({"time": dt_util.utcnow().isoformat(), "text": text})
        _LOGGER.debug(text)
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    def name(self, entity_id: str) -> str:
        """The name people know an entity by."""
        state = self.hass.states.get(entity_id)
        return state.name if state else entity_id

    def state(self, entity_id: str) -> str | None:
        """The state, or None if there is no such entity."""
        state = self.hass.states.get(entity_id)
        return state.state if state else None

    def _run(self, job: Coroutine[Any, Any, None]) -> None:
        task = self.hass.async_create_background_task(job, f"{DOMAIN} job")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _call(self, service: str, data: dict[str, Any], **kwargs: Any) -> Any:
        """Call an action. A failure is noted and never stops the rest."""
        domain, name = service.split(".", 1)
        try:
            return await self.hass.services.async_call(
                domain, name, data, blocking=True, **kwargs
            )
        except Exception as err:  # noqa: BLE001 - any integration may fail
            _LOGGER.warning("%s failed: %s", service, err)
            self._note(f"{service} failed: {err}")
            return None

    async def _notify(
        self,
        message: str,
        title: str = "House Guard",
        image: str | None = None,
        urgent: bool = False,
    ) -> None:
        for target in self.settings["alerts"]["notify"]:
            data: dict[str, Any] = {"title": title, "message": message}
            if target.startswith("mobile_app_"):
                link = f"/{PANEL_URL}"
                extra: dict[str, Any] = {"url": link, "clickAction": link}
                if image:
                    extra["image"] = image
                if urgent:
                    extra |= {
                        "ttl": 0,
                        "priority": "high",
                        "channel": "alarm_stream",
                        "push": {
                            "interruption-level": "critical",
                            "sound": {"name": "default", "critical": 1, "volume": 1},
                        },
                    }
                data["data"] = extra
            await self._call(f"notify.{target}", data)

    async def ask(
        self,
        ai_tasks: list[str | None],
        task_name: str,
        instructions: str,
        structure: dict[str, Any],
        needed: str,
        picture: str | None = None,
    ) -> dict[str, Any] | None:
        """Ask the first AI that gives a usable answer."""
        choices = list(dict.fromkeys(filter(None, ai_tasks)))
        for ai_task in choices:
            data: dict[str, Any] = {
                "entity_id": ai_task,
                "task_name": task_name,
                "instructions": instructions,
                "structure": structure,
            }
            if picture:
                data["attachments"] = [
                    {
                        "media_content_id": f"media-source://{DOMAIN}/{picture}",
                        "media_content_type": "image/jpeg",
                    }
                ]
            self.ai_answered[ai_task] = False
            limit = PICTURE_LIMIT if picture and ai_task != choices[-1] else AI_LIMIT
            try:
                async with asyncio.timeout(limit):
                    answer = await self._call(
                        "ai_task.generate_data", data, return_response=True
                    )
            except TimeoutError:
                self._note(f"{self.name(ai_task)} did not answer in {limit} seconds")
                continue
            found = answer.get("data") if isinstance(answer, dict) else None
            if isinstance(found, dict) and found.get(needed):
                self.ai_answered[ai_task] = True
                return found
        return None

    # ---- which watch is on ------------------------------------------------

    def _nobody_home(self) -> bool | None:
        """Whether the away watch should be on. None means it can't be told yet."""
        conf = self.settings["away"]
        if not self.active or not conf["enabled"]:
            return False
        unsure = False
        if conf["vacation"]:
            state = self.state(conf["vacation"])
            if state == STATE_ON:
                return True
            unsure = state in NO_ANSWER
        people = [self.state(person) for person in conf["people"]]
        if STATE_HOME in people or not people:
            return None if unsure else False
        if unsure or any(state in NO_ANSWER for state in people):
            return None
        return True

    def _night_end(self, start: datetime) -> datetime:
        stop = time.fromisoformat(self.settings["night"]["stop"])
        start = dt_util.as_local(start)
        end = start.replace(
            hour=stop.hour, minute=stop.minute, second=stop.second, microsecond=0
        )
        return end if end > start else end + timedelta(days=1)

    def _is_night(self, now: datetime) -> bool:
        conf = self.settings["night"]
        if not self.active or not conf["enabled"]:
            return False
        start, stop = (time.fromisoformat(conf[key]) for key in ("start", "stop"))
        clock = now.time()
        if start < stop:
            return start <= clock < stop
        return clock >= start or clock < stop

    def on_duty(self) -> str | None:
        """The watch that is on now, if any."""
        away = self.watches.get(AWAY)
        if away and not away["ended"]:
            return VACATION if away["vacation"] else AWAY
        return NIGHT if NIGHT in self.watches else None

    @callback
    def _update_watches(self, now: datetime) -> None:
        """Start and end watches. Each one ends with a report."""
        if not self._ready:
            return
        before = str(self._data()["watches"])
        night, is_night = self.watches.get(NIGHT), self._is_night(now)
        if night and (not is_night or now >= self._night_end(night["start"])):
            del self.watches[NIGHT]
            self._finish(NIGHT, night, min(now, self._night_end(night["start"])))
        if is_night and NIGHT not in self.watches:
            self._begin(NIGHT, now)

        nobody_home, away = self._nobody_home(), self.watches.get(AWAY)
        if nobody_home:
            if not away:
                away = self._begin(AWAY, now)
            away["ended"] = None
            vacation = self.settings["away"]["vacation"]
            if vacation and self.state(vacation) == STATE_ON:
                away["vacation"] = True
        elif away and nobody_home is False:
            away["ended"] = away["ended"] or now
            # A phone that drops off the map for a moment is not a new watch.
            if not self.active or now - away["ended"] >= AWAY_GRACE:
                del self.watches[AWAY]
                self._finish(
                    VACATION if away["vacation"] else AWAY, away, away["ended"]
                )
        if str(self._data()["watches"]) != before:
            self._store.async_delay_save(self._data, 1)
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    def _begin(self, kind: str, now: datetime) -> dict[str, Any]:
        watch = {"start": now, "ended": None, "vacation": False}
        self.watches[kind] = watch
        self._last_round = None
        self._note("Night watch started" if kind == NIGHT else "Away watch started")
        return watch

    def _finish(self, kind: str, watch: dict[str, Any], end: datetime) -> None:
        self._note(f"{kind.capitalize()} watch ended")
        conf = self.settings["reports"]
        long_enough = end - watch["start"] >= timedelta(minutes=conf["shortest"])
        if conf["enabled"] and long_enough:
            self._run(self.async_write_report(kind, watch["start"], end))

    async def async_write_report(
        self, kind: str, start: datetime, end: datetime
    ) -> None:
        """Write a report, keep it and tell people about it."""
        report = await build_report(self, kind, start, end)
        report["id"] = await self.hass.async_add_executor_job(
            self.database.add_report, report
        )
        self.last_report = report
        self._note(f"Report written: {report['headline']}")
        if self.settings["reports"]["tell"]:
            await self._notify(report["headline"], report["title"])

    async def async_delete_report(self, report_id: int) -> None:
        """Delete a report."""
        await self.hass.async_add_executor_job(self.database.delete_report, report_id)
        self.last_report = await self.hass.async_add_executor_job(
            self.database.last_report
        )
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    async def _async_minute(self, now: datetime) -> None:
        now = dt_util.as_local(now)
        self._update_watches(now)
        if self._ready and self.on_duty() and self.settings["doors"]["enabled"]:
            self._doors(now)

    async def _async_clean_up(self, now: datetime) -> None:
        cutoff = now - timedelta(days=self.settings["reports"]["keep"])
        await self.hass.async_add_executor_job(self.database.clean_up, cutoff)

    @callback
    def _people_changed(self, event: Event) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if not old or not new or old.state == new.state:
            return
        if (
            new.domain == "person"
            and old.state not in NO_ANSWER
            and STATE_HOME in (old.state, new.state)
        ):
            self._moved = dt_util.utcnow()
        self._update_watches(dt_util.now())

    # ---- doors ------------------------------------------------------------

    @callback
    def _lock_changed(self, event: Event) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if not old or not new or old.state == new.state:
            return
        if old.state in NO_ANSWER or new.state not in ("locked", "unlocked"):
            return
        if new.entity_id in self._locking:
            return
        if not self._nobody_home():
            self._moved = dt_util.utcnow()
        if self.on_duty() and self.settings["doors"]["enabled"]:
            by = new.attributes.get("changed_by")
            text = f"{new.name} {new.state}" + (f" by {by}" if by else "")
            self._run(self._keep_door("change", text, True))

    async def _keep_door(self, kind: str, text: str, good: bool) -> None:
        self._note(text)
        await self.hass.async_add_executor_job(
            self.database.add_door, dt_util.utcnow(), kind, text, good
        )

    def _house_sitter_locks(self) -> set[str]:
        """The locks that House Sitter looks after now. Only while it is on."""
        locks: set[str] = set()
        for entry in self.hass.config_entries.async_entries("house_sitter"):
            if entry.state is not ConfigEntryState.LOADED:
                continue
            sitter = entry.runtime_data
            if sitter.active and sitter.settings["doors"]["enabled"]:
                locks |= {door["lock"] for door in sitter.settings["doors"]["items"]}
        return locks

    def _doors(self, now: datetime) -> None:
        conf, theirs = self.settings["doors"], self._house_sitter_locks()
        doors = [door for door in conf["items"] if door["lock"] not in theirs]
        if not doors or self._round_lock.locked():
            return
        delay, night = timedelta(minutes=conf["delay"]), NIGHT in self.watches
        if self._last_round:
            due = self._last_round + timedelta(minutes=conf["recheck"])
        else:
            due = now if night else self.watches[AWAY]["start"] + delay
        if now >= due:
            self._last_round = now
            self._run(self._round(doors, "Door check"))
            return
        if self.on_duty() == NIGHT or not self._last_round:
            return
        # While nobody is home, a door that is left unlocked can't wait for a round.
        for door in doors:
            state = self.hass.states.get(door["lock"])
            if state is None or state.state != "unlocked":
                continue
            if now - state.last_changed < delay:
                continue
            tried = self._door_tried.get(door["lock"])
            if tried is None or now - tried >= UNLOCKED_RETRY:
                self._door_tried[door["lock"]] = now
                self._run(self._round([door], "Left unlocked"))

    async def _round(self, doors: list[dict[str, Any]], why: str) -> None:
        """Lock what is unlocked and write down what was found."""
        async with self._round_lock:
            away = self.on_duty() != NIGHT
            fixed: list[str] = []
            problems: dict[str, str] = {}
            waiting: list[str] = []
            for door in doors:
                lock, state = door["lock"], self.state(door["lock"])
                if state in NO_ANSWER:
                    problems[lock] = f"{self.name(lock)} is not responding"
                elif state in ("open", "opening") or (
                    door["sensor"] and self.state(door["sensor"]) == STATE_ON
                ):
                    problems[lock] = (
                        f"{self.name(lock)} was left unlocked because the door is open"
                    )
                elif state != "locked":
                    waiting.append(lock)
            if waiting:
                self._locking.update(waiting)
                try:
                    for lock in waiting:
                        await self._call("lock.lock", {"entity_id": lock})
                    for _ in range(LOCK_TIMEOUT):
                        if all(self.state(lock) == "locked" for lock in waiting):
                            break
                        await asyncio.sleep(1)
                finally:
                    self._locking.difference_update(waiting)
            for lock in waiting:
                if self.state(lock) == "locked":
                    fixed.append(f"{self.name(lock)} was unlocked and is now locked")
                else:
                    problems[lock] = f"{self.name(lock)} did NOT lock"

            found = [*problems.values(), *fixed]
            text = "; ".join(found) if found else "all doors locked"
            await self._keep_door("round", f"{why}: {text}", not problems)
            # A problem is told once, not at every check.
            news = [
                text
                for lock, text in problems.items()
                if self._door_told.get(lock) != text
            ]
            for door in doors:
                self._door_told.pop(door["lock"], None)
            self._door_told |= problems
            if away:
                news += fixed
            if news:
                await self._notify(". ".join(news) + ".")

    # ---- cameras ----------------------------------------------------------

    @callback
    def _camera_sensor(self, event: Event) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        conf, duty = self.settings["cameras"], self.on_duty()
        if not duty or not conf["enabled"] or not old or not new:
            return
        if old.state != STATE_OFF or new.state != STATE_ON:
            return
        now = dt_util.utcnow()
        for item in self.cameras(duty):
            if new.entity_id not in item["sensors"]:
                continue
            # Every camera has its own pause, so one never hides another.
            last = self._camera_last.get(item["camera"])
            if last and now - last < timedelta(minutes=conf["cooldown"]):
                continue
            self._camera_last[item["camera"]] = now
            self._run(self._check_camera(item, new, now))

    async def look(self, item: dict[str, Any], seen: str) -> dict[str, Any]:
        """Take one picture and have the AI judge that same picture."""
        camera, conf = item["camera"], self.settings["cameras"]
        result: dict[str, Any] = {
            "camera": item["name"] or self.name(camera),
            "sensor": seen,
            "level": UNCHECKED,
            "found": "unknown",
            "summary": f"{seen}.",
            "image": None,
        }
        try:
            result["image"] = (await async_get_image(self.hass, camera)).content
        except HomeAssistantError as err:
            result["summary"] = f"{seen}, but the camera gave no picture ({err})."
            return result
        if not conf["ai_task"] and not conf["ai_backup"]:
            return result
        key = f"{uuid.uuid4().hex}.jpg"
        path = Path(tempfile.gettempdir()) / f"{DOMAIN}_{key}"
        await self.hass.async_add_executor_job(path.write_bytes, result["image"])
        self.pictures[key] = path
        try:
            async with self._ai_turn:
                answer = await self.ask(
                    [conf["ai_task"], conf["ai_backup"]],
                    "House Guard camera check",
                    self._ai_text(result["camera"], seen, item["note"]),
                    AI_STRUCTURE,
                    "level",
                    key,
                )
        finally:
            self.pictures.pop(key, None)
            await self.hass.async_add_executor_job(path.unlink, True)
        if answer is None:
            result["summary"] = f"{seen}. The AI did not answer, so check the picture."
        else:
            result |= {
                "level": str(answer["level"]).lower(),
                "found": str(answer.get("found") or "other").lower(),
                "summary": str(answer.get("summary") or seen).strip()[:600],
            }
        return result

    async def _check_camera(
        self, item: dict[str, Any], sensor: State, now: datetime
    ) -> None:
        result = await self.look(item, sensor.name)
        level = result["level"]
        # Nothing there: counted for the report, but no picture is kept.
        if level == "none" and result["found"] == "nothing":
            result["image"] = None
        quiet = timedelta(minutes=self.settings["alerts"]["quiet"])
        hush = level != "high" and self._moved and now - self._moved < quiet
        alert = level in ALERT_LEVELS and not hush
        event_id = await self.hass.async_add_executor_job(
            self.database.add_event, now, result, alert
        )
        text = f"{result['camera']} ({level}): {result['summary']}"
        if hush and level in ALERT_LEVELS:
            text += " Not sent, because someone just came or went."
        self._note(text)
        if not alert:
            return
        image = f"{IMAGE_URL}/{event_id}/full" if result["image"] else None
        self.hass.bus.async_fire(
            f"{DOMAIN}_alert",
            {
                key: result[key] for key in ("camera", "level", "found", "summary")
            }
            | {"camera_entity": item["camera"], "image": image},
        )
        if level == "high" and self.settings["alerts"]["lights"]:
            self._run(
                self._call(
                    "homeassistant.turn_on",
                    {"entity_id": self.settings["alerts"]["lights"]},
                )
            )
        title = "Intruder alert" if level == "high" else "House Guard"
        await self._notify(
            result["summary"], f"{title}: {result['camera']}", image, level == "high"
        )

    def _ai_text(self, name: str, seen: str, note: str) -> str:
        away = self.on_duty() in (AWAY, VACATION)
        return (
            f"You are reviewing one snapshot from the {name} home security camera, "
            f"taken at {dt_util.now():%H:%M}. {note}\n"
            f'The detector "{seen}" went off. It is often wrong, and most of the time '
            "nothing is there.\n"
            + ("Nobody is home right now.\n" if away else "")
            + "Describe only what is clearly visible. Glare, bright patches, shadows, "
            "plants, furniture and posts are not people, vehicles or animals. Describe "
            "a vehicle by its color and type only. Do not guess at reasons.\n"
            "Rate the threat.\n"
            "none: nothing is there, or only an animal.\n"
            "low: a person or vehicle that looks routine.\n"
            "medium: an unknown person close to the house, lingering, looking around or "
            "carrying something unusual.\n"
            "high: someone trying doors or windows, climbing, masked or armed.\n"
            "summary: two or three full sentences for the report. Say what is there, "
            "where in the picture and near what, what it looks like (size, color, "
            "clothing, anything carried) and what it is doing. Leave out what you "
            "cannot see. Do not mention the picture, the camera or the time. If nothing "
            "is there, say so in one short sentence."
        )

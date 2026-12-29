"""Writes the shift report at the end of a watch.

The lists and counts come straight from the database. The AI only writes the headline
and the summary, so a report is complete even when no AI answers.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_HOME
from homeassistant.util import dt as dt_util

from .const import AWAY, NIGHT, NO_ANSWER, UNCHECKED, VACATION

if TYPE_CHECKING:
    from .engine import HouseGuardEngine

MANY_FALSE_ALARMS = 6
# Enough for the AI. The report itself always lists everything.
MAX_FACTS = 60
RATINGS = {
    "none": "no threat",
    "low": "low",
    "medium": "medium",
    "high": "high",
    UNCHECKED: "not checked by the AI",
}

TITLES = {
    NIGHT: "Night report",
    AWAY: "Away report",
    VACATION: "Vacation report",
    "now": "Report so far",
}
WATCHES = {
    NIGHT: "the night watch",
    AWAY: "a watch while nobody was home",
    VACATION: "a watch while the owners were on vacation",
    "now": "the last hours",
}
AI_STRUCTURE = {
    "headline": {
        "description": "One short sentence that sums up the watch",
        "required": True,
        "selector": {"text": {}},
    },
    "summary": {
        "description": "One paragraph of three to eight sentences, with times",
        "required": True,
        "selector": {"text": {"multiline": True}},
    },
}


def _many(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


async def build_report(
    engine: HouseGuardEngine, kind: str, start: datetime, end: datetime
) -> dict[str, Any]:
    """Collect the facts and have the AI put them into words."""
    settings = engine.settings
    found = await engine.hass.async_add_executor_job(
        engine.database.between, start, end
    )
    false_alarms = Counter(
        event["camera"]
        for event in found["events"]
        if event["level"] == "none" and event["found"] == "nothing"
    )
    events = [
        event
        for event in found["events"]
        if event["level"] != "none" or event["found"] != "nothing"
    ]
    cameras = settings["cameras"]
    uses_ai = bool(cameras["ai_task"] or cameras["ai_backup"])
    report: dict[str, Any] = {
        "kind": kind,
        "title": TITLES[kind],
        "start": int(start.timestamp()),
        "end": int(end.timestamp()),
        "written": int(dt_util.utcnow().timestamp()),
        "events": events,
        "alerts": sum(event["alerted"] for event in events),
        "false_alarms": dict(false_alarms),
        "failed": sum(event["level"] == UNCHECKED for event in events) * uses_ai,
        "doors": found["doors"],
        "unlocked": [
            engine.name(door["lock"])
            for door in settings["doors"]["items"]
            if engine.state(door["lock"]) not in ("locked", *NO_ANSWER)
        ],
        "offline": [
            item["name"] or engine.name(item["camera"])
            for item in engine.cameras(kind)
            if engine.state(item["camera"]) in NO_ANSWER
        ],
        "status": {
            "home": [
                engine.name(person)
                for person in settings["away"]["people"]
                if engine.state(person) == STATE_HOME
            ]
            if settings["away"]["people"]
            else None,
            "locks": len(settings["doors"]["items"]),
            "cameras": len(engine.cameras(kind)),
            "ai": [
                {"name": engine.name(ai_task), "answered": engine.ai_answered.get(ai_task)}
                for ai_task in dict.fromkeys(
                    filter(None, (cameras["ai_task"], cameras["ai_backup"]))
                )
            ],
        },
    }
    report["advice"] = _advice(report)
    report["headline"], report["summary"] = _plain_words(report)

    answer = await engine.ask(
        [settings["reports"]["ai_task"], cameras["ai_task"], cameras["ai_backup"]],
        "House Guard report",
        _instructions(report, end - start),
        AI_STRUCTURE,
        "summary",
    )
    report["by_ai"] = answer is not None
    if answer:
        # The alerts are counted here, because a small AI can get them wrong.
        alerts = report["alerts"]
        report["summary"] = f"{str(answer['summary']).strip()} " + (
            f"{_many(alerts, 'alert')} {'was' if alerts == 1 else 'were'} sent."
            if alerts
            else "No alert was sent."
        )
        if headline := str(answer.get("headline") or "").strip():
            report["headline"] = headline
    return report


def _checks(report: dict[str, Any]) -> tuple[int, int]:
    rounds = [door for door in report["doors"] if door["kind"] == "round"]
    return len(rounds), sum(not door["good"] for door in rounds)


def _plain_words(report: dict[str, Any]) -> tuple[str, str]:
    """The headline and summary for when no AI answers."""
    events, alerts = len(report["events"]), report["alerts"]
    if events:
        headline = f"{_many(events, 'event')} and {_many(alerts, 'alert')}."
    else:
        headline = "A quiet watch: nothing was seen."
    checks, bad = _checks(report)
    summary = headline
    if checks:
        summary += f" The doors were checked {_many(checks, 'time')}" + (
            f", with a problem {_many(bad, 'time')}." if bad else ", all in order."
        )
    if ignored := sum(report["false_alarms"].values()):
        summary += f" {_many(ignored, 'false alarm')} not counted as events."
    return headline, summary


def _advice(report: dict[str, Any]) -> list[str]:
    advice = []
    if report["unlocked"]:
        advice.append(
            f"Unlocked when this report was written: {', '.join(report['unlocked'])}."
        )
    problems = Counter(
        problem
        for door in report["doors"]
        if not door["good"]
        for problem in door["text"].split(": ", 1)[-1].split("; ")
        if not problem.endswith("is now locked")
    )
    advice += [
        f"{problem}." if count == 1 else f"{problem} ({count} times)."
        for problem, count in problems.items()
    ]
    if report["offline"]:
        advice.append(f"Cameras offline: {', '.join(report['offline'])}.")
    if report["failed"]:
        advice.append(
            f"{_many(report['failed'], 'picture')} could not be judged. Check the AI."
        )
    advice += [
        f"{camera} had {count} false alarms. Lower its sensitivity or give the AI a hint."
        for camera, count in report["false_alarms"].items()
        if count >= MANY_FALSE_ALARMS
    ]
    return advice


def _instructions(report: dict[str, Any], length: timedelta) -> str:
    style = "%a %-I:%M %p" if length > timedelta(hours=20) else "%-I:%M %p"

    def at(timestamp: int) -> str:
        return dt_util.as_local(dt_util.utc_from_timestamp(timestamp)).strftime(style)

    events = report["events"]
    facts = [
        f"Watch: {at(report['start'])} to {at(report['end'])}.",
        f"Events: {len(events)}.",
    ]
    # With too many, the serious ones matter most.
    if len(events) > MAX_FACTS:
        serious = [e for e in events if e["level"] not in ("none", "low")][:MAX_FACTS]
        facts.append("Only the serious events are listed here.")
        events = serious
    facts += [
        f"{at(e['ts'])}, {e['camera']} camera, set off by \"{e['sensor']}\", rated "
        f"{RATINGS.get(e['level'], e['level'])}: {e['summary']}"
        for e in events
    ]
    checks, bad = _checks(report)
    if checks:
        rounds = [door["ts"] for door in report["doors"] if door["kind"] == "round"]
        facts.append(
            f"Door checks: {checks}, the first at {at(rounds[0])} and the last at "
            f"{at(rounds[-1])}. "
            + (f"{bad} found a problem." if bad else "None found a problem.")
        )
    facts += [
        f"{at(door['ts'])}, {door['text']}"
        for door in report["doors"]
        if door["kind"] == "change" or "all doors locked" not in door["text"]
    ][:MAX_FACTS]
    if report["false_alarms"]:
        cameras = ", ".join(f"{k} {v}" for k, v in report["false_alarms"].items())
        facts.append(
            f"False alarms, where the camera went off but nothing was there: {cameras}."
        )
    if report["offline"]:
        facts.append(f"Cameras offline: {', '.join(report['offline'])}.")
    return (
        "You are the security officer of a private home, writing the report for the "
        f"owner about {WATCHES[report['kind']]}.\n"
        "Use only the facts below. Never add events, people, times or details, and do "
        "not guess at reasons. Write in the past tense and in plain words, without a "
        "greeting or headings.\n"
        "headline: one short sentence that sums up the watch, such as whether it was "
        "quiet.\n"
        "summary: one paragraph of three to eight sentences. Start with the period of "
        "the watch and how busy it was. Then tell the notable events in order. For each "
        "one give the time, the camera, what set it off, the rating, and everything the "
        "facts say about what was seen, such as its place, size, color and movement. "
        "Then the doors, with times, and last any false alarms with their camera. Be "
        "exact: never write only that activity occurred or that something was seen. "
        "Copy times just as they are in the facts, such as 11:55 PM, and never spell "
        "them out in words. Do not write about alerts.\n\nFACTS\n" + "\n".join(facts)
    )

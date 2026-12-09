"""The person's local time as the models are told it: always on the 24-hour clock, with the part of the day, so a model never reads it as AM/PM."""
from __future__ import annotations

from datetime import datetime

PARTS = ((0, "night"), (6, "morning"), (12, "afternoon"), (18, "evening"))


def local_now() -> datetime:
    """The time on this PC's clock, with its timezone."""
    return datetime.now().astimezone()


def part_of_day(now: datetime) -> str:
    return [name for start, name in PARTS if now.hour >= start][-1]


def local_time_line(now: datetime) -> str:
    """What the model is told before each request: the person's date, time on the 24-hour clock, part of the day and timezone (offset, and the
    zone's name when there is one)."""
    offset = now.strftime("%z")
    zone = f"UTC{offset[:3]}:{offset[3:]}" if len(offset) == 5 else "UTC"
    name = now.tzname() or ""
    return (f"[harness] The person's local date and time: {now:%A %Y-%m-%d %H:%M} (24-hour clock, {part_of_day(now)}; "
            f"{zone}{', ' + name if name and name != zone else ''}).")

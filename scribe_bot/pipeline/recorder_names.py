"""Google Recorder file names: when a recording started, and a readable fallback title.

Recorder names files by their start time, e.g. "Oct 16 at 09_29" or "Wednesday at 18_53", and Brian sometimes types
a prefix ("Intro call - Oct 14 at 11_30"). The year and the weekday's date aren't in the name, so they're worked out
from the file's modification time (when the recording ended). Times are local (the system zone).
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone

MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
WEEKDAYS = {d: i for i, d in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))}

# A phone on a 12-hour clock adds AM/PM ("Nov 12 at 2_15 PM"); a renamed file may have "11-30" instead of "11_30".
_CLOCK = r"(\d{1,2})[_:.\-](\d{2})\b(?:\s?([ap])\.?m\b\.?)?"
_MONTH_DAY = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(\d{1,2}),?\s+at\s+" + _CLOCK,
                        re.IGNORECASE)
_WEEKDAY = re.compile(r"\b(mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?\s+at\s+" + _CLOCK, re.IGNORECASE)
_SLACK = timedelta(minutes=5)  # the start can't be after the file was saved, give or take clock drift
# ...unless the phone was in a time zone ahead of this computer: its clock (in the name) then reads later than the save
# time here (a phone in Asia: 13 hours). Boston to New Zealand, the most there is, is 18 hours.
AHEAD = timedelta(hours=19)


def _local_to_utc(naive_local: datetime) -> datetime:
    return naive_local.astimezone().astimezone(timezone.utc)  # naive -> system local zone (DST-aware)


def _clock(hh: str, mm: str, half: str | None = None) -> time | None:
    h, m = int(hh), int(mm)
    if half and 1 <= h <= 12:
        h = h % 12 + (12 if half in "Pp" else 0)
    return time(h, m) if h < 24 and m < 60 else None


# Apple Voice Memos / phone recorders: "20251009 143052" or "2025-10-09 14.30.52" (local time when recording started).
# Brian, 2026-11-23: uploaded memos landed on the upload date in Talks instead of the day they were recorded.
_STAMP = re.compile(r"\b(20\d{2})-?(\d{2})-?(\d{2})[ _T-]+(\d{2})[.:_-]?(\d{2})[.:_-]?(\d{2})\b")


def parse_stamp(name: str) -> datetime | None:
    if m := _STAMP.search(name):
        try:
            return _local_to_utc(datetime(*map(int, m.groups())))
        except ValueError:
            return None
    return None


def _latest(starts: list[datetime], file_mtime: float, duration_s: float | None) -> datetime | None:
    """The first of these start times (local, newest first) that fits when the file was saved. One that reads later than
    the save time, by no more than a time zone can, came from a phone in a zone ahead: the recording ended when the file
    was saved, so it began its own length before that.
    A phone in a zone behind (one further west) reads earlier: its recording seems to end 1, 2 or 3 full hours before
    the file was saved, to within 5 minutes. A file that was only saved late is hardly ever late by exactly that."""
    saved = datetime.fromtimestamp(file_mtime)  # naive local
    for start in starts:
        if duration_s:
            late = saved - start - timedelta(seconds=duration_s)
            if any(abs(late - timedelta(hours=h)) <= _SLACK for h in (1, 2, 3)):
                return datetime.fromtimestamp(file_mtime - duration_s, timezone.utc)
        if start <= saved + _SLACK:
            return _local_to_utc(start)
        if start <= saved + AHEAD:
            return datetime.fromtimestamp(file_mtime - (duration_s or 0), timezone.utc)
    return None


def parse_recorder_datetime(name: str, file_mtime: float, duration_s: float | None = None) -> datetime | None:
    """Start time (UTC) from a Recorder name, or None if the name has no Recorder date."""
    saved = datetime.fromtimestamp(file_mtime)  # naive local
    if stamped := parse_stamp(name):
        return _latest([stamped.astimezone().replace(tzinfo=None)], file_mtime, duration_s) or stamped
    if m := _MONTH_DAY.search(name):
        month, day, clock = MONTHS[m.group(1).lower()[:3]], int(m.group(2)), _clock(*m.groups()[2:])
        if clock is None:
            return None
        starts = []
        for year in (saved.year + 1, saved.year, saved.year - 1):  # next year: already January 1 where the phone is
            try:
                starts.append(datetime.combine(date(year, month, day), clock))
            except ValueError:
                continue
        return _latest(starts, file_mtime, duration_s)
    if m := _WEEKDAY.search(name):
        weekday, clock = WEEKDAYS[m.group(1).lower()[:3]], _clock(*m.groups()[1:])
        if clock is None:
            return None
        days = [saved.date() - timedelta(days=back) for back in range(-1, 8)]  # tomorrow (a zone ahead) to a week ago
        return _latest([datetime.combine(d, clock) for d in days if d.weekday() == weekday], file_mtime, duration_s)
    return None


def started_at(name: str, file_mtime: float, duration_s: float | None) -> str:
    """UTC ISO start time: from the name when it has a Recorder date, else save time minus the recording length."""
    parsed = parse_recorder_datetime(name, file_mtime, duration_s)
    if parsed is None:
        parsed = datetime.fromtimestamp(file_mtime - (duration_s or 0), timezone.utc)
    return parsed.isoformat(timespec="seconds")


def fallback_title(name: str) -> str:
    """Title when there's no AI title: the name without its Recorder date, or "Conversation" if that's all it was."""
    kept = []
    for part in name.split(" + "):   # merged recordings: each name on its own, and one that was only a date leaves no "+"
        rest = _STAMP.sub("", _WEEKDAY.sub("", _MONTH_DAY.sub("", part)))
        rest = re.sub(r"[\s_\-–—·,|]+$", "", re.sub(r"^[\s_\-–—·,|]+", "", rest)).strip()
        if re.search(r"\w", rest):
            kept.append(rest)
    return " + ".join(kept) or "Conversation"

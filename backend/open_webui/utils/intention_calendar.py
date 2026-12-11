"""
Intention -> calendar coverage (intention 62: "Plans live in one place").

Rule: intentions live in Greg, dates live on Google Calendar. Done when every
dated intention has a calendar entry.

This module is pure and stdlib-only (no network, no credentials):

  * ``find_uncovered`` - which dated intentions have no matching calendar entry
  * ``coverage_report`` - counts + uncovered list, for a brief / status line
  * ``render_ics``      - an iCalendar (RFC 5545) file of all-day "due" entries
                          for the uncovered intentions, importable into Google
                          Calendar by hand (Settings -> Import) with no API keys.

Matching is by a stable UID (``intention-<id>@greg``) found in the event's
``uid`` / ``ical_uid`` field or anywhere in its description, so re-imports are
idempotent and Greg can tell which events it owns.
"""

from __future__ import annotations

import datetime as dt
from typing import Iterable, Mapping, Optional

UID_DOMAIN = 'greg'


def intention_uid(intention_id) -> str:
    return f'intention-{intention_id}@{UID_DOMAIN}'


def parse_by_date(value) -> Optional[dt.date]:
    """Parse an intention's ``by`` field. Accepts date, datetime, or ISO string."""
    if value is None or value == '':
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text[:10])
    except ValueError:
        return None


def _event_text(event: Mapping) -> str:
    parts = [
        event.get('uid'),
        event.get('ical_uid'),
        event.get('iCalUID'),
        event.get('description'),
    ]
    meta = event.get('meta')
    if isinstance(meta, Mapping):
        parts.append(meta.get('intention_uid'))
    return '\n'.join(str(p) for p in parts if p)


def is_covered(intention: Mapping, events: Iterable[Mapping]) -> bool:
    uid = intention_uid(intention['id'])
    return any(uid in _event_text(e) for e in events)


def dated_intentions(intentions: Iterable[Mapping]) -> list[Mapping]:
    """Intentions with a parseable ``by`` date that are not closed."""
    out = []
    for i in intentions:
        if str(i.get('status', 'live')).lower() in ('done', 'dropped', 'closed'):
            continue
        if parse_by_date(i.get('by')) is not None:
            out.append(i)
    return out


def find_uncovered(intentions: Iterable[Mapping], events: Iterable[Mapping]) -> list[Mapping]:
    events = list(events)
    return [i for i in dated_intentions(intentions) if not is_covered(i, events)]


def coverage_report(intentions: Iterable[Mapping], events: Iterable[Mapping]) -> dict:
    intentions = list(intentions)
    events = list(events)
    dated = dated_intentions(intentions)
    uncovered = find_uncovered(dated, events)
    return {
        'dated': len(dated),
        'covered': len(dated) - len(uncovered),
        'uncovered': [{'id': i['id'], 'title': i.get('title', ''), 'by': str(parse_by_date(i['by']))} for i in uncovered],
        'done': len(uncovered) == 0,
    }


def _escape(text: str) -> str:
    return (
        str(text)
        .replace('\\', '\\\\')
        .replace(';', '\\;')
        .replace(',', '\\,')
        .replace('\r\n', '\\n')
        .replace('\n', '\\n')
    )


def _fold(line: str) -> list[str]:
    """RFC 5545 line folding at 75 octets."""
    data = line.encode('utf-8')
    if len(data) <= 75:
        return [line]
    out, chunk, limit = [], b'', 75
    for ch in line:
        b = ch.encode('utf-8')
        if len(chunk) + len(b) > limit:
            out.append(chunk.decode('utf-8'))
            chunk, limit = b'', 74  # continuation lines carry a leading space
        chunk += b
    out.append(chunk.decode('utf-8'))
    return [out[0]] + [' ' + c for c in out[1:]]


def render_ics(intentions: Iterable[Mapping], now: Optional[dt.datetime] = None) -> str:
    """Render all-day VEVENTs (one per dated intention) on its ``by`` date."""
    now = now or dt.datetime.now(dt.timezone.utc)
    stamp = now.astimezone(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Greg//Intentions//EN', 'CALSCALE:GREGORIAN']
    for i in intentions:
        day = parse_by_date(i.get('by'))
        if day is None:
            continue
        uid = intention_uid(i['id'])
        title = i.get('title') or f'Intention {i["id"]}'
        desc = f'Greg intention {i["id"]}.'
        if i.get('done_when'):
            desc += f' Done when: {i["done_when"]}'
        desc += f'\n{uid}'
        lines += [
            'BEGIN:VEVENT',
            f'UID:{uid}',
            f'DTSTAMP:{stamp}',
            f'DTSTART;VALUE=DATE:{day.strftime("%Y%m%d")}',
            f'DTEND;VALUE=DATE:{(day + dt.timedelta(days=1)).strftime("%Y%m%d")}',
            f'SUMMARY:{_escape("Due: " + title)}',
            f'DESCRIPTION:{_escape(desc)}',
            'TRANSP:TRANSPARENT',
            'END:VEVENT',
        ]
    lines.append('END:VCALENDAR')
    folded = [f for line in lines for f in _fold(line)]
    return '\r\n'.join(folded) + '\r\n'

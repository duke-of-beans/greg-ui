"""
Intention <-> Calendar audit (pure logic, no I/O).

Serves the standing rule "plans live in one place: intentions in Greg, dates on
Google Calendar. Done when every dated intention has a calendar entry."

This module is deliberately side-effect free and stdlib-only so it can be
unit-tested without CORTEX or Google credentials:

  - parse_due_date(text)         pull a due date out of free-form intention text
  - audit(intentions, events)    which dated intentions lack a calendar entry
  - build_event_payload(i)       the all-day event that would close a gap
  - format_report(report)        human/Greg-readable summary

Fetching intentions (CORTEX) and events (Google Calendar MCP) and creating the
missing events are separate, later steps; they feed/consume these structures.

Matching rule: an intention is "covered" when a calendar event carries its
marker `[greg-intention:<id>]` in summary or description. Fallback for entries
David made by hand: an event ON the due date whose summary contains the
intention title (case-insensitive).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Optional

MARKER_PREFIX = "greg-intention"

# "By: 2026-12-15", "due 2026-12-15", "deadline: 2026-12-15", "by 2026-12-15"
_DUE_RE = re.compile(
    r"\b(?:by|due|deadline|due\s+date)\b\s*[:\-]?\s*(\d{4})-(\d{2})-(\d{2})",
    re.IGNORECASE,
)
_ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


@dataclass(frozen=True)
class Intention:
    id: str
    title: str
    due: Optional[date] = None


@dataclass
class AuditReport:
    covered: list = field(default_factory=list)  # [(Intention, event)]
    missing: list = field(default_factory=list)  # [Intention]
    undated: list = field(default_factory=list)  # [Intention]

    @property
    def done(self) -> bool:
        """The intention-62 completion condition."""
        return not self.missing


def _to_date(y: str, m: str, d: str) -> Optional[date]:
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def parse_due_date(text: Optional[str]) -> Optional[date]:
    """Extract a due date. Prefers an explicit By/Due/Deadline label; falls back
    to the only ISO date in the text; ambiguous bare dates return None."""
    if not text:
        return None
    m = _DUE_RE.search(text)
    if m:
        return _to_date(*m.groups())
    isos = [_to_date(*g) for g in _ISO_RE.findall(text)]
    isos = [d for d in isos if d]
    return isos[0] if len(isos) == 1 else None


def intention_from_dict(raw: dict) -> Intention:
    """Build an Intention from a loose dict (id, title/text, due/due_date)."""
    text = str(raw.get("title") or raw.get("text") or "")
    due_raw = raw.get("due") or raw.get("due_date")
    due: Optional[date] = None
    if isinstance(due_raw, datetime):
        due = due_raw.date()
    elif isinstance(due_raw, date):
        due = due_raw
    elif isinstance(due_raw, str) and due_raw.strip():
        due = parse_due_date(f"by {due_raw.strip()[:10]}")
    if due is None:
        due = parse_due_date(text)
    return Intention(id=str(raw.get("id", "")), title=text.strip(), due=due)


def marker(intention_id: str) -> str:
    return f"[{MARKER_PREFIX}:{intention_id}]"


def _event_date(event: dict) -> Optional[date]:
    start = event.get("start") or {}
    raw = start.get("date") or start.get("dateTime") or ""
    return parse_due_date(f"by {raw[:10]}") if raw else None


def find_calendar_entry(intention: Intention, events: Iterable[dict]) -> Optional[dict]:
    tag = marker(intention.id)
    events = list(events)
    for ev in events:
        blob = f"{ev.get('summary', '')}\n{ev.get('description', '')}"
        if intention.id and tag in blob:
            return ev
    title = intention.title.strip().lower()
    if title and intention.due:
        for ev in events:
            if _event_date(ev) == intention.due and title in str(ev.get("summary", "")).lower():
                return ev
    return None


def audit(intentions: Iterable[Intention], events: Iterable[dict]) -> AuditReport:
    events = list(events)
    report = AuditReport()
    for i in intentions:
        if i.due is None:
            report.undated.append(i)
            continue
        ev = find_calendar_entry(i, events)
        if ev is None:
            report.missing.append(i)
        else:
            report.covered.append((i, ev))
    return report


def build_event_payload(intention: Intention) -> dict[str, Any]:
    """All-day Google Calendar event body for a dated intention. End date is
    exclusive per the Calendar API. Carries the marker so audit() finds it."""
    if intention.due is None:
        raise ValueError(f"intention {intention.id!r} has no due date")
    return {
        "summary": intention.title,
        "description": f"{marker(intention.id)}\nCreated from a Greg intention.",
        "start": {"date": intention.due.isoformat()},
        "end": {"date": (intention.due + timedelta(days=1)).isoformat()},
    }


def format_report(report: AuditReport) -> str:
    lines = [
        f"Intentions on calendar: {len(report.covered)}, "
        f"missing: {len(report.missing)}, undated: {len(report.undated)}."
    ]
    if report.missing:
        lines.append("Dated but not on the calendar:")
        for i in sorted(report.missing, key=lambda x: x.due):
            lines.append(f"- #{i.id} {i.due.isoformat()} {i.title}")
    lines.append("Done." if report.done else "Not done.")
    return "\n".join(lines)

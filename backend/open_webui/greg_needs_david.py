"""
"What needs David" rollup, pure logic only.

Intention 61: Duet's morning brief and Sunday review should be the only places
David checks for what needs him. Today the signals that need him are scattered
(sprint failures on the /home sprint strip, capacity warnings on the capacity
strip, open gaps in CORTEX) and none of them roll up into one list a brief can
render.

This module is the rollup. It takes the data the existing /home proxy routes
already return (see routers/greg_home.py: /home/sprints, /home/capacity) and
produces a ranked list of NeedItem plus a plain-text section for the brief.

Design rule: silence must never be read as "all clear". If a source could not
be read, the rollup emits an explicit "could not check X" item, and the
"nothing needs you" line is only produced when every source was readable.
That is what lets David trust the brief instead of opening the dashboards.

No I/O, no network, no imports from open_webui: unit-testable in isolation.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Optional

# Severity: lower sorts first.
SEV_BLOCKING = 0  # work is stopped until David acts
SEV_ATTENTION = 1  # something failed or is degraded
SEV_BLIND = 2  # a source could not be read, so the brief is incomplete

# Sprint statuses (as shown by the /home sprint strip) that need David.
SPRINT_FAILED = {'failed', 'error', 'errored', 'timed_out'}
SPRINT_BLOCKED = {'held', 'blocked', 'needs_review', 'awaiting_approval', 'needs_david'}

# Capacity modes at which Greg's own work is constrained.
CAPACITY_CONSTRAINED = {'scarce', 'reserve'}


@dataclass(frozen=True)
class NeedItem:
    source: str  # 'sprints' | 'capacity' | 'gaps'
    severity: int
    title: str
    detail: str = ''
    ref: Optional[str] = None  # e.g. sprint_id, so the brief can link/act


def _sprint_label(s: dict) -> str:
    sid = s.get('sprint_id') or s.get('id') or 'unknown-sprint'
    project = s.get('project')
    return f'{sid} ({project})' if project else str(sid)


def needs_from_sprints(sprints: Optional[list], reachable: bool) -> list[NeedItem]:
    if not reachable:
        return [
            NeedItem(
                source='sprints',
                severity=SEV_BLIND,
                title='Could not check sprints',
                detail='greg-backend was unreachable, so failed or held sprints would not show here.',
            )
        ]
    items: list[NeedItem] = []
    for s in sprints or []:
        status = str(s.get('status') or '').lower()
        label = _sprint_label(s)
        ref = s.get('sprint_id') or s.get('id')
        if status in SPRINT_BLOCKED:
            items.append(
                NeedItem('sprints', SEV_BLOCKING, f'Sprint {label} is {status}', s.get('note') or '', ref)
            )
        elif status in SPRINT_FAILED:
            items.append(
                NeedItem('sprints', SEV_ATTENTION, f'Sprint {label} {status}', s.get('error') or '', ref)
            )
    return items


def needs_from_triage(findings: Optional[list]) -> list[NeedItem]:
    """Escalations from greg/coo_triage.triage_sprints (duck-typed Finding).
    ACT findings are Greg's own work and stay out of David's list."""
    return [
        NeedItem('triage', SEV_ATTENTION, f.action, f'{f.title} ({f.project})', f.sprint_id)
        for f in findings or []
        if f.decision == 'escalate'
    ]


def needs_from_triage_blind(sprints: Optional[list]) -> list[NeedItem]:
    """pending/deferred rows with no created_at cannot be age-triaged (coo_triage
    skips them), so say so rather than imply the queue was fully checked."""
    n = sum(
        1
        for s in sprints or []
        if isinstance(s, dict) and s.get('status') in ('pending', 'deferred') and not s.get('created_at')
    )
    if not n:
        return []
    return [
        NeedItem(
            'triage',
            SEV_BLIND,
            f'Could not age-check {n} queued sprint{"" if n == 1 else "s"}',
            'Rows lack created_at, so stalled-P0 and stale-hold escalations may be missed.',
        )
    ]


def needs_from_capacity(capacity_state: Optional[dict], reachable: bool) -> list[NeedItem]:
    if not reachable or not capacity_state:
        return [
            NeedItem(
                source='capacity',
                severity=SEV_BLIND,
                title='Could not check capacity',
                detail='Capacity state was unreachable; Greg may be paused without it showing here.',
            )
        ]
    mode = str(capacity_state.get('mode') or 'unknown').lower()
    items: list[NeedItem] = []
    if mode == 'unknown':
        items.append(
            NeedItem('capacity', SEV_BLIND, 'Capacity mode is unknown', 'Backend answered but reported no usable mode.')
        )
    elif mode in CAPACITY_CONSTRAINED:
        pct = capacity_state.get('estimated_remaining_pct')
        pct_txt = f' ({pct}% remaining)' if pct is not None else ''
        items.append(NeedItem('capacity', SEV_ATTENTION, f'Capacity is {mode}{pct_txt}', ''))
    if capacity_state.get('claude_code_enabled') is False:
        items.append(
            NeedItem('capacity', SEV_ATTENTION, 'Claude Code lane is paused', 'Queued code sprints will not run.')
        )
    return items


def needs_from_gaps(gap_count: Optional[int], reachable: bool) -> list[NeedItem]:
    """gaps_queue is a CORTEX tool that returns free text today, so the caller
    reduces it to a count. None + reachable=False means it was not read."""
    if not reachable or gap_count is None:
        return [
            NeedItem(
                source='gaps',
                severity=SEV_BLIND,
                title='Could not check open gaps',
                detail='CORTEX gaps_queue was unreachable.',
            )
        ]
    if gap_count > 0:
        noun = 'question' if gap_count == 1 else 'questions'
        return [NeedItem('gaps', SEV_ATTENTION, f'{gap_count} open {noun} for you', '')]
    return []


def rollup(
    *,
    sprints: Optional[list],
    sprints_reachable: bool,
    capacity_state: Optional[dict],
    capacity_reachable: bool,
    gap_count: Optional[int],
    gaps_reachable: bool,
    triage_findings: Optional[list] = None,
) -> list[NeedItem]:
    items = (
        needs_from_sprints(sprints, sprints_reachable)
        + needs_from_triage(triage_findings)
        + (needs_from_triage_blind(sprints) if sprints_reachable else [])
        + needs_from_capacity(capacity_state, capacity_reachable)
        + needs_from_gaps(gap_count, gaps_reachable)
    )
    # Stable: severity first, original source order within a severity.
    return sorted(items, key=lambda i: i.severity)


def gap_count_from_text(text: Optional[str]) -> Optional[int]:
    """Count open gaps from the CORTEX gaps_queue text payload.

    gaps_queue answers with JSON like {"seeds": [...]}. Anything we cannot
    parse returns None -- which the rollup reports as "could not check",
    never as zero. A silent parse failure must not turn into an all clear.
    """
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return None
    if isinstance(parsed, dict):
        seeds = parsed.get('seeds')
    elif isinstance(parsed, list):
        seeds = parsed
    else:
        return None
    if not isinstance(seeds, list):
        return None
    return len(seeds)


def needs_david_payload(
    sprints_source: dict,
    capacity_source: dict,
    gaps_text: Optional[str],
    checked_at: str,
    triage_findings: Optional[list] = None,
) -> dict:
    """Compose the /home/needs-david response from the two proxy payloads
    (already shaped like /home/sprints and /home/capacity return) plus the
    raw gaps_queue text. Kept pure so the route's composition is unit-tested
    without FastAPI, aiohttp or the network.
    """
    gap_count = gap_count_from_text(gaps_text)
    items = rollup(
        sprints=sprints_source.get('sprints'),
        sprints_reachable=bool(sprints_source.get('reachable')),
        capacity_state=capacity_source.get('capacity_state'),
        capacity_reachable=bool(capacity_source.get('reachable')),
        gap_count=gap_count,
        gaps_reachable=gap_count is not None,
        triage_findings=triage_findings,
    )
    return {
        'items': [asdict(i) for i in items],
        'text': render_section(items),
        'checked_at': checked_at,
    }


def render_section(items: list[NeedItem]) -> str:
    """Plain-text "Needs you" section for the morning brief / Sunday review."""
    if not items:
        return 'Needs you: nothing. Sprints, capacity and open questions were all checked.'
    needs = [i for i in items if i.severity != SEV_BLIND]
    blind = [i for i in items if i.severity == SEV_BLIND]
    lines: list[str] = []
    if needs:
        lines.append(f'Needs you ({len(needs)}):')
        for i in needs:
            lines.append(f'- {i.title}' + (f': {i.detail}' if i.detail else ''))
    else:
        lines.append('Needs you: nothing in what could be checked.')
    if blind:
        lines.append('Not checked (do not read this as all clear):')
        for i in blind:
            lines.append(f'- {i.title}' + (f': {i.detail}' if i.detail else ''))
    return '\n'.join(lines)

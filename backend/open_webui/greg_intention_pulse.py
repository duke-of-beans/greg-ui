"""
Intention pulse: the COO check Greg/Duet run over David's live intentions (intention 63).

Goal: every live intention moves week to week without David prompting, and David is only
escalated to when he is actually needed. This module is pure (no network, no DB, no Open WebUI
imports) so it can be fed from CORTEX intention records, the work-order feed, or a test.

Each intention is classified into exactly one bucket:

  needs_david  an open question only David can answer is recorded on it -> escalate with that question
  stuck        no movement for >= stalled_days AND Greg already nudged it >= max_greg_attempts times
               -> escalate to David: Greg's own attempts have run out
  stalled      no movement for >= stalled_days, Greg still has attempts left -> Greg dispatches a next step
  quiet        no movement for >= quiet_days -> Greg queues a next step this week
  moving       moved within quiet_days -> leave it alone

"Parked" (the old meaning: David has to drive it) is deliberately not a bucket. A parked intention
with no David question is just stalled/quiet and lands on Greg's queue.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Optional

BUCKETS = ('needs_david', 'stuck', 'stalled', 'quiet', 'moving')
ESCALATE = ('needs_david', 'stuck')


@dataclass(frozen=True)
class Intention:
    id: str
    title: str
    last_moved_at: Optional[datetime] = None  # last real step (merged PR, shipped note, closed order); None = never
    greg_attempts_since_move: int = 0  # Greg/Duet dispatches since last movement that produced nothing
    david_question: Optional[str] = None  # exact open question only David can answer
    live: bool = True  # done/abandoned intentions are skipped


@dataclass
class Pulse:
    buckets: dict = field(default_factory=lambda: {b: [] for b in BUCKETS})

    @property
    def escalations(self) -> list:
        """What goes to David, most urgent first. Empty list = David does nothing this week."""
        return [item for b in ESCALATE for item in self.buckets[b]]

    @property
    def greg_queue(self) -> list:
        """What Greg/Duet dispatch next step for without asking David, oldest first."""
        return self.buckets['stalled'] + self.buckets['quiet']


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def days_since_move(intention: Intention, now: datetime) -> Optional[float]:
    if intention.last_moved_at is None:
        return None
    return (_aware(now) - _aware(intention.last_moved_at)).total_seconds() / 86400.0


def classify(
    intention: Intention,
    now: datetime,
    quiet_days: float = 7,
    stalled_days: float = 14,
    max_greg_attempts: int = 2,
) -> str:
    if quiet_days <= 0 or stalled_days < quiet_days:
        raise ValueError('need 0 < quiet_days <= stalled_days')
    if intention.david_question and intention.david_question.strip():
        return 'needs_david'
    age = days_since_move(intention, now)
    never_moved = age is None
    if never_moved or age >= stalled_days:
        if intention.greg_attempts_since_move >= max_greg_attempts:
            return 'stuck'
        return 'stalled'
    if age >= quiet_days:
        return 'quiet'
    return 'moving'


def pulse(intentions: Iterable[Intention], now: datetime, **thresholds) -> Pulse:
    """Bucket every live intention. Within a bucket, longest-idle first (never-moved counts as oldest)."""
    out = Pulse()
    for it in intentions:
        if not it.live:
            continue
        bucket = classify(it, now, **thresholds)
        age = days_since_move(it, now)
        out.buckets[bucket].append(
            {
                'id': it.id,
                'title': it.title,
                'bucket': bucket,
                'days_since_move': None if age is None else round(age, 1),
                'greg_attempts_since_move': it.greg_attempts_since_move,
                'david_question': (it.david_question or '').strip() or None,
            }
        )
    for items in out.buckets.values():
        items.sort(key=lambda i: float('inf') if i['days_since_move'] is None else i['days_since_move'], reverse=True)
    return out

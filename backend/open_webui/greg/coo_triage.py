"""
COO triage for the sprint queue (Greg / Duet).

Pure, dependency-free policy: given rows from portfolio.sprint_queue, decide
for each stuck item whether Greg can just move it (ACT) or David has to decide
(ESCALATE). Healthy items produce no finding. No I/O here, so the policy is
unit-testable and the caller (sprint_tool, a scheduled brief) stays thin.

Principle (intention 63): Greg keeps everything moving and escalates only when
a decision truly belongs to David. "Parked" must not silently mean "David has
to drive it".

Row fields used (all from sprint_queue): sprint_id, title, project, priority,
status, lane, created_at, started_at, completed_at, abort_reason,
abort_reason_category. Missing/unparseable timestamps never raise; the item is
treated as having unknown age and is skipped for age-based rules.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, List, Optional

ACT = "act"
ESCALATE = "escalate"

RUNNING_STALE = timedelta(hours=2)
PENDING_STALE = timedelta(hours=24)
P0_PENDING_STALE = timedelta(hours=4)
GREG_HOLD_STALE = timedelta(days=3)
DAVID_HOLD_STALE = timedelta(days=7)
FAILED_WINDOW = timedelta(hours=48)

GREG_HOLD_MARKER = "held by greg"


@dataclass(frozen=True)
class Finding:
    sprint_id: str
    title: str
    project: str
    kind: str  # stuck_running | stalled_pending | stale_greg_hold | stale_hold | repeat_failure | failed_retry
    decision: str  # ACT | ESCALATE
    action: str  # what Greg does, or the question David is asked
    age_hours: Optional[float] = None


def _parse(ts) -> Optional[datetime]:
    if not ts or not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _age(row: dict, now: datetime, *fields: str) -> Optional[timedelta]:
    for f in fields:
        dt = _parse(row.get(f))
        if dt is not None:
            return now - dt
    return None


def _hours(td: Optional[timedelta]) -> Optional[float]:
    return None if td is None else round(td.total_seconds() / 3600, 1)


def triage_sprints(rows: Iterable[dict], now: Optional[datetime] = None) -> List[Finding]:
    """Return findings for items that need attention, escalations first."""
    now = now or datetime.now(timezone.utc)
    rows = [r for r in rows if isinstance(r, dict)]
    findings: List[Finding] = []

    def mk(r, kind, decision, action, age):
        return Finding(
            sprint_id=str(r.get("sprint_id", "?")),
            title=str(r.get("title", "untitled")),
            project=str(r.get("project", "?")),
            kind=kind,
            decision=decision,
            action=action,
            age_hours=_hours(age),
        )

    # Recent non-cancelled failures per (project, title): two in the window
    # means a retry loop is not converging -> David's call.
    recent_failures: dict = {}
    for r in rows:
        if r.get("status") != "failed" or r.get("abort_reason_category") == "cancelled":
            continue
        age = _age(r, now, "completed_at", "created_at")
        if age is not None and age <= FAILED_WINDOW:
            recent_failures.setdefault((r.get("project"), r.get("title")), []).append(r)

    flagged_failures = set()
    for (project, title), group in recent_failures.items():
        if len(group) >= 2:
            latest = group[0]
            findings.append(
                mk(
                    latest,
                    "repeat_failure",
                    ESCALATE,
                    f"'{title}' ({project}) failed {len(group)} times in 48h. "
                    "Retry again, rewrite the brief, or drop it?",
                    _age(latest, now, "completed_at", "created_at"),
                )
            )
            flagged_failures.update(id(g) for g in group)

    for r in rows:
        status = r.get("status")
        if status == "running":
            age = _age(r, now, "started_at", "created_at")
            if age is not None and age > RUNNING_STALE:
                findings.append(
                    mk(r, "stuck_running", ACT, "Check executor; cancel and requeue if no progress.", age)
                )
        elif status == "pending":
            age = _age(r, now, "created_at")
            if age is None:
                continue
            if r.get("priority") == "P0" and age > P0_PENDING_STALE:
                findings.append(
                    mk(
                        r,
                        "stalled_pending",
                        ESCALATE,
                        "P0 has not been picked up in over 4h. Executor down or should this be run by hand?",
                        age,
                    )
                )
            elif age > PENDING_STALE:
                findings.append(
                    mk(r, "stalled_pending", ACT, "Check executor health; re-prioritise or re-queue.", age)
                )
        elif status == "deferred":
            age = _age(r, now, "created_at")
            if age is None:
                continue
            reason = str(r.get("abort_reason") or "").strip().lower()
            if reason == GREG_HOLD_MARKER or not reason:
                if age > GREG_HOLD_STALE:
                    findings.append(
                        mk(r, "stale_greg_hold", ACT, "Greg's own hold has gone stale: resume it or cancel it.", age)
                    )
            elif age > DAVID_HOLD_STALE:
                findings.append(
                    mk(
                        r,
                        "stale_hold",
                        ESCALATE,
                        f"Held for over 7 days (reason: {r.get('abort_reason')}). Resume, cancel, or keep parked?",
                        age,
                    )
                )
        elif status == "failed":
            if id(r) in flagged_failures or r.get("abort_reason_category") == "cancelled":
                continue
            age = _age(r, now, "completed_at", "created_at")
            if age is not None and age <= FAILED_WINDOW:
                findings.append(
                    mk(r, "failed_retry", ACT, "First failure: Greg requeues once with the abort reason attached.", age)
                )

    findings.sort(key=lambda f: (f.decision != ESCALATE, -(f.age_hours or 0)))
    return findings


def render_findings(findings: List[Finding]) -> str:
    """Plain-prose summary: escalations first, one line each."""
    if not findings:
        return "Queue is moving. Nothing needs David."
    esc = [f for f in findings if f.decision == ESCALATE]
    act = [f for f in findings if f.decision == ACT]
    lines: List[str] = []
    if esc:
        lines.append(f"Needs David ({len(esc)}):")
        lines += [f"- {f.action} [{f.sprint_id}]" for f in esc]
    if act:
        lines.append(f"Greg is handling ({len(act)}):")
        lines += [f"- {f.title} ({f.project}): {f.action} [{f.sprint_id}]" for f in act]
    return "\n".join(lines)

import importlib.util
import pathlib
import sys
from datetime import datetime, timedelta, timezone

_path = pathlib.Path(__file__).resolve().parents[1] / "backend/open_webui/greg/coo_triage.py"
_spec = importlib.util.spec_from_file_location("coo_triage", _path)
coo = importlib.util.module_from_spec(_spec)
sys.modules["coo_triage"] = coo  # dataclasses needs the module registered
_spec.loader.exec_module(coo)

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def ago(**kw):
    return (NOW - timedelta(**kw)).isoformat().replace("+00:00", "Z")


def row(**kw):
    base = {"sprint_id": "S1", "title": "T", "project": "P", "priority": "P1", "status": "pending"}
    base.update(kw)
    return base


def test_healthy_queue_has_no_findings():
    rows = [
        row(status="running", started_at=ago(minutes=30)),
        row(sprint_id="S2", status="pending", created_at=ago(hours=1)),
        row(sprint_id="S3", status="completed", completed_at=ago(days=9)),
    ]
    assert coo.triage_sprints(rows, NOW) == []
    assert "Nothing needs David" in coo.render_findings([])


def test_stuck_running_is_greg_action():
    (f,) = coo.triage_sprints([row(status="running", started_at=ago(hours=3))], NOW)
    assert (f.kind, f.decision, f.age_hours) == ("stuck_running", coo.ACT, 3.0)


def test_pending_stale_acts_but_p0_escalates():
    p1 = row(created_at=ago(hours=30))
    p0 = row(sprint_id="S2", priority="P0", created_at=ago(hours=5))
    fs = {f.sprint_id: f for f in coo.triage_sprints([p1, p0], NOW)}
    assert fs["S1"].decision == coo.ACT
    assert fs["S2"].decision == coo.ESCALATE


def test_holds_greg_vs_david():
    greg = row(status="deferred", abort_reason="Held by Greg", created_at=ago(days=4))
    david = row(sprint_id="S2", status="deferred", abort_reason="waiting on legal", created_at=ago(days=8))
    young = row(sprint_id="S3", status="deferred", abort_reason="waiting on legal", created_at=ago(days=2))
    fs = {f.sprint_id: f for f in coo.triage_sprints([greg, david, young], NOW)}
    assert fs["S1"].kind == "stale_greg_hold" and fs["S1"].decision == coo.ACT
    assert fs["S2"].kind == "stale_hold" and fs["S2"].decision == coo.ESCALATE
    assert "S3" not in fs


def test_first_failure_retries_repeat_failure_escalates_once():
    one = row(status="failed", completed_at=ago(hours=5))
    (f,) = coo.triage_sprints([one], NOW)
    assert (f.kind, f.decision) == ("failed_retry", coo.ACT)

    two = [
        row(sprint_id="A", status="failed", completed_at=ago(hours=5)),
        row(sprint_id="B", status="failed", completed_at=ago(hours=2)),
    ]
    fs = coo.triage_sprints(two, NOW)
    assert len(fs) == 1
    assert (fs[0].kind, fs[0].decision) == ("repeat_failure", coo.ESCALATE)


def test_cancelled_and_old_failures_ignored():
    rows = [
        row(status="failed", abort_reason_category="cancelled", completed_at=ago(hours=1)),
        row(sprint_id="S2", status="failed", completed_at=ago(days=5)),
    ]
    assert coo.triage_sprints(rows, NOW) == []


def test_bad_timestamps_do_not_raise():
    rows = [row(status="running", started_at="garbage", created_at=None), "not-a-dict", row(created_at=12)]
    assert coo.triage_sprints(rows, NOW) == []


def test_escalations_sorted_first_and_rendered_first():
    rows = [
        row(sprint_id="ACT", status="running", started_at=ago(hours=10)),
        row(sprint_id="ESC", priority="P0", created_at=ago(hours=6)),
    ]
    fs = coo.triage_sprints(rows, NOW)
    assert [f.sprint_id for f in fs] == ["ESC", "ACT"]
    text = coo.render_findings(fs)
    assert text.index("Needs David") < text.index("Greg is handling")

import importlib.util
import pathlib
import sys
from datetime import datetime, timedelta, timezone

import pytest

_SRC = pathlib.Path(__file__).resolve().parents[1] / 'open_webui' / 'greg_intention_pulse.py'
_spec = importlib.util.spec_from_file_location('greg_intention_pulse', _SRC)
ip = importlib.util.module_from_spec(_spec)
sys.modules['greg_intention_pulse'] = ip  # dataclasses resolve annotations through sys.modules
_spec.loader.exec_module(ip)

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def ago(days):
    return NOW - timedelta(days=days)


def test_moving_quiet_stalled_by_age():
    assert ip.classify(ip.Intention('a', 'A', ago(2)), NOW) == 'moving'
    assert ip.classify(ip.Intention('a', 'A', ago(7)), NOW) == 'quiet'
    assert ip.classify(ip.Intention('a', 'A', ago(14)), NOW) == 'stalled'


def test_never_moved_is_stalled_not_moving():
    assert ip.classify(ip.Intention('a', 'A', None), NOW) == 'stalled'


def test_stuck_only_after_greg_attempts_run_out():
    assert ip.classify(ip.Intention('a', 'A', ago(20), greg_attempts_since_move=1), NOW) == 'stalled'
    assert ip.classify(ip.Intention('a', 'A', ago(20), greg_attempts_since_move=2), NOW) == 'stuck'
    # attempts on a recently-moved intention do not escalate
    assert ip.classify(ip.Intention('a', 'A', ago(3), greg_attempts_since_move=5), NOW) == 'moving'


def test_david_question_wins_and_blank_question_ignored():
    assert ip.classify(ip.Intention('a', 'A', ago(1), david_question='Ship X or Y?'), NOW) == 'needs_david'
    assert ip.classify(ip.Intention('a', 'A', ago(1), david_question='   '), NOW) == 'moving'


def test_naive_datetimes_treated_as_utc():
    naive = (NOW - timedelta(days=8)).replace(tzinfo=None)
    assert ip.classify(ip.Intention('a', 'A', naive), NOW) == 'quiet'


def test_bad_thresholds_rejected():
    with pytest.raises(ValueError):
        ip.classify(ip.Intention('a', 'A', ago(1)), NOW, quiet_days=10, stalled_days=5)


def test_pulse_routes_escalations_and_greg_queue():
    items = [
        ip.Intention('m', 'moving', ago(1)),
        ip.Intention('q', 'quiet', ago(9)),
        ip.Intention('s_old', 'stalled old', ago(40)),
        ip.Intention('s_never', 'never moved', None),
        ip.Intention('k', 'stuck', ago(30), greg_attempts_since_move=3),
        ip.Intention('d', 'ask david', ago(2), david_question='Which domain?'),
        ip.Intention('x', 'done', ago(100), live=False),
    ]
    p = ip.pulse(items, NOW)
    assert [i['id'] for i in p.escalations] == ['d', 'k']
    assert p.escalations[0]['david_question'] == 'Which domain?'
    assert [i['id'] for i in p.greg_queue] == ['s_never', 's_old', 'q']
    assert [i['id'] for i in p.buckets['moving']] == ['m']
    all_ids = {i['id'] for b in p.buckets.values() for i in b}
    assert 'x' not in all_ids


def test_all_moving_means_nothing_for_david():
    p = ip.pulse([ip.Intention('a', 'A', ago(1)), ip.Intention('b', 'B', ago(3))], NOW)
    assert p.escalations == []
    assert p.greg_queue == []

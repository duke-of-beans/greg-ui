import datetime as dt
import importlib.util
import pathlib

_PATH = pathlib.Path(__file__).resolve().parents[1] / 'open_webui' / 'utils' / 'intention_calendar.py'
_spec = importlib.util.spec_from_file_location('intention_calendar', _PATH)
ic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ic)

INTENTIONS = [
    {'id': 62, 'title': 'Plans live in one place', 'by': '2026-12-15', 'done_when': 'every dated intention has a calendar entry'},
    {'id': 63, 'title': 'Undated thing', 'by': None},
    {'id': 64, 'title': 'Ship X, then Y', 'by': dt.date(2027, 1, 3)},
    {'id': 65, 'title': 'Old', 'by': '2026-01-01', 'status': 'done'},
    {'id': 66, 'title': 'Bad date', 'by': 'soon'},
]


def test_parse_by_date():
    assert ic.parse_by_date('2026-12-15') == dt.date(2026, 12, 15)
    assert ic.parse_by_date('2026-12-15T09:00:00Z') == dt.date(2026, 12, 15)
    assert ic.parse_by_date(dt.datetime(2026, 12, 15, 9)) == dt.date(2026, 12, 15)
    assert ic.parse_by_date('') is None
    assert ic.parse_by_date('soon') is None


def test_dated_excludes_undated_closed_and_unparseable():
    assert [i['id'] for i in ic.dated_intentions(INTENTIONS)] == [62, 64]


def test_find_uncovered_matches_uid_in_description_or_uid_field():
    events = [
        {'title': 'whatever', 'description': 'notes\nintention-62@greg'},
        {'title': 'unrelated', 'description': 'intention-6@greg'},
    ]
    assert [i['id'] for i in ic.find_uncovered(INTENTIONS, events)] == [64]
    events.append({'iCalUID': 'intention-64@greg'})
    assert ic.find_uncovered(INTENTIONS, events) == []


def test_uid_prefix_does_not_false_match():
    # intention-6 must not be covered by intention-62's UID
    assert not ic.is_covered({'id': 6}, [{'description': 'intention-62@greg'}])


def test_coverage_report():
    r = ic.coverage_report(INTENTIONS, [{'meta': {'intention_uid': 'intention-62@greg'}}])
    assert r == {
        'dated': 2,
        'covered': 1,
        'uncovered': [{'id': 64, 'title': 'Ship X, then Y', 'by': '2027-01-03'}],
        'done': False,
    }


def test_render_ics_all_day_events_and_roundtrip_coverage():
    now = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)
    out = ic.render_ics(ic.dated_intentions(INTENTIONS), now=now)
    assert out.startswith('BEGIN:VCALENDAR\r\n') and out.endswith('END:VCALENDAR\r\n')
    assert out.count('BEGIN:VEVENT') == 2
    assert 'UID:intention-62@greg' in out
    assert 'DTSTART;VALUE=DATE:20261215' in out
    assert 'DTEND;VALUE=DATE:20261216' in out
    assert 'DTSTAMP:20261211T120000Z' in out
    assert 'SUMMARY:Due: Ship X\\, then Y' in out
    for line in out.split('\r\n'):
        assert len(line.encode('utf-8')) <= 75
    # An imported event carrying the UID counts as coverage.
    assert ic.find_uncovered(INTENTIONS, [{'uid': 'intention-62@greg'}, {'uid': 'intention-64@greg'}]) == []


def test_fold_long_lines():
    folded = ic._fold('DESCRIPTION:' + 'é' * 100)
    assert all(len(f.encode('utf-8')) <= 75 for f in folded)
    assert ''.join([folded[0]] + [f[1:] for f in folded[1:]]) == 'DESCRIPTION:' + 'é' * 100

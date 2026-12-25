import importlib.util
import json
import pathlib
import sys
import types
import unittest

# Load by path: the module is dependency-free, and importing it through the
# open_webui package would pull in the whole app.
_PATH = pathlib.Path(__file__).resolve().parents[1] / 'backend' / 'open_webui' / 'greg_needs_david.py'
_spec = importlib.util.spec_from_file_location('greg_needs_david', _PATH)
nd = importlib.util.module_from_spec(_spec)
sys.modules['greg_needs_david'] = nd  # dataclasses needs the module registered
_spec.loader.exec_module(nd)

OK_CAP = {'mode': 'abundant', 'estimated_remaining_pct': 80, 'claude_code_enabled': True}


def run(**over):
    args = dict(
        sprints=[],
        sprints_reachable=True,
        capacity_state=OK_CAP,
        capacity_reachable=True,
        gap_count=0,
        gaps_reachable=True,
    )
    args.update(over)
    return nd.rollup(**args)


class NeedsDavidTest(unittest.TestCase):
    def test_all_clear_only_when_everything_checked(self):
        items = run()
        self.assertEqual(items, [])
        self.assertIn('nothing', nd.render_section(items))
        self.assertIn('all checked', nd.render_section(items))

    def test_unreachable_sources_are_never_all_clear(self):
        items = run(sprints_reachable=False, capacity_reachable=False, gaps_reachable=False)
        self.assertEqual({i.source for i in items}, {'sprints', 'capacity', 'gaps'})
        self.assertTrue(all(i.severity == nd.SEV_BLIND for i in items))
        text = nd.render_section(items)
        self.assertIn('do not read this as all clear', text)
        self.assertNotIn('all checked', text)

    def test_failed_and_held_sprints_ranked_blocking_first(self):
        sprints = [
            {'sprint_id': 'AUT-1', 'project': 'capitol-gains', 'status': 'failed', 'error': 'exit 1'},
            {'sprint_id': 'AUT-2', 'status': 'held'},
            {'sprint_id': 'AUT-3', 'status': 'running'},
            {'sprint_id': 'AUT-4', 'status': 'pending', 'created_at': '2026-12-25T00:00:00Z'},
        ]
        items = run(sprints=sprints)
        self.assertEqual([i.ref for i in items], ['AUT-2', 'AUT-1'])
        self.assertEqual(items[0].severity, nd.SEV_BLOCKING)
        self.assertIn('capitol-gains', items[1].title)
        self.assertEqual(items[1].detail, 'exit 1')

    def test_status_case_insensitive_and_missing_status_ignored(self):
        items = run(sprints=[{'sprint_id': 'A', 'status': 'FAILED'}, {'sprint_id': 'B'}])
        self.assertEqual([i.ref for i in items], ['A'])

    def test_capacity_constrained_and_code_lane_paused(self):
        items = run(capacity_state={'mode': 'reserve', 'estimated_remaining_pct': 7, 'claude_code_enabled': False})
        titles = [i.title for i in items]
        self.assertIn('Capacity is reserve (7% remaining)', titles)
        self.assertIn('Claude Code lane is paused', titles)

    def test_capacity_unknown_mode_is_blind_not_fine(self):
        items = run(capacity_state={'mode': 'unknown', 'claude_code_enabled': None})
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].severity, nd.SEV_BLIND)

    def test_gap_counts(self):
        self.assertEqual(run(gap_count=1)[0].title, '1 open question for you')
        self.assertEqual(run(gap_count=3)[0].title, '3 open questions for you')

    def test_mixed_render(self):
        items = run(
            sprints=[{'sprint_id': 'AUT-9', 'status': 'blocked', 'note': 'needs API key decision'}],
            gaps_reachable=False,
            gap_count=None,
        )
        text = nd.render_section(items)
        self.assertTrue(text.startswith('Needs you (1):'))
        self.assertIn('- Sprint AUT-9 is blocked: needs API key decision', text)
        self.assertIn('Not checked', text)
        self.assertIn('- Could not check open gaps', text)


class GapCountTest(unittest.TestCase):
    def test_counts_seeds(self):
        self.assertEqual(nd.gap_count_from_text('{"seeds": [{"id": "a"}, {"id": "b"}]}'), 2)
        self.assertEqual(nd.gap_count_from_text('{"seeds": []}'), 0)

    def test_accepts_bare_list(self):
        self.assertEqual(nd.gap_count_from_text('[{"id": "a"}]'), 1)

    def test_unparseable_is_none_not_zero(self):
        for text in (None, '', 'not json', '{"seeds": "nope"}', '{}', '42'):
            with self.subTest(text=text):
                self.assertIsNone(nd.gap_count_from_text(text))


class PayloadTest(unittest.TestCase):
    def src(self, sprints=None, reachable=True):
        return {'sprints': sprints or [], 'reachable': reachable}

    def cap(self, state=OK_CAP, reachable=True):
        return {'capacity_state': state, 'reachable': reachable}

    def test_all_clear_payload(self):
        out = nd.needs_david_payload(
            self.src(), self.cap(), '{"seeds": []}', checked_at='2026-12-17T00:00:00+00:00'
        )
        self.assertEqual(out['items'], [])
        self.assertEqual(out['checked_at'], '2026-12-17T00:00:00+00:00')
        self.assertIn('nothing', out['text'])
        self.assertIn('all checked', out['text'])

    def test_unread_gaps_is_not_all_clear(self):
        out = nd.needs_david_payload(self.src(), self.cap(), None, checked_at='t')
        self.assertEqual([i['source'] for i in out['items']], ['gaps'])
        self.assertEqual(out['items'][0]['severity'], nd.SEV_BLIND)
        self.assertNotIn('all checked', out['text'])

    def test_payload_is_json_serialisable_and_ranked(self):
        out = nd.needs_david_payload(
            self.src(
                [
                    {'sprint_id': 'A', 'status': 'failed'},
                    {'sprint_id': 'B', 'status': 'held'},
                ]
            ),
            self.cap(state={'mode': 'reserve', 'claude_code_enabled': False}),
            '{"seeds": [{"id": "q"}]}',
            checked_at='t',
        )
        self.assertEqual([i['ref'] for i in out['items']], ['B', 'A', None, None, None])
        self.assertEqual(out['items'][0]['severity'], nd.SEV_BLOCKING)
        self.assertEqual([i['severity'] for i in out['items']], [0, 1, 1, 1, 1])
        json.dumps(out)  # the route returns it directly

    def test_triage_escalations_roll_up_but_act_findings_do_not(self):
        F = lambda d, a: types.SimpleNamespace(
            decision=d, action=a, title='T', project='p', sprint_id='S1'
        )
        out = nd.needs_david_payload(
            self.src(), self.cap(), '{"seeds": []}', checked_at='t',
            triage_findings=[F('escalate', 'P0 stalled'), F('act', 'requeue')],
        )
        self.assertEqual([i['title'] for i in out['items']], ['P0 stalled'])
        self.assertEqual(out['items'][0]['ref'], 'S1')
        self.assertIn('P0 stalled', out['text'])

    def test_rows_without_created_at_report_age_blind_spot(self):
        rows = [
            {'sprint_id': 'A', 'status': 'pending'},
            {'sprint_id': 'B', 'status': 'deferred', 'created_at': '2026-12-01T00:00:00Z'},
            {'sprint_id': 'C', 'status': 'deferred'},
        ]
        items = nd.needs_from_triage_blind(rows)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].severity, nd.SEV_BLIND)
        self.assertIn('2 queued sprints', items[0].title)
        self.assertEqual(nd.needs_from_triage_blind([rows[1]]), [])

    def test_unreachable_proxies_become_blind_items(self):
        out = nd.needs_david_payload(
            self.src(reachable=False),
            self.cap(state=None, reachable=False),
            None,
            checked_at='t',
        )
        self.assertEqual({i['source'] for i in out['items']}, {'sprints', 'capacity', 'gaps'})
        self.assertTrue(all(i['severity'] == nd.SEV_BLIND for i in out['items']))


if __name__ == '__main__':
    unittest.main()

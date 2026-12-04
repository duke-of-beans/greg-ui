import importlib.util
import pathlib
import sys
import unittest
from datetime import date

_PATH = (
    pathlib.Path(__file__).resolve().parents[2]
    / "backend" / "open_webui" / "greg" / "intention_calendar.py"
)
_spec = importlib.util.spec_from_file_location("intention_calendar", _PATH)
ic = importlib.util.module_from_spec(_spec)
sys.modules["intention_calendar"] = ic  # dataclasses need the module registered
_spec.loader.exec_module(ic)


class ParseDueDate(unittest.TestCase):
    def test_labelled(self):
        t = "Meta: Plans live in one place. Done when: x. By: 2026-12-15"
        self.assertEqual(ic.parse_due_date(t), date(2026, 12, 15))

    def test_label_wins_over_other_dates(self):
        t = "started 2026-11-01, due 2026-12-15"
        self.assertEqual(ic.parse_due_date(t), date(2026, 12, 15))

    def test_single_bare_iso(self):
        self.assertEqual(ic.parse_due_date("ship on 2027-01-02"), date(2027, 1, 2))

    def test_ambiguous_bare_dates(self):
        self.assertIsNone(ic.parse_due_date("2026-01-01 then 2026-02-02"))

    def test_none_and_invalid(self):
        self.assertIsNone(ic.parse_due_date(None))
        self.assertIsNone(ic.parse_due_date("no date"))
        self.assertIsNone(ic.parse_due_date("By: 2026-13-45"))


class FromDict(unittest.TestCase):
    def test_due_field(self):
        i = ic.intention_from_dict({"id": 62, "title": "Plans", "due": "2026-12-15"})
        self.assertEqual((i.id, i.due), ("62", date(2026, 12, 15)))

    def test_due_from_text(self):
        i = ic.intention_from_dict({"id": "1", "text": "Do it. By: 2026-12-15"})
        self.assertEqual(i.due, date(2026, 12, 15))

    def test_undated(self):
        self.assertIsNone(ic.intention_from_dict({"id": "2", "title": "x"}).due)


class Audit(unittest.TestCase):
    def setUp(self):
        self.a = ic.Intention("62", "Plans live in one place", date(2026, 12, 15))
        self.b = ic.Intention("70", "Renew domain", date(2026, 12, 20))
        self.c = ic.Intention("71", "Someday thing", None)

    def test_marker_match(self):
        ev = {"summary": "x", "description": "[greg-intention:62]",
              "start": {"date": "2026-12-01"}}
        r = ic.audit([self.a], [ev])
        self.assertEqual(r.covered, [(self.a, ev)])
        self.assertTrue(r.done)

    def test_marker_for_other_id_does_not_match(self):
        ev = {"summary": "[greg-intention:620]", "start": {"date": "2026-12-15"}}
        self.assertEqual(ic.audit([self.a], [ev]).missing, [self.a])

    def test_title_on_due_date_fallback(self):
        ev = {"summary": "Renew domain (godaddy)", "start": {"dateTime": "2026-12-20T09:00:00-08:00"}}
        self.assertEqual(len(ic.audit([self.b], [ev]).covered), 1)

    def test_title_on_wrong_date_is_missing(self):
        ev = {"summary": "Renew domain", "start": {"date": "2026-12-21"}}
        self.assertEqual(ic.audit([self.b], [ev]).missing, [self.b])

    def test_undated_not_counted_as_missing(self):
        r = ic.audit([self.c], [])
        self.assertEqual(r.undated, [self.c])
        self.assertTrue(r.done)

    def test_report(self):
        r = ic.audit([self.a, self.b, self.c], [])
        out = ic.format_report(r)
        self.assertIn("missing: 2", out)
        self.assertIn("- #62 2026-12-15 Plans live in one place", out)
        self.assertTrue(out.endswith("Not done."))


class Payload(unittest.TestCase):
    def test_all_day_exclusive_end_and_roundtrip(self):
        i = ic.Intention("62", "Plans", date(2026, 12, 31))
        p = ic.build_event_payload(i)
        self.assertEqual(p["start"], {"date": "2026-12-31"})
        self.assertEqual(p["end"], {"date": "2027-01-01"})
        self.assertTrue(ic.audit([i], [p]).done)

    def test_undated_raises(self):
        with self.assertRaises(ValueError):
            ic.build_event_payload(ic.Intention("1", "x", None))


if __name__ == "__main__":
    unittest.main()

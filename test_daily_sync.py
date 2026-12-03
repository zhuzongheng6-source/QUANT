"""Local optional-dependency checks for safe daily sync, using synthetic records."""

import importlib.util
import json
from datetime import date, datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT / "tools"))
sys.path.extend(
    str(PROJECT / "data/us-equities" / name) for name in ("runtime", "calendar-runtime")
)
HAS_RUNTIME = all(importlib.util.find_spec(name) for name in ("duckdb", "exchange_calendars"))


@unittest.skipUnless(HAS_RUNTIME, "optional personal warehouse runtime")
class DailySync(unittest.TestCase):
    def setUp(self):
        import daily_market

        self.sync = daily_market

    def test_closed_session_and_early_close(self):
        for now, session in [
            ("2026-11-27T15:00:00+00:00", "2026-11-25"),
            ("2026-11-27T19:00:00+00:00", "2026-11-27"),
            ("2026-11-29T17:00:00+00:00", "2026-11-27"),
        ]:
            self.assertEqual(str(self.sync.target_session(datetime.fromisoformat(now))), session)

    def test_anchor_revision_redownload_then_resume_without_network(self):
        m = self.sync
        days = [date(2026, 11, 25), date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1)]
        stamps = [int(m.pd.Timestamp(d, tz=m.NY).timestamp()) for d in days]
        quote = {k: [10] * 4 for k in ("open", "high", "low", "close", "volume")}
        obj = {
            "meta": {"symbol": "TEST", "instrumentType": "EQUITY"},
            "timestamp": stamps,
            "indicators": {"quote": [quote], "adjclose": [{"adjclose": [5, 5, 5, 10]}]},
        }
        blob = json.dumps({"chart": {"result": [obj]}}).encode()
        job = ("Yahoo", "TEST", False, days[0], 1.0, days[0], 10)
        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(m, "get", return_value=blob) as fetch,
        ):
            root = Path(td)
            self.assertIsNone(m.request_job(job, days[-1], root, {})[2])
            self.assertEqual(fetch.call_count, 2)
            self.assertIn("period1=-", fetch.call_args.args[0])
            self.assertIsNone(m.request_job(job, days[-1], root, {})[2])
            self.assertEqual(fetch.call_count, 2)

    def test_blocked_source_does_not_repeat_or_publish(self):
        m = self.sync
        job = ("Nasdaq", "TEST", False, date(2026, 11, 20), None, None, None)
        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(m, "get", side_effect=m.Throttle("600")) as fetch,
        ):
            blocked = {}
            for _ in range(2):
                _, file, error = m.request_job(job, date(2026, 12, 2), Path(td), blocked)
                self.assertIsNone(file)
                self.assertTrue(error)
            self.assertEqual(fetch.call_count, 1)
            self.assertNotIn("Yahoo", blocked)

    def test_bad_publish_preserves_readable_original(self):
        m = self.sync
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            path = root / "original.duckdb"
            with m.duckdb.connect(str(path)) as db:
                db.execute("create table fixture as select 123 as value")
            with patch.object(m, "ROOT", root), patch.object(m, "DB", path):
                with self.assertRaises(m.duckdb.Error):
                    m.publish([], date(2026, 12, 2), None, root, None, ([], []), [])
            with m.duckdb.connect(str(path), read_only=True) as db:
                self.assertEqual(db.execute("select value from fixture").fetchone(), (123,))

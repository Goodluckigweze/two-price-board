"""Recorder and gap-event lifecycle tests."""
import os
import tempfile
import time
import unittest

from tpb.recorder import EventTracker, Recorder


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rec = Recorder(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _assessment(self, verdict="LIVE", net=2.5, raw=4.0):
        return {
            "coin_id": "coin", "symbol": "AAA", "name": "Coin AAA",
            "raw_gap_pct": raw, "direction": "buy DEX sell CEX",
            "best_net_gap_pct": net, "best_size_usd": 1000.0,
            "verdict": verdict,
            "checks": [{"check": "museum", "status": "KILL",
                        "reason": "frozen"}] if verdict == "KILLED" else [],
        }

    def test_summary_counts_and_best_live(self):
        now = time.time()
        self.rec.append_observation(
            {"coin_id": "coin", "symbol": "AAA", "name": "Coin AAA",
             "cex_price": 1.1, "dex_price": 1.0, "raw_gap_pct": 10.0,
             "cex_volume_usd": 1.0, "dex_volume_usd": 1.0,
             "cex_venues": [], "dex_venues": []}, now, 1)
        self.rec.append_assessment(self._assessment("LIVE"), now, 1)
        self.rec.append_assessment(self._assessment("WATCH", net=0.2), now, 1)
        self.rec.append_assessment(self._assessment("KILLED"), now, 1)
        self.rec.append_kill(self._assessment("KILLED"), now, 1)
        s = self.rec.summarize()
        self.assertEqual(s["observations"], 1)
        self.assertEqual(s["assessments"], 3)
        self.assertEqual(s["verdicts"], {"LIVE": 1, "WATCH": 1, "KILLED": 1})
        self.assertEqual(len(s["kills"]), 1)
        self.assertEqual(s["kills"][0]["reasons"], ["frozen"])
        self.assertEqual(s["best_live"]["symbol"], "AAA")

    def test_daily_summary_writes_a_file(self):
        path = self.rec.write_daily_summary("2026-12-07")
        self.assertTrue(os.path.exists(path))
        with open(path) as fh:
            text = fh.read()
        self.assertIn("Coingecko", text)
        self.assertIn("2026-12-07", text)


class EventLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rec = Recorder(self.tmp.name)
        self.tracker = EventTracker(self.rec)

    def tearDown(self):
        self.tmp.cleanup()

    def test_open_update_close(self):
        t0 = time.time()
        # Below the event threshold: nothing happens.
        self.assertIsNone(self.tracker.update("c", "AAA", 0.5, None, None, t0, 1))
        self.assertEqual(self.tracker.cycles_open("c"), 0)
        # Crossing 1% opens the event.
        rec = self.tracker.update("c", "AAA", 1.5, 0.4, "WATCH", t0 + 60, 2)
        self.assertEqual(rec["kind"], "opened")
        self.assertEqual(self.tracker.cycles_open("c"), 1)
        # Still wide: update, peak tracking, cycle count grows.
        self.tracker.update("c", "AAA", 2.5, 0.9, "WATCH", t0 + 120, 3)
        self.assertEqual(self.tracker.cycles_open("c"), 2)
        ev = self.tracker.open_events["c"]
        self.assertEqual(ev["peak_raw_gap_pct"], 2.5)
        self.assertEqual(ev["peak_net_gap_pct"], 0.9)
        # Falling back under 1% closes it with a lifetime.
        rec = self.tracker.update("c", "AAA", 0.3, None, None, t0 + 180, 4)
        self.assertEqual(rec["kind"], "closed")
        self.assertEqual(rec["cycles_open"], 2)
        self.assertEqual(self.tracker.cycles_open("c"), 0)

    def test_open_events_survive_a_restart(self):
        t0 = time.time()
        self.tracker.update("c", "AAA", 1.5, 0.4, "WATCH", t0, 1)
        self.tracker.update("c", "AAA", 1.8, 0.5, "WATCH", t0 + 60, 2)
        rebuilt = EventTracker(self.rec)  # replays events.jsonl
        self.assertEqual(rebuilt.cycles_open("c"), 2)
        self.assertEqual(rebuilt.open_events["c"]["peak_raw_gap_pct"], 1.8)


if __name__ == "__main__":
    unittest.main()

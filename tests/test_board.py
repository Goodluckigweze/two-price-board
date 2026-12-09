"""Tests for the board renderer (tpb.board).

Each test builds a small fixture store in a temp directory, in the same
JSONL shape the recorder writes, and renders the page from it.
"""
import json
import os
import tempfile
import unittest

from tpb import board

BASE_TS = 1796671766.0  # 2026-12-07, matches the real store's first run


def assessment(**overrides):
    rec = {
        "ts": BASE_TS, "cycle": 1, "coin_id": "aave", "symbol": "AAVE",
        "name": "Aave", "cex_price": 84.955, "dex_price": 84.69,
        "cex_venues": ["binance", "kraken"], "dex_venues": ["meteora"],
        "cex_volume_usd": 1000000.0, "dex_volume_usd": 50000.0,
        "cex_ts": BASE_TS - 60, "dex_ts": BASE_TS - 90,
        "raw_gap_pct": 0.31, "direction": "buy DEX sell CEX",
        "cost_stack": {
            "cex_taker_fee_pct": 0.1, "dex_pool_fee_pct": 0.2,
            "half_spread_pct": 0.05, "cex_spread_source": "tickers",
            "dex_spread_source": "tickers", "tax_pct": 0.0,
            "flat_fees_usd": 2.02, "withdrawal_fee_usd_assumption": 2.0,
            "network_fee_usd_allowance": 0.02,
            "impact_method": "constant-product approximation on the largest pool",
            "quote_depth_usd": 20334.67,
        },
        "sizes": [
            {"size_usd": 100.0, "impact_pct": 0.49, "flat_fee_pct": 2.02,
             "total_cost_pct": 2.86, "net_gap_pct": -2.55},
            {"size_usd": 500.0, "impact_pct": 2.4, "flat_fee_pct": 0.404,
             "total_cost_pct": 3.15, "net_gap_pct": -2.84},
        ],
        "best_net_gap_pct": -2.55, "best_size_usd": 100.0,
        "max_viable_size_usd": 0.0,
        "main_pool": {"address": "PoolAddr", "name": "AAVE / USDC",
                      "reserve_usd": 40669.35, "swaps_h24": 356,
                      "volume_h24_usd": 6507.14, "dex": "raydium-clmm"},
        "checks": [
            {"check": "museum", "status": "PASS",
             "reason": "pool side is trading"},
            {"check": "clock", "status": "CAUTION",
             "reason": "ticker timestamps are 30s apart"},
        ],
        "verdict": "WATCH",
        "verdict_reason": "best net gap -2.55% is under the 0.5% live bar after costs",
        "mint": {"mint": "MintAddr", "program": "spl-token",
                 "freeze_authority": False, "transfer_fee_bps": 0,
                 "extensions": [], "error": None, "fetched_at": BASE_TS},
    }
    rec.update(overrides)
    return rec


def observation(coin_id="aave", symbol="AAVE", name="Aave", raw=0.31,
                ts=BASE_TS, cycle=1):
    return {"ts": ts, "cycle": cycle, "coin_id": coin_id, "symbol": symbol,
            "name": name, "cex_price": 84.955, "dex_price": 84.69,
            "raw_gap_pct": raw, "cex_volume_usd": 1000000.0,
            "dex_volume_usd": 50000.0, "cex_venues": ["binance"],
            "dex_venues": ["meteora"]}


def live_assessment():
    sizes = [
        {"size_usd": 100.0, "impact_pct": 0.2, "flat_fee_pct": 2.02,
         "total_cost_pct": 2.57, "net_gap_pct": 1.43},
        {"size_usd": 500.0, "impact_pct": 0.9, "flat_fee_pct": 0.404,
         "total_cost_pct": 1.65, "net_gap_pct": 2.35},
    ]
    return assessment(
        coin_id="orbit", symbol="ORBT", name="Orbit Token",
        raw_gap_pct=4.0, best_net_gap_pct=2.35, best_size_usd=500.0,
        max_viable_size_usd=500.0, sizes=sizes, verdict="LIVE",
        verdict_reason="net gap clears the live bar at $500")


def kill_record():
    return {"ts": BASE_TS + 300, "cycle": 1, "coin_id": "io",
            "symbol": "IO", "name": "io.net",
            "apparent_raw_gap_pct": 0.34, "direction": "buy DEX sell CEX",
            "reasons": ["main pool recorded zero swaps in the last 24 hours; "
                        "the price is frozen"]}


class StoreMixin:
    def write_store(self, observations=(), assessments=(), kills=(),
                    events=()):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, True))
        for fname, rows in (("observations.jsonl", observations),
                            ("assessments.jsonl", assessments),
                            ("kills.jsonl", kills),
                            ("events.jsonl", events)):
            with open(os.path.join(tmp, fname), "w", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(json.dumps(row) + "\n")
        return tmp


class TestFullBoard(StoreMixin, unittest.TestCase):
    def test_all_three_sections_render(self):
        data_dir = self.write_store(
            observations=[observation(),
                          observation("orbit", "ORBT", "Orbit Token", 4.0)],
            assessments=[live_assessment(), assessment()],
            kills=[kill_record()])
        page = board.render_board(data_dir)
        self.assertIn("Live gaps", page)
        self.assertIn("Near misses", page)
        self.assertIn("The graveyard", page)
        self.assertIn("Data by Coingecko API", page)

    def test_live_card_shows_itemised_cost_stack(self):
        data_dir = self.write_store(
            observations=[observation("orbit", "ORBT", "Orbit Token", 4.0)],
            assessments=[live_assessment()])
        page = board.render_board(data_dir)
        self.assertIn("Orbit Token", page)
        self.assertIn("Exchange taker fee", page)
        self.assertIn("Solana pool fee", page)
        self.assertIn("Price impact at $500", page)
        self.assertIn("Withdrawal fee, flat, an assumption", page)
        self.assertIn("Total cost", page)
        self.assertIn("Net gap at $500", page)
        self.assertIn("Largest size the gap can take", page)
        self.assertIn("Dead pool check", page)
        self.assertIn("Price stamp", page)

    def test_kill_renders_reason_in_plain_words(self):
        data_dir = self.write_store(
            observations=[observation()],
            assessments=[assessment()],
            kills=[kill_record()])
        page = board.render_board(data_dir)
        self.assertIn("io.net", page)
        self.assertIn("zero swaps in the last 24 hours", page)
        self.assertIn("Apparent gap", page)


class TestEmptyLiveState(StoreMixin, unittest.TestCase):
    def test_all_watch_store_renders_honest_empty_state(self):
        data_dir = self.write_store(
            observations=[observation()],
            assessments=[assessment()])
        page = board.render_board(data_dir)
        self.assertIn("No live gaps right now", page)
        self.assertIn("Near misses", page)
        self.assertIn("Aave", page)
        self.assertNotIn('class="card live"', page)

    def test_empty_store_renders_without_crashing(self):
        data_dir = self.write_store()
        page = board.render_board(data_dir)
        self.assertIn("No data recorded yet", page)
        self.assertIn("Data by Coingecko API", page)


class TestReadOnly(StoreMixin, unittest.TestCase):
    def test_render_does_not_modify_the_store(self):
        data_dir = self.write_store(
            observations=[observation()], assessments=[assessment()],
            kills=[kill_record()])
        before = {}
        for fname in os.listdir(data_dir):
            path = os.path.join(data_dir, fname)
            with open(path, "rb") as fh:
                before[fname] = fh.read()
        board.render_board(data_dir)
        after = {}
        for fname in os.listdir(data_dir):
            path = os.path.join(data_dir, fname)
            with open(path, "rb") as fh:
                after[fname] = fh.read()
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()

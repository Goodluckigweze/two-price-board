"""Cost stack maths and credible-price tests."""
import time
import unittest

from tests.fixtures import pool, ticker
from tpb import config, engine, solana


def clean_mint():
    raw = bytes(82)  # legacy mint, freeze tag 0
    return solana.parse_mint(raw, solana.TOKEN_PROGRAM, "MintAddr")


class CrediblePriceTests(unittest.TestCase):
    def test_filters_stale_anomaly_thin_and_wrong_venue(self):
        now = time.time()
        tickers = [
            ticker("binance", 10.0, ts=now),
            ticker("binance", 10.4, ts=now),
            ticker("binance", 99.0, stale=True, ts=now),
            ticker("binance", 1.0, anomaly=True, ts=now),
            ticker("binance", 5.0, volume=100.0, ts=now),       # under floor
            ticker("some-unknown-venue", 7.0, ts=now),          # not a CEX
        ]
        rows = engine.credible_rows(tickers, config.CEX_VENUES)
        self.assertEqual(len(rows), 2)
        summary = engine.side_summary(rows)
        self.assertAlmostEqual(summary["price"], 10.2)  # median of 10.0, 10.4
        self.assertEqual(summary["venues"], ["binance"])

    def test_empty_rows_give_no_summary(self):
        self.assertIsNone(engine.side_summary([]))


class CostStackTests(unittest.TestCase):
    def test_price_impact_formula(self):
        # x*y=k: trading $500 into $5,000 of quote depth costs 500/5500.
        self.assertAlmostEqual(engine.price_impact_pct(500.0, 5000.0),
                               500.0 / 5500.0 * 100.0)
        self.assertEqual(engine.price_impact_pct(100.0, 0.0), float("inf"))
        self.assertEqual(engine.price_impact_pct(0.0, 5000.0), 0.0)

    def test_net_gap_at_size_hand_computed(self):
        # raw 5%, pct costs 1.0, flat $2.02, depth $10,000, size $1,000:
        # impact = 1000/11000 = 9.0909%, flat = 0.202%, total = 10.2929%
        row = engine.net_gap_at_size(5.0, 1.0, 2.02, 10_000.0, 1000.0)
        self.assertAlmostEqual(row["impact_pct"], 1000.0 / 11000.0 * 100.0)
        self.assertAlmostEqual(row["flat_fee_pct"], 0.202)
        self.assertAlmostEqual(row["net_gap_pct"],
                               5.0 - (1.0 + 1000.0 / 11000.0 * 100.0 + 0.202))

    def test_flat_fees_hit_small_sizes_hardest(self):
        rows = engine.evaluate_sizes(10.0, 0.5, 2.02, 1_000_000.0)
        by_size = {r["size_usd"]: r for r in rows}
        self.assertGreater(by_size[100.0]["flat_fee_pct"],
                           by_size[5000.0]["flat_fee_pct"])
        self.assertGreater(by_size[5000.0]["impact_pct"],
                           by_size[100.0]["impact_pct"])

    def test_max_viable_size_band(self):
        # Deep pool, fat gap: viable well past the ladder, dead by the cap.
        viable = engine.max_viable_size(8.0, 1.0, 2.02, 250_000.0)
        self.assertGreater(viable, 5000.0)
        self.assertLess(viable, 50_000.0)

    def test_max_viable_size_zero_when_costs_eat_everything(self):
        self.assertEqual(engine.max_viable_size(0.5, 1.0, 2.02, 250_000.0), 0.0)
        self.assertEqual(engine.max_viable_size(8.0, 1.0, 2.02, 0.0), 0.0)


class AssessTests(unittest.TestCase):
    def _inputs(self, cex_price=1.10, dex_price=1.00, now=None, pools=None,
                mint=None, cex_ts=None, dex_ts=None):
        now = now or time.time()
        tickers_cex = [ticker("binance", cex_price, volume=1_000_000.0,
                              spread=0.1, ts=cex_ts if cex_ts is not None else now)]
        tickers_dex = [ticker("raydium", dex_price, volume=500_000.0,
                              spread=0.2, ts=dex_ts if dex_ts is not None else now)]
        return (engine.credible_rows(tickers_cex, config.CEX_VENUES),
                engine.credible_rows(tickers_dex, config.SOL_DEX_VENUES),
                pools if pools is not None else [pool()],
                mint if mint is not None else clean_mint())

    def test_live_verdict_on_a_real_gap(self):
        now = time.time()
        cex_rows, dex_rows, pools, mint = self._inputs(now=now)
        a = engine.assess("coin", "AAA", "Coin AAA", cex_rows, dex_rows,
                          pools, mint, True, 0, now)
        self.assertEqual(a["verdict"], "LIVE")
        self.assertAlmostEqual(a["raw_gap_pct"], 10.0)
        self.assertEqual(a["direction"], "buy DEX sell CEX")
        self.assertGreater(a["best_net_gap_pct"], config.LIVE_NET_MIN_PCT)
        self.assertGreater(a["max_viable_size_usd"], 0)
        # The one-sided check cannot be supported by the data and must say
        # so, without blocking an otherwise clean LIVE verdict.
        one_sided = [c for c in a["checks"] if c["check"] == "one_sided"][0]
        self.assertEqual(one_sided["status"], engine.UNKNOWN)

    def test_watch_verdict_when_costs_eat_the_gap(self):
        now = time.time()
        cex_rows, dex_rows, pools, mint = self._inputs(cex_price=1.008, now=now)
        a = engine.assess("coin", "AAA", "Coin AAA", cex_rows, dex_rows,
                          pools, mint, True, 0, now)
        self.assertEqual(a["verdict"], "WATCH")

    def test_no_credible_side_no_assessment(self):
        now = time.time()
        a = engine.assess("coin", "AAA", "Coin AAA", [], [], [pool()],
                          clean_mint(), True, 0, now)
        self.assertIsNone(a)


if __name__ == "__main__":
    unittest.main()

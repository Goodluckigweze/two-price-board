"""Trap check tests: each check, plus verdict-level consequences."""
import struct
import time
import unittest

from tests.fixtures import pool, ticker
from tests.test_engine import clean_mint
from tpb import config, engine, solana


def side(price=1.0, volume=500_000.0, ts=None, traded=None):
    now = time.time()
    rows = engine.credible_rows(
        [ticker("raydium", price, volume=volume, ts=ts if ts is not None else now,
                traded=traded if traded is not None else now)],
        config.SOL_DEX_VENUES)
    return engine.side_summary(rows)


class MuseumTests(unittest.TestCase):
    def test_old_last_trade_kills(self):
        now = time.time()
        stale = side(traded=now - 7 * 3600)
        result = engine.check_museum(stale, engine.pool_summary([pool()]), now)
        self.assertEqual(result["status"], engine.KILL)

    def test_zero_swaps_kills(self):
        now = time.time()
        result = engine.check_museum(side(), engine.pool_summary([pool(swaps=0)]), now)
        self.assertEqual(result["status"], engine.KILL)

    def test_fresh_pool_passes(self):
        now = time.time()
        result = engine.check_museum(side(), engine.pool_summary([pool()]), now)
        self.assertEqual(result["status"], engine.PASS)


class PaintedTests(unittest.TestCase):
    def test_handful_of_trades_kills(self):
        result = engine.check_painted(engine.pool_summary([pool(swaps=4)]))
        self.assertEqual(result["status"], engine.KILL)

    def test_thin_trade_count_cautions(self):
        result = engine.check_painted(engine.pool_summary([pool(swaps=20)]))
        self.assertEqual(result["status"], engine.CAUTION)

    def test_busy_pool_passes(self):
        result = engine.check_painted(engine.pool_summary([pool(swaps=900)]))
        self.assertEqual(result["status"], engine.PASS)


class ThinFloorTests(unittest.TestCase):
    def test_tiny_reserves_kill(self):
        pools = engine.pool_summary([pool(reserve=2_000.0)])
        result = engine.check_thin_floor(pools, 1_000.0)
        self.assertEqual(result["status"], engine.KILL)

    def test_deep_pool_passes(self):
        pools = engine.pool_summary([pool(reserve=2_000_000.0)])
        result = engine.check_thin_floor(pools, 1_000_000.0)
        self.assertEqual(result["status"], engine.PASS)

    def test_no_pool_data_is_unknown(self):
        result = engine.check_thin_floor(engine.pool_summary([]), 0.0)
        self.assertEqual(result["status"], engine.UNKNOWN)


class ClockTests(unittest.TestCase):
    def _assess_with_skew(self, skew_s):
        now = time.time()
        cex_rows = engine.credible_rows(
            [ticker("binance", 1.10, volume=1_000_000.0, ts=now)], config.CEX_VENUES)
        dex_rows = engine.credible_rows(
            [ticker("raydium", 1.00, volume=500_000.0, ts=now - skew_s)],
            config.SOL_DEX_VENUES)
        return engine.assess("coin", "AAA", "Coin AAA", cex_rows, dex_rows,
                             [pool()], clean_mint(), True, 0, now)

    def test_wide_skew_marks_unverified_never_live(self):
        a = self._assess_with_skew(config.CLOCK_MAX_SKEW_S + 120)
        self.assertEqual(a["verdict"], "UNVERIFIED")

    def test_aligned_clocks_can_be_live(self):
        a = self._assess_with_skew(5)
        self.assertEqual(a["verdict"], "LIVE")


class CageTests(unittest.TestCase):
    # check_cage reads only the DEX side's 24h volume; a summary dict is
    # the honest fixture (a real ticker under the volume floor would not
    # survive the credible filter in the first place).
    def test_persistent_gap_with_dead_pool_side_kills(self):
        result = engine.check_cage(3, 3.0, {"volume_usd": 400.0})
        self.assertEqual(result["status"], engine.KILL)
        self.assertIn("proxy", result["reason"])

    def test_young_gap_does_not_kill(self):
        result = engine.check_cage(1, 3.0, {"volume_usd": 400.0})
        self.assertEqual(result["status"], engine.PASS)

    def test_persistent_gap_with_live_volume_only_cautions(self):
        result = engine.check_cage(4, 3.0, {"volume_usd": 50_000.0})
        self.assertEqual(result["status"], engine.CAUTION)


class FakeTwinTests(unittest.TestCase):
    def test_mint_mismatch_kills(self):
        result = engine.check_fake_twin(False, engine.pool_summary([pool()]), side())
        self.assertEqual(result["status"], engine.KILL)

    def test_volume_without_pools_kills(self):
        result = engine.check_fake_twin(True, engine.pool_summary([]),
                                        side(volume=50_000.0))
        self.assertEqual(result["status"], engine.KILL)

    def test_verified_mint_with_pools_passes(self):
        result = engine.check_fake_twin(True, engine.pool_summary([pool()]), side())
        self.assertEqual(result["status"], engine.PASS)


def mint_with_fee(bps):
    """Token-2022 mint carrying a TransferFeeConfig with the given bps."""
    raw = bytearray(166 + 4 + 108)
    raw[165] = 1  # Token-2022 account-type byte: mint
    # extension region: one TransferFeeConfig entry at offset 166
    struct.pack_into("<HH", raw, 166, 1, 108)
    v = 166 + 4
    struct.pack_into("<H", raw, v + 88, bps)    # older fee
    struct.pack_into("<H", raw, v + 106, bps)   # newer fee
    return solana.parse_mint(bytes(raw), solana.TOKEN2022_PROGRAM, "MintAddr")


class TaxTests(unittest.TestCase):
    def test_moderate_fee_is_added_to_the_stack(self):
        check, tax_pct = engine.check_tax(mint_with_fee(300))
        self.assertEqual(check["status"], engine.CAUTION)
        self.assertAlmostEqual(tax_pct, 6.0)  # 3% on each of two transfers

    def test_predatory_fee_kills(self):
        check, _ = engine.check_tax(mint_with_fee(1500))
        self.assertEqual(check["status"], engine.KILL)

    def test_freeze_authority_cautions(self):
        raw = bytearray(82)
        struct.pack_into("<I", raw, 46, 1)  # freeze authority set
        info = solana.parse_mint(bytes(raw), solana.TOKEN_PROGRAM, "MintAddr")
        check, tax_pct = engine.check_tax(info)
        self.assertEqual(check["status"], engine.CAUTION)
        self.assertEqual(tax_pct, 0.0)
        self.assertIn("freeze", check["reason"])

    def test_clean_mint_passes(self):
        check, tax_pct = engine.check_tax(clean_mint())
        self.assertEqual(check["status"], engine.PASS)
        self.assertEqual(tax_pct, 0.0)

    def test_unreadable_mint_is_unknown_and_blocks_live(self):
        info = solana.MintInfo("MintAddr")
        info.error = "RPC read failed"
        check, _ = engine.check_tax(info)
        self.assertEqual(check["status"], engine.UNKNOWN)
        now = time.time()
        cex_rows = engine.credible_rows(
            [ticker("binance", 1.10, volume=1_000_000.0, ts=now)], config.CEX_VENUES)
        dex_rows = engine.credible_rows(
            [ticker("raydium", 1.00, volume=500_000.0, ts=now)],
            config.SOL_DEX_VENUES)
        a = engine.assess("coin", "AAA", "Coin AAA", cex_rows, dex_rows,
                          [pool()], info, True, 0, now)
        self.assertEqual(a["verdict"], "UNVERIFIED")


class OneSidedTests(unittest.TestCase):
    def test_split_not_exposed_reports_unknown(self):
        result = engine.check_one_sided(engine.pool_summary([pool()]))
        self.assertEqual(result["status"], engine.UNKNOWN)
        self.assertIn("split", result["reason"])


if __name__ == "__main__":
    unittest.main()

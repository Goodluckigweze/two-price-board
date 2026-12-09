"""Universe builder tests with a stub CoinGecko client."""
import unittest

from tests.fixtures import ticker
from tpb.universe import build_universe, symbol_excluded


class FakeClient:
    def __init__(self, markets, tickers, platforms):
        self._markets = markets
        self._tickers = tickers
        self._platforms = platforms
        self.ticker_calls = []

    def markets_solana_ecosystem(self, per_page=250, page=1):
        return self._markets

    def tickers_all_pages(self, coin_id):
        self.ticker_calls.append(coin_id)
        return self._tickers[coin_id]

    def coin_platforms(self, coin_id):
        return self._platforms[coin_id]


def market(coin_id, symbol, name):
    return {"id": coin_id, "symbol": symbol, "name": name}


class SymbolFilterTests(unittest.TestCase):
    def test_stables_and_wrapped_excluded(self):
        self.assertEqual(symbol_excluded("USDC", "USD Coin"), "stablecoin")
        self.assertEqual(symbol_excluded("wSOL", "Wrapped SOL"), "wrapped duplicate")
        self.assertEqual(symbol_excluded("XYZ", "Wrapped Something"), "wrapped duplicate")
        self.assertIsNone(symbol_excluded("ORCA", "Orca"))


class BuildUniverseTests(unittest.TestCase):
    def setUp(self):
        both = [ticker("binance", 1.0), ticker("raydium", 1.0)]
        self.client = FakeClient(
            markets=[
                market("good", "GOOD", "Good Coin"),
                market("cexonly", "CEX", "Cex Only"),
                market("nomint", "NOM", "No Mint"),
                market("dupe", "DUP", "Dupe Mint"),
                market("stable", "USDC", "USD Coin"),
            ],
            tickers={
                "good": both,
                "cexonly": [ticker("binance", 1.0)],
                "nomint": both,
                "dupe": both,
            },
            platforms={
                "good": {"solana": "MintGOOD"},
                "nomint": {"ethereum": "0xabc"},
                "dupe": {"solana": "MintGOOD"},
            },
        )

    def test_only_dual_listed_mint_verified_tokens_enter(self):
        entries, excluded = build_universe(self.client)
        self.assertEqual([e.coin_id for e in entries], ["good"])
        self.assertEqual(entries[0].mint, "MintGOOD")
        self.assertTrue(entries[0].mint_verified)
        reasons = {e["coin_id"]: e["reason"] for e in excluded}
        self.assertIn("no credible Solana DEX", reasons["cexonly"])
        self.assertIn("no Solana mint", reasons["nomint"])
        self.assertIn("duplicate mint", reasons["dupe"])
        self.assertEqual(reasons["stable"], "stablecoin")

    def test_stablecoin_never_reaches_the_ticker_fetch(self):
        build_universe(self.client)
        self.assertNotIn("stable", self.client.ticker_calls)


if __name__ == "__main__":
    unittest.main()

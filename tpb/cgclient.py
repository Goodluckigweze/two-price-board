"""CoinGecko API client.

The API key is read from the COINGECKO_API_KEY environment variable only.
In production runs it arrives via the vault wrapper (run_fantasy_cmd.py),
which injects a surrogate that is swapped for the real key in transit.
The key is never printed and never stored.
"""
import json
import os
import time
import urllib.error
import urllib.request

from . import config


class CGError(Exception):
    pass


class CGClient:
    def __init__(self, api_key=None, base=config.CG_BASE, pause_s=config.API_CALL_PAUSE_S):
        self.api_key = api_key if api_key is not None else os.environ.get("COINGECKO_API_KEY", "")
        self.base = base
        self.pause_s = pause_s
        self.request_count = 0

    def _get(self, path):
        if not self.api_key:
            raise CGError("COINGECKO_API_KEY is not set; run via the vault wrapper")
        url = self.base + path
        last_err = None
        for attempt in range(4):
            req = urllib.request.Request(url, headers={"x-cg-pro-api-key": self.api_key})
            try:
                with urllib.request.urlopen(req, timeout=40) as resp:
                    self.request_count += 1
                    if self.pause_s:
                        time.sleep(self.pause_s)
                    return json.load(resp)
            except urllib.error.HTTPError as e:
                last_err = e
                if e.code in (429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise CGError(f"GET {path} failed: HTTP {e.code}") from e
            except Exception as e:  # connection resets etc: retry a little
                last_err = e
                if attempt < 3:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise CGError(f"GET {path} failed: {e}") from e
        raise CGError(f"GET {path} failed: {last_err}")

    # -- endpoints used by the board -------------------------------------

    def markets_solana_ecosystem(self, per_page=250, page=1):
        """Top Solana-ecosystem coins by 24h volume (one markets page)."""
        data = self._get(
            "/coins/markets?category=solana-ecosystem&vs_currency=usd"
            f"&order=volume_desc&per_page={per_page}&page={page}"
        )
        return data or []

    def tickers_all_pages(self, coin_id, max_pages=config.TICKER_MAX_PAGES):
        """Every ticker for a coin, walking all pages (100 per page)."""
        out = []
        for page in range(1, max_pages + 1):
            data = self._get(
                f"/coins/{coin_id}/tickers?include_exchange_logo=false&page={page}"
            )
            batch = (data or {}).get("tickers") or []
            out.extend(batch)
            if len(batch) < 100:
                break
        return out

    def coin_platforms(self, coin_id):
        """The coin's platform addresses, e.g. {'solana': '<mint>'}."""
        data = self._get(
            f"/coins/{coin_id}?localization=false&tickers=false"
            "&market_data=false&community_data=false&developer_data=false"
            "&sparkline=false"
        )
        return (data or {}).get("platforms") or {}

    def token_pools(self, mint, page=1):
        """Onchain pools for a Solana mint, as returned (unsorted)."""
        data = self._get(f"/onchain/networks/solana/tokens/{mint}/pools?page={page}")
        return (data or {}).get("data") or []

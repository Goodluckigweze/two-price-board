"""Shared fixture builders for the Two Price Board tests."""
import time
from datetime import datetime, timezone


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def ticker(venue, price, volume=100_000.0, spread=0.1, ts=None, traded=None,
           stale=False, anomaly=False):
    now = ts if ts is not None else time.time()
    return {
        "market": {"name": venue, "identifier": venue},
        "converted_last": {"usd": price},
        "converted_volume": {"usd": volume},
        "bid_ask_spread_percentage": spread,
        "timestamp": iso(now),
        "last_traded_at": iso(traded if traded is not None else now),
        "last_fetch_at": iso(now),
        "is_stale": stale,
        "is_anomaly": anomaly,
        "target": "USDT",
        "base": "XXX",
    }


def pool(reserve=1_000_000.0, swaps=1000, dex="raydium", name="AAA / USDC",
         vol_h24=500_000.0):
    return {
        "attributes": {
            "address": "PoolAddress111",
            "name": name,
            "reserve_in_usd": str(reserve),
            "volume_usd": {"h24": str(vol_h24)},
            "transactions": {"h24": {"buys": swaps // 2,
                                     "sells": swaps - swaps // 2}},
        },
        "relationships": {
            "dex": {"data": {"id": dex}},
            "base_token": {"data": {"id": "base"}},
            "quote_token": {"data": {"id": "quote"}},
        },
    }

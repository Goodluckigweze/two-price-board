#!/usr/bin/env python3
"""Two Price Board probe: do real CEX vs Solana DEX price gaps exist right now?

Pulls Solana-ecosystem coins from CoinGecko, fetches per-venue tickers,
compares the credible CEX price against the credible Solana DEX pool price.
Read-only market data. No trading, no wallet.
"""
import json, os, sys, time, urllib.request, statistics

KEY = os.environ["COINGECKO_API_KEY"]
BASE = "https://pro-api.coingecko.com/api/v3"
OUT = os.path.expanduser("~/workspace/longtail/two-price-board/probe_result.json")

CEX = {"binance", "bybit", "okx", "coinbase-exchange", "kraken", "kucoin",
       "gate", "mexc", "bitget", "upbit", "binance-us", "bitmart", "htx",
       "bingx", "bitstamp", "gemini", "crypto-com-exchange", "lbank"}
SOL_DEX = {"raydium", "orca", "meteora", "raydium-clmm", "orca-whirlpool",
           "meteora-dlmm", "pump-fun", "pumpswap", "jupiter"}
STABLES = {"usdt", "usdc", "dai", "usds", "pyusd", "usde", "fdusd", "tusd",
           "usdd", "gusd", "lusd", "susd", "usd1", "bfusd"}


def get(path):
    req = urllib.request.Request(BASE + path, headers={"x-cg-pro-api-key": KEY})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def credible(tickers, venue_ids):
    out = []
    for t in tickers:
        mid = (t.get("market") or {}).get("identifier") or ""
        if mid not in venue_ids:
            continue
        if t.get("is_anomaly") or t.get("is_stale"):
            continue
        last = ((t.get("converted_last") or {}).get("usd")) or 0
        vol = ((t.get("converted_volume") or {}).get("usd")) or 0
        if last > 0 and vol >= 10000:
            out.append((last, vol, mid, t.get("target")))
    return out


def med_price(rows):
    if not rows:
        return None, 0
    prices = [r[0] for r in rows]
    return statistics.median(prices), sum(r[1] for r in rows)


def main():
    mkts = get("/coins/markets?category=solana-ecosystem&vs_currency=usd"
               "&order=volume_desc&per_page=150&page=1")
    coins = [m for m in mkts if (m.get("symbol") or "").lower() not in STABLES]
    print(f"candidate coins from markets: {len(coins)}")
    results, both = [], 0
    checked = 0
    for m in coins[:90]:
        cid = m["id"]
        try:
            data = get(f"/coins/{cid}/tickers?include_exchange_logo=false")
        except Exception as e:
            print(f"  {cid}: ticker fetch failed {e}")
            continue
        checked += 1
        tickers = data.get("tickers") or []
        cex = credible(tickers, CEX)
        dex = credible(tickers, SOL_DEX)
        if not cex or not dex:
            continue
        both += 1
        cp, cv = med_price(cex)
        dp, dv = med_price(dex)
        gap = (cp - dp) / dp * 100.0  # +ve: DEX cheaper than CEX
        results.append({
            "coin": m["name"], "symbol": m["symbol"].upper(), "id": cid,
            "cex_price": cp, "dex_price": dp, "gap_pct": round(gap, 2),
            "net_after_rough_costs_pct": round(abs(gap) - 0.6, 2),
            "direction": "buy DEX sell CEX" if gap > 0 else "buy CEX sell DEX",
            "cex_vol": round(cv), "dex_vol": round(dv),
            "cex_venues": sorted({r[2] for r in cex}),
            "dex_venues": sorted({r[2] for r in dex}),
        })
        time.sleep(0.12)
    results.sort(key=lambda r: -abs(r["gap_pct"]))
    over15 = [r for r in results if abs(r["gap_pct"]) > 1.5]
    over3 = [r for r in results if abs(r["gap_pct"]) > 3.0]
    over5 = [r for r in results if abs(r["gap_pct"]) > 5.0]
    summary = {
        "coins_checked": checked, "coins_with_both_sides": both,
        "gaps_over_1_5pct": len(over15), "gaps_over_3pct": len(over3),
        "gaps_over_5pct": len(over5), "top": results[:15],
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"summary": summary, "all": results}, f, indent=1)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()

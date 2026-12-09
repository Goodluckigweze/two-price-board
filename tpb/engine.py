"""Gap engine: credible prices, the honest cost stack, trap checks, verdicts.

Design rule: every figure the board prints must be traceable to a real
input. Where an input is an assumption it is labelled in the output.
Where a check cannot be supported by the data, it reports UNKNOWN and
says why. It never guesses.
"""
import math
import statistics
from datetime import datetime, timezone

from . import config

# Check statuses
PASS, CAUTION, KILL, UNKNOWN, STALE = "PASS", "CAUTION", "KILL", "UNKNOWN", "STALE"


def _parse_ts(value):
    """ISO timestamp string to epoch seconds, or None."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (ValueError, TypeError):
        return None


def _f(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# --- credible prices ---------------------------------------------------------

def credible_rows(tickers, venues, floor=config.TICKER_VOLUME_FLOOR_USD):
    """Filter a coin's tickers down to the credible set for one side.

    A ticker counts only if its venue is on the side's list, CoinGecko
    does not flag it stale or anomalous, it has a USD price, and its
    converted 24h volume clears the floor.
    """
    rows = []
    for t in tickers or []:
        venue = ((t.get("market") or {}).get("identifier")) or ""
        if venue not in venues:
            continue
        if t.get("is_anomaly") or t.get("is_stale"):
            continue
        price = _f((t.get("converted_last") or {}).get("usd"))
        volume = _f((t.get("converted_volume") or {}).get("usd"))
        if price <= 0 or volume < floor:
            continue
        rows.append({
            "venue": venue,
            "price": price,
            "volume_usd": volume,
            "spread_pct": (None if t.get("bid_ask_spread_percentage") is None
                           else _f(t.get("bid_ask_spread_percentage"))),
            "ts": _parse_ts(t.get("timestamp") or t.get("last_fetch_at")),
            "last_traded": _parse_ts(t.get("last_traded_at")),
        })
    return rows


def side_summary(rows):
    """Median price and friends for one side's credible rows."""
    if not rows:
        return None
    spreads = [r["spread_pct"] for r in rows if r["spread_pct"] is not None]
    stamps = [r["ts"] for r in rows if r["ts"] is not None]
    traded = [r["last_traded"] for r in rows if r["last_traded"] is not None]
    venue_volume = {}
    for r in rows:
        venue_volume[r["venue"]] = venue_volume.get(r["venue"], 0.0) + r["volume_usd"]
    return {
        "price": statistics.median([r["price"] for r in rows]),
        "volume_usd": sum(r["volume_usd"] for r in rows),
        "spread_pct": statistics.median(spreads) if spreads else None,
        "spread_source": "tickers" if spreads else "assumption",
        "ts": statistics.median(stamps) if stamps else None,
        "last_traded": statistics.median(traded) if traded else None,
        "venues": sorted(venue_volume.keys()),
        "venue_volume": venue_volume,
        "ticker_count": len(rows),
    }


def weighted_fee_pct(side, fee_table, default_pct):
    """Volume-weighted venue fee for a side, percent."""
    total = side["volume_usd"]
    if total <= 0:
        return default_pct
    acc = 0.0
    for venue, vol in side["venue_volume"].items():
        acc += fee_table.get(venue, default_pct) * vol
    return acc / total


# --- pools -------------------------------------------------------------------

def pool_summary(pools):
    """Summarise the onchain pools list for a mint.

    The pools endpoint exposes total reserves per pool, volume windows and
    transaction counts, but NOT the base/quote reserve split. Checks that
    need the split therefore report UNKNOWN (see check_one_sided).
    """
    parsed = []
    for p in pools or []:
        attrs = p.get("attributes") or {}
        reserve = _f(attrs.get("reserve_in_usd"))
        tx = (attrs.get("transactions") or {}).get("h24") or {}
        swaps = int(tx.get("buys") or 0) + int(tx.get("sells") or 0)
        vol = (attrs.get("volume_usd") or {})
        dex_id = (((p.get("relationships") or {}).get("dex") or {})
                  .get("data") or {}).get("id") or ""
        parsed.append({
            "address": attrs.get("address"),
            "name": attrs.get("name"),
            "reserve_usd": reserve,
            "swaps_h24": swaps,
            "volume_h24_usd": _f(vol.get("h24")),
            "dex": dex_id.replace("solana_", "").replace("_", "-"),
        })
    if not parsed:
        return {"pools_found": 0, "main": None, "total_reserve_usd": 0.0}
    main = max(parsed, key=lambda x: x["reserve_usd"])
    return {
        "pools_found": len(parsed),
        "main": main,
        "total_reserve_usd": sum(p["reserve_usd"] for p in parsed),
    }


# --- cost stack ----------------------------------------------------------------

def price_impact_pct(size_usd, quote_depth_usd):
    """Constant-product price impact of trading size_usd into a pool whose
    quote-side depth is quote_depth_usd. Impact fraction is
    size / (depth + size): the standard x*y=k result, stated as the method
    wherever the number is shown. It is an approximation for
    concentrated-liquidity pools and is labelled as such."""
    if quote_depth_usd <= 0:
        return float("inf")
    if size_usd <= 0:
        return 0.0
    return size_usd / (quote_depth_usd + size_usd) * 100.0


def net_gap_at_size(raw_gap_pct, pct_costs, flat_usd, depth_usd, size_usd):
    """Net gap at one size: raw minus percentage costs, minus price
    impact at that size, minus flat fees expressed as a percent of size."""
    impact = price_impact_pct(size_usd, depth_usd)
    flat_pct = (flat_usd / size_usd * 100.0) if size_usd > 0 else float("inf")
    total = pct_costs + impact + flat_pct
    return {
        "size_usd": size_usd,
        "impact_pct": impact,
        "flat_fee_pct": flat_pct,
        "total_cost_pct": total,
        "net_gap_pct": raw_gap_pct - total,
    }


def evaluate_sizes(raw_gap_pct, pct_costs, flat_usd, depth_usd,
                   sizes=config.SIZE_LADDER_USD):
    return [net_gap_at_size(raw_gap_pct, pct_costs, flat_usd, depth_usd, s)
            for s in sizes]


def max_viable_size(raw_gap_pct, pct_costs, flat_usd, depth_usd,
                    cap=config.MAX_VIABLE_SEARCH_CAP_USD):
    """Largest size whose net gap stays above zero, on a log grid.

    Net gap is not monotonic in size: flat fees dominate at small sizes
    and price impact dominates at large ones, so the viable region can be
    a band. A grid search states the largest viable size honestly instead
    of assuming a single crossing.
    """
    if depth_usd <= 0:
        return 0.0
    best = 0.0
    steps = 240
    lo, hi = math.log10(10.0), math.log10(cap)
    for i in range(steps + 1):
        size = 10 ** (lo + (hi - lo) * i / steps)
        row = net_gap_at_size(raw_gap_pct, pct_costs, flat_usd, depth_usd, size)
        if row["net_gap_pct"] > 0:
            best = size
    return best


# --- trap checks ---------------------------------------------------------------

def _check(name, status, reason):
    return {"check": name, "status": status, "reason": reason}


def check_museum(dex_side, pools, now_epoch):
    main = pools.get("main")
    swaps = main["swaps_h24"] if main else None
    last_traded = dex_side["last_traded"] if dex_side else None
    if swaps is None and last_traded is None:
        return _check("museum", UNKNOWN, "no trade timing data on the pool side")
    if swaps is not None and swaps == 0:
        return _check("museum", KILL,
                      "main pool recorded zero swaps in the last 24 hours; the price is frozen")
    if last_traded is not None:
        age = now_epoch - last_traded
        if age > config.MUSEUM_MAX_TRADE_AGE_S:
            return _check("museum", KILL,
                          f"pool side last traded {int(age // 3600)}h ago; the price is frozen")
        if age > config.MUSEUM_MAX_TRADE_AGE_S / 2:
            return _check("museum", CAUTION,
                          f"pool side last traded {int(age // 60)}m ago")
    return _check("museum", PASS, "pool side is trading")


def check_painted(pools):
    main = pools.get("main")
    if not main:
        return _check("painted", UNKNOWN, "no pool data to count trades in")
    swaps = main["swaps_h24"]
    if swaps < config.PAINTED_MIN_SWAPS_H24:
        return _check("painted", KILL,
                      f"main pool saw only {swaps} swaps in 24h; the price rests on a handful of trades")
    if swaps < config.PAINTED_CAUTION_SWAPS_H24:
        return _check("painted", CAUTION,
                      f"main pool saw {swaps} swaps in 24h; trade count is thin")
    return _check("painted", PASS, f"main pool saw {swaps} swaps in 24h")


def check_thin_floor(pools, depth_usd):
    main = pools.get("main")
    if not main:
        return _check("thin_floor", UNKNOWN, "no pool data to measure depth in")
    reserve = main["reserve_usd"]
    if reserve < config.THIN_FLOOR_MIN_RESERVE_USD:
        return _check("thin_floor", KILL,
                      f"main pool holds only ${reserve:,.0f} in reserves; the shown sizes cannot trade")
    impact_min = price_impact_pct(config.SIZE_LADDER_USD[0], depth_usd)
    if impact_min > config.THIN_FLOOR_MAX_IMPACT_AT_MIN_SIZE_PCT:
        return _check("thin_floor", KILL,
                      f"even a ${config.SIZE_LADDER_USD[0]:,.0f} trade moves this pool {impact_min:.1f}%")
    if reserve < 5 * config.THIN_FLOOR_MIN_RESERVE_USD:
        return _check("thin_floor", CAUTION,
                      f"main pool reserves are ${reserve:,.0f}; depth is shallow")
    return _check("thin_floor", PASS,
                  f"main pool reserves are ${reserve:,.0f}")


def check_one_sided(pools):
    # The pools endpoint exposes total reserves per pool but not the
    # base/quote split, so balance cannot be measured from this data.
    # Per the product rule this reports UNKNOWN instead of guessing.
    if not pools.get("main"):
        return _check("one_sided", UNKNOWN, "no pool data")
    return _check("one_sided", UNKNOWN,
                  "the pools endpoint reports total reserves only, not the "
                  "base/quote split, so pool balance cannot be verified from this data")


def check_clock(cex_side, dex_side):
    if not cex_side or not dex_side or cex_side["ts"] is None or dex_side["ts"] is None:
        return _check("clock", STALE, "ticker timestamps missing on one side")
    skew = abs(cex_side["ts"] - dex_side["ts"])
    if skew > config.CLOCK_MAX_SKEW_S:
        return _check("clock", STALE,
                      f"the two sides' ticker timestamps are {int(skew)}s apart")
    if skew > config.CLOCK_MAX_SKEW_S / 2:
        return _check("clock", CAUTION, f"ticker timestamps are {int(skew)}s apart")
    return _check("clock", PASS, f"ticker timestamps are {int(skew)}s apart")


def check_fake_twin(mint_verified, pools, dex_side):
    if not mint_verified:
        return _check("fake_twin", KILL,
                      "the Solana mint does not match the coin's official CoinGecko platform address")
    if dex_side and dex_side["volume_usd"] >= config.TICKER_VOLUME_FLOOR_USD \
            and pools.get("pools_found", 0) == 0:
        return _check("fake_twin", KILL,
                      "tickers claim DEX volume but the verified mint has no onchain pools")
    return _check("fake_twin", PASS,
                  "mint matches the coin's official CoinGecko platform address")


def check_tax(mint_info):
    """Returns (check, tax_pct_to_add_to_stack)."""
    if mint_info is None or mint_info.error or mint_info.transfer_fee_bps is None:
        return _check("tax_token", UNKNOWN,
                      "mint data unavailable, so transfer fees cannot be verified"), 0.0
    bps = mint_info.transfer_fee_bps
    notes = []
    status = PASS
    if bps >= config.TAX_KILL_FEE_BPS:
        return _check("tax_token", KILL,
                      f"the token takes a {bps / 100:.2f}% cut of every transfer"), bps / 100.0
    if bps > 0:
        status = CAUTION
        notes.append(f"transfer fee of {bps / 100:.2f}% per transfer, charged on both legs")
    if mint_info.freeze_authority:
        status = CAUTION
        notes.append("a freeze authority is set on this mint; the issuer can freeze wallets")
    if status == PASS:
        return _check("tax_token", PASS, "no transfer fee on the mint"), 0.0
    return _check("tax_token", status, "; ".join(notes)), 2.0 * bps / 100.0


def check_cage(event_cycles_open, raw_gap_pct, dex_side):
    # Proxy check, labelled as such: a wide gap that survives for several
    # cycles while the pool side barely trades suggests cross-venue
    # movement has stopped (the classic cage). It cannot prove a
    # withdrawal pause from market data alone.
    dex_vol = dex_side["volume_usd"] if dex_side else 0.0
    if (event_cycles_open >= config.CAGE_MIN_EVENT_CYCLES
            and abs(raw_gap_pct) >= config.CAGE_MIN_GAP_PCT
            and dex_vol < config.CAGE_MAX_DEX_VOLUME_USD):
        return _check("cage", KILL,
                      "proxy check: the gap has stayed wide for "
                      f"{event_cycles_open} cycles while the pool side traded only "
                      f"${dex_vol:,.0f} in 24h; cross-venue movement looks stopped")
    if event_cycles_open >= config.CAGE_MIN_EVENT_CYCLES \
            and abs(raw_gap_pct) >= config.CAGE_MIN_GAP_PCT:
        return _check("cage", CAUTION,
                      "gap has persisted across cycles; movement not proven stopped (proxy check)")
    return _check("cage", PASS, "no persistence signal yet (proxy check)")


# --- assessment ------------------------------------------------------------------

def assess(coin_id, symbol, name, cex_rows, dex_rows, pools_raw, mint_info,
           mint_verified, event_cycles_open, now_epoch):
    """Full assessment for one token in one cycle. Returns a dict or None
    when either side has no credible price."""
    cex = side_summary(cex_rows)
    dex = side_summary(dex_rows)
    if not cex or not dex:
        return None
    pools = pool_summary(pools_raw)

    cheap_is_dex = dex["price"] <= cex["price"]
    cheap_price = min(cex["price"], dex["price"])
    raw_gap_pct = abs(cex["price"] - dex["price"]) / cheap_price * 100.0
    direction = "buy DEX sell CEX" if cheap_is_dex else "buy CEX sell DEX"

    cex_fee = weighted_fee_pct(cex, config.CEX_TAKER_FEE_PCT,
                               config.CEX_TAKER_FEE_DEFAULT_PCT)
    dex_fee = weighted_fee_pct(dex, config.DEX_POOL_FEE_PCT,
                               config.DEX_POOL_FEE_DEFAULT_PCT)
    cex_spread = cex["spread_pct"] if cex["spread_pct"] is not None \
        else config.DEFAULT_SPREAD_PCT
    dex_spread = dex["spread_pct"] if dex["spread_pct"] is not None \
        else config.DEFAULT_SPREAD_PCT
    half_spreads = cex_spread / 2.0 + dex_spread / 2.0

    tax_check, tax_pct = check_tax(mint_info)

    main = pools.get("main")
    depth_usd = (main["reserve_usd"] / 2.0) if main else 0.0
    flat_usd = config.WITHDRAWAL_FEE_USD["default"] + config.NETWORK_FEE_USD
    pct_costs = cex_fee + dex_fee + half_spreads + tax_pct

    sizes = evaluate_sizes(raw_gap_pct, pct_costs, flat_usd, depth_usd)
    best = max(sizes, key=lambda r: r["net_gap_pct"])
    viable = max_viable_size(raw_gap_pct, pct_costs, flat_usd, depth_usd)

    checks = [
        check_museum(dex, pools, now_epoch),
        check_painted(pools),
        check_thin_floor(pools, depth_usd),
        check_one_sided(pools),
        check_clock(cex, dex),
        check_fake_twin(mint_verified, pools, dex),
        tax_check,
        check_cage(event_cycles_open, raw_gap_pct, dex),
    ]

    kills = [c for c in checks if c["status"] == KILL]
    clock_bad = any(c["status"] == STALE for c in checks)
    tax_unknown = tax_check["status"] == UNKNOWN
    if kills:
        verdict = "KILLED"
        verdict_reason = "; ".join(f"{c['check']}: {c['reason']}" for c in kills)
    elif clock_bad or tax_unknown:
        verdict = "UNVERIFIED"
        reasons = [c["reason"] for c in checks if c["status"] == STALE]
        if tax_unknown:
            reasons.append(tax_check["reason"])
        verdict_reason = "; ".join(reasons)
    elif best["net_gap_pct"] >= config.LIVE_NET_MIN_PCT:
        verdict = "LIVE"
        verdict_reason = (f"net gap {best['net_gap_pct']:.2f}% at "
                          f"${best['size_usd']:,.0f} after the full cost stack")
    else:
        verdict = "WATCH"
        verdict_reason = (f"best net gap {best['net_gap_pct']:.2f}% is under the "
                          f"{config.LIVE_NET_MIN_PCT}% live bar after costs")

    return {
        "coin_id": coin_id, "symbol": symbol, "name": name,
        "cex_price": cex["price"], "dex_price": dex["price"],
        "cex_venues": cex["venues"], "dex_venues": dex["venues"],
        "cex_volume_usd": cex["volume_usd"], "dex_volume_usd": dex["volume_usd"],
        "cex_ts": cex["ts"], "dex_ts": dex["ts"],
        "raw_gap_pct": raw_gap_pct, "direction": direction,
        "cost_stack": {
            "cex_taker_fee_pct": cex_fee, "dex_pool_fee_pct": dex_fee,
            "half_spread_pct": half_spreads,
            "cex_spread_source": cex["spread_source"],
            "dex_spread_source": dex["spread_source"],
            "tax_pct": tax_pct,
            "flat_fees_usd": flat_usd,
            "withdrawal_fee_usd_assumption": config.WITHDRAWAL_FEE_USD["default"],
            "network_fee_usd_allowance": config.NETWORK_FEE_USD,
            "impact_method": "constant-product approximation on the largest pool",
            "quote_depth_usd": depth_usd,
        },
        "sizes": sizes,
        "best_net_gap_pct": best["net_gap_pct"],
        "best_size_usd": best["size_usd"],
        "max_viable_size_usd": viable,
        "main_pool": main,
        "checks": checks,
        "verdict": verdict, "verdict_reason": verdict_reason,
        "mint": mint_info.to_dict() if mint_info else None,
    }


def observation(coin_id, symbol, name, cex_rows, dex_rows):
    """Lightweight per-cycle record for every universe token."""
    cex = side_summary(cex_rows)
    dex = side_summary(dex_rows)
    if not cex or not dex:
        return None
    cheap = min(cex["price"], dex["price"])
    return {
        "coin_id": coin_id, "symbol": symbol, "name": name,
        "cex_price": cex["price"], "dex_price": dex["price"],
        "raw_gap_pct": abs(cex["price"] - dex["price"]) / cheap * 100.0,
        "cex_volume_usd": cex["volume_usd"], "dex_volume_usd": dex["volume_usd"],
        "cex_venues": cex["venues"], "dex_venues": dex["venues"],
    }

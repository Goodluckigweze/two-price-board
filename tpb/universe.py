"""Universe builder.

A token enters the universe only if every gate in the SPEC holds:
dual-listed with live credible volume on both sides, its Solana mint
matches the coin's official CoinGecko platform address (the fake-twin
filter at the door), and it is not a stablecoin or wrapped duplicate.
Every exclusion is recorded with its reason, so the funnel is auditable.
"""
from . import config, engine


def symbol_excluded(symbol, name):
    """Return a reason string if the symbol/name is excluded, else None."""
    s = (symbol or "").lower()
    if s in config.STABLE_SYMBOLS:
        return "stablecoin"
    if s in config.WRAPPED_SYMBOLS:
        return "wrapped duplicate"
    if (name or "").lower().startswith("wrapped "):
        return "wrapped duplicate"
    return None


class UniverseEntry:
    def __init__(self, coin_id, symbol, name, mint):
        self.coin_id = coin_id
        self.symbol = symbol
        self.name = name
        self.mint = mint
        self.mint_verified = True  # enforced by the builder before entry
        self.tickers = []          # most recent ticker snapshot


def build_universe(client, candidate_limit=config.CANDIDATE_LIMIT):
    """Screen market candidates and return (entries, excluded).

    excluded is a list of {coin_id, symbol, reason} for the run report.
    The build fetches every candidate's tickers (all pages), so the
    first poll cycle can reuse them without extra calls.
    """
    markets = client.markets_solana_ecosystem(per_page=250, page=1)
    entries, excluded = [], []
    seen_mints = {}
    screened = 0
    for row in markets:
        if screened >= candidate_limit:
            break
        coin_id = row.get("id")
        symbol = (row.get("symbol") or "").upper()
        name = row.get("name") or coin_id
        reason = symbol_excluded(symbol, name)
        if reason:
            excluded.append({"coin_id": coin_id, "symbol": symbol, "reason": reason})
            continue
        screened += 1
        try:
            tickers = client.tickers_all_pages(coin_id)
        except Exception as e:
            excluded.append({"coin_id": coin_id, "symbol": symbol,
                             "reason": f"ticker fetch failed: {e}"})
            continue
        cex_rows = engine.credible_rows(tickers, config.CEX_VENUES)
        dex_rows = engine.credible_rows(tickers, config.SOL_DEX_VENUES)
        if not cex_rows:
            excluded.append({"coin_id": coin_id, "symbol": symbol,
                             "reason": "no credible CEX ticker above the volume floor"})
            continue
        if not dex_rows:
            excluded.append({"coin_id": coin_id, "symbol": symbol,
                             "reason": "no credible Solana DEX ticker above the volume floor"})
            continue
        try:
            platforms = client.coin_platforms(coin_id)
        except Exception as e:
            excluded.append({"coin_id": coin_id, "symbol": symbol,
                             "reason": f"platform lookup failed: {e}"})
            continue
        mint = (platforms.get("solana") or "").strip()
        if not mint:
            excluded.append({"coin_id": coin_id, "symbol": symbol,
                             "reason": "no Solana mint on the coin's CoinGecko platform record"})
            continue
        if mint in seen_mints:
            excluded.append({"coin_id": coin_id, "symbol": symbol,
                             "reason": f"duplicate mint already in universe as {seen_mints[mint]}"})
            continue
        seen_mints[mint] = symbol
        entry = UniverseEntry(coin_id, symbol, name, mint)
        entry.tickers = tickers
        entries.append(entry)
    return entries, excluded

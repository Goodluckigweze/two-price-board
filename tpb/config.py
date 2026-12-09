"""Two Price Board configuration.

Every number that is an assumption rather than a measurement is labelled
as such, in line with the product rule: the honesty layer is the product.
"""

# --- Data sources -----------------------------------------------------------

CG_BASE = "https://pro-api.coingecko.com/api/v3"
SOLANA_RPC = "https://api.mainnet-beta.solana.com"

# --- Universe ---------------------------------------------------------------

# Major centralised venues. A token must trade on at least one of these.
CEX_VENUES = {
    "binance", "bybit", "okx", "coinbase-exchange", "kraken", "kucoin",
    "gate", "mexc", "bitget", "upbit", "binance-us", "bitmart", "htx",
    "bingx", "bitstamp", "gemini", "crypto-com-exchange", "lbank",
}

# Solana DEX venues as identified in CoinGecko ticker market identifiers.
SOL_DEX_VENUES = {
    "raydium", "raydium-clmm", "orca", "orca-whirlpool", "meteora",
    "meteora-dlmm", "pump-fun", "pumpswap", "jupiter",
}

# Stablecoins never carry a tradeable cross-venue gap for this product.
STABLE_SYMBOLS = {
    "usdt", "usdc", "dai", "usds", "pyusd", "usde", "fdusd", "tusd",
    "usdd", "gusd", "lusd", "susd", "usd1", "bfusd", "eurc", "usdg",
}

# Wrapped duplicates of assets that trade natively elsewhere; the wrapped
# copy would double-count the same underlying market.
WRAPPED_SYMBOLS = {
    "wsol", "weth", "wbtc", "wbt", "wsteth", "steth", "cbeth", "reth",
    "weeth", "ezeth", "rseth", "wbnb",
}

# How many market rows (volume order) to screen when building the universe.
CANDIDATE_LIMIT = 150

# A ticker only counts toward a credible price if its converted 24h volume
# clears this floor. Below it, a price is decoration, not a market.
TICKER_VOLUME_FLOOR_USD = 10_000.0

# Tickers paginate at 100 per page. Cap the walk so one coin cannot eat
# the whole rate budget.
TICKER_MAX_PAGES = 10

# --- Cost stack -------------------------------------------------------------

# CEX taker fee, percent. Config per venue; majors cluster at 0.10.
CEX_TAKER_FEE_PCT = {
    "binance": 0.10, "bybit": 0.10, "okx": 0.10, "coinbase-exchange": 0.40,
    "kraken": 0.26, "kucoin": 0.10, "gate": 0.20, "mexc": 0.20,
    "bitget": 0.10, "upbit": 0.05, "binance-us": 0.10, "bitmart": 0.25,
    "htx": 0.20, "bingx": 0.10, "bitstamp": 0.40, "gemini": 0.40,
    "crypto-com-exchange": 0.10, "lbank": 0.20,
}
CEX_TAKER_FEE_DEFAULT_PCT = 0.10

# DEX pool fee, percent, by venue. Concentrated-liquidity venues charge by
# pool tier, which the ticker feed does not expose per pool, so these are
# labelled mid-tier approximations, not measurements.
DEX_POOL_FEE_PCT = {
    "raydium": 0.25, "raydium-clmm": 0.25, "orca": 0.30,
    "orca-whirlpool": 0.30, "meteora": 0.20, "meteora-dlmm": 0.20,
    "pump-fun": 1.00, "pumpswap": 0.25, "jupiter": 0.20,
}
DEX_POOL_FEE_DEFAULT_PCT = 0.25

# Flat withdrawal fee, USD, charged once per round trip when inventory is
# rebalanced through an exchange. ASSUMPTION: real fees vary by token and
# venue and are not exposed by the API; this table is a stated estimate.
WITHDRAWAL_FEE_USD = {"default": 2.00}

# Solana network fee allowance, USD, for the swap plus transfer legs.
# LABELLED ALLOWANCE: real cost is usually lower in quiet conditions.
NETWORK_FEE_USD = 0.02

# Fallback bid/ask spread, percent, used only when no credible ticker on a
# side carries a spread field. ASSUMPTION, labelled wherever it is used.
DEFAULT_SPREAD_PCT = 0.30

# Size ladder the cost stack is evaluated at, USD.
SIZE_LADDER_USD = (100.0, 500.0, 1000.0, 5000.0)

# Upper bound for the max-viable-size search, USD.
MAX_VIABLE_SEARCH_CAP_USD = 50_000.0

# --- Verdicts and trap thresholds -------------------------------------------

# Raw gaps below this are recorded as observations only, never assessed.
ASSESS_FLOOR_PCT = 0.30

# A gap event opens when the raw gap first reaches this, percent.
EVENT_OPEN_PCT = 1.0

# A gap is LIVE only if its best net gap clears this bar, percent.
LIVE_NET_MIN_PCT = 0.5

# MUSEUM: the pool side has not traded for longer than this, seconds.
MUSEUM_MAX_TRADE_AGE_S = 6 * 3600

# PAINTED: fewer than this many swaps in 24h on the main pool means the
# price rests on a handful of trades.
PAINTED_MIN_SWAPS_H24 = 10
PAINTED_CAUTION_SWAPS_H24 = 30

# THIN FLOOR: main pool reserves under this, USD, cannot carry the ladder.
THIN_FLOOR_MIN_RESERVE_USD = 3_000.0
# Or: price impact at the smallest ladder size above this, percent.
THIN_FLOOR_MAX_IMPACT_AT_MIN_SIZE_PCT = 20.0

# CLOCK LIE: the two sides' ticker timestamps may differ by at most this.
CLOCK_MAX_SKEW_S = 180

# CAGE (proxy): an event open at least this many cycles, raw gap still at
# least CAGE_MIN_GAP_PCT, and DEX-side 24h volume under the cage floor.
CAGE_MIN_EVENT_CYCLES = 3
CAGE_MIN_GAP_PCT = 2.0
CAGE_MAX_DEX_VOLUME_USD = 1_000.0

# TAX TOKEN: a transfer fee at or above this many basis points kills the
# gap outright; below it, twice the fee is added to the cost stack (the
# token is transferred on both legs of the round trip).
TAX_KILL_FEE_BPS = 1000

# --- Polling ----------------------------------------------------------------

# Pause between poll cycles in the runner, seconds.
DEFAULT_CYCLE_SLEEP_S = 120

# Small pause between API calls so a burst never leans on the rate limit.
API_CALL_PAUSE_S = 0.12

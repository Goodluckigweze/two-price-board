# TWO PRICE BOARD: Build Spec
Trading & Financial Markets track, Superteam Earn x CoinGecko Solana Long Tail hackathon.
Written 2026-12-07. Submissions close Dec 15, 2026, 23:59 UTC. Results Dec 22.

## The product in one paragraph
The same token trades on big exchanges and inside Solana pools at the same time,
and the two prices drift apart. Every other board prints the raw gap, which is a
fantasy number: fees, price damage, spreads and transfer costs eat it, and half
the big gaps are traps (dead pools, paused withdrawals, fake twin tokens, stale
clocks). Two Price Board prints only what survives an honest cost stack and a
trap check, states the largest size the gap can take, records every gap it
catches and every gap it kills with the reason, and shows its kills in public.
The honesty layer is the product.

## Users
A trader (or small treasury) who holds balances on an exchange and in a Solana
wallet and can act on a real cross-venue gap in the long tail, where gaps live
for minutes to hours because the size is too small for the big arbitrage bots.

## Hard rules (hackathon)
- CoinGecko API data is the CORE of the product. Both price sides come from it.
- "Data by Coingecko API" attribution on every screen and output.
- API key from env only (COINGECKO_API_KEY, plan pro via the vault wrapper
  run_fantasy_cmd.py). Never committed, never printed. .env.example in repo.
- Meaningful Solana use: the pool side is Solana onchain data (pools, reserves,
  trades), plus read-only Solana RPC checks (mint extensions, pool accounts).
- Read-only product. No wallet connection, no signing, no trading, no custody.
- Project built inside Dec 1-15 window. Public GitHub repo at submission.
- Numbers must be real: every sample, screenshot and demo figure comes from an
  actual recorded run. An empty board is a valid, honest output.

## Universe selection (how tokens are chosen)
A token enters the universe only if ALL hold:
1. It trades on at least one major CEX (Binance, Bybit, OKX, Coinbase, Kraken,
   KuCoin, Gate, MEXC, Bitget, Upbit and peers) with live ticker volume.
2. It has at least one Solana DEX pool (Raydium, Orca, Meteora, PumpSwap)
   with live ticker volume.
3. Its Solana mint address matches the coin's official platform address on
   CoinGecko (fake-twin filter at the door).
4. It is not a stablecoin or a wrapped duplicate of another universe token.
Source: /coins/markets?category=solana-ecosystem (volume order), then
/coins/{id}/tickers (ALL pages) per coin, refreshed on a rotation that keeps
the whole universe under the Analyst budget (500 RPM, key ends Dec 31).
Seed evidence: probe.py / probe_result.json in this folder (2026-12-07:
90 checked, 35 dual-listed, largest true gap 0.38% in a calm market).

## The gap engine
Per token, per poll cycle:
- Credible CEX price: median of tickers that are not stale, not anomaly-flagged,
  with converted volume above a floor. Same for the credible Solana DEX price.
- Raw gap = difference between the two credible prices, both directions.
- Cost stack (every line shown, nothing hidden):
  * CEX taker fee (default 0.10%, config per venue)
  * DEX pool fee (per venue default: Raydium 0.25%, Orca/Meteora per pool tier)
  * Half the bid/ask spread on each side (from ticker spread fields)
  * Price impact at size, computed from real pool reserves (constant-product
    or CLMM approximation, method stated on screen) for a size ladder:
    $100 / $500 / $1,000 / $5,000
  * Flat withdrawal fee per venue (config table, labelled an assumption)
  * Solana network fee allowance (small fixed line, labelled)
- Net gap per size = raw gap minus the full stack at that size.
- Max viable size = largest ladder size whose net gap stays above zero
  (finer interpolation allowed if reserves support it).

## Trap checks (each gap gets a verdict)
1. MUSEUM: pool's last trade too old or trade count too low. Price is frozen.
2. CAGE: gap persists while cross-venue movement looks stopped (one side's
   volume dead while price gap stays wide). Label as a proxy check, honestly.
3. FAKE TWIN: mint mismatch (also enforced at universe entry; re-checked).
4. ONE-SIDED: pool reserves badly unbalanced; exit side nearly empty.
5. THIN FLOOR: pool depth so small the shown size cannot actually trade.
   (Liquidity-concentration / removable-LP detail only where data supports
   it; otherwise mark UNKNOWN, never guess.)
6. PAINTED: price rests on a handful of tiny trades.
7. TAX TOKEN: Solana mint carries a Token-2022 transfer fee or freeze
   authority (read-only RPC mint read); cost added or gap killed.
8. CLOCK LIE: the two sides' ticker timestamps differ beyond a threshold
   during movement; gap marked UNVERIFIED, never LIVE.
Verdicts: LIVE (net gap above threshold at some size, all checks pass),
WATCH (real but under the cost bar), KILLED (trap, reason named),
UNVERIFIED (data too old or clocks apart).

## Recorder (the memory of the board)
- Every cycle appends observations to a local store (SQLite or JSONL).
- Gap events: opened when a token first shows a raw gap above 1%, tracked
  until it closes; peak raw and net gap, lifetime, verdict history.
- Kills log: every KILLED verdict with token, apparent gap, and reason.
- Daily summary: gaps seen, gaps that were real, best real gap and its life.
This record is the demo fuel and the honest answer to "how often does
anything show up".

## The board (UI)
One page, three sections:
1. LIVE GAPS: token, both prices with venue names and their timestamps,
   raw gap, cost stack total, net gap, max viable size, gap age, checks.
2. NEAR MISSES (WATCH): real gaps the costs ate, shown smaller.
3. THE GRAVEYARD: today's kills, each with its reason in plain words.
Design rules (standing user rules from Fantasy Bags): deliberate professional
font (self-hosted Inter + Space Grotesk or equivalent), SVG icons only, no
emoji in UI, no decorative dashes, no AI-template look. Attribution visible.

## Repo and submission deliverables
- Public repo: engine, UI, tests, README a judge can run end to end,
  .env.example, "How CoinGecko API is used" and "How Solana is used"
  sections, screenshots from a real run, sample board snapshot (real data).
- Demo video up to 3 minutes, produced by Bob (live board, one live gap
  walk-through if one exists, one graveyard kill, the cost stack on screen).
- Submission through the user's Superteam Earn account (his click, as before).

## Schedule (internal)
- Dec 8-9: engine + recorder + tests; first long recorded run.
- Dec 10-11: board UI; graveyard view.
- Dec 12: repo public, README complete.
- Dec 13: demo video.
- Dec 14: submission pack ready for the user's click.
- Dec 15: buffer. Deadline 23:59 UTC.

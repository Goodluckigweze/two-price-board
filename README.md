# Two Price Board

Trading and Financial Markets track, Superteam Earn x CoinGecko Solana Long Tail hackathon.

The same token trades on big exchanges and inside Solana pools at the same
time, and the two prices drift apart. Every other board prints the raw gap.
That number is a fantasy: fees, price damage, spreads and transfer costs eat
it, and half the big gaps are traps. Dead pools, stopped movement between
venues, fake twin tokens and stale clocks all produce gaps that cannot be
traded. Two Price Board prints only what survives an honest cost stack and a
trap check, states the largest size the gap can take, and records every gap
it catches and every gap it kills, with the reason. The honesty layer is the
product.

Data by Coingecko API.

![The board on desktop, rendered from a real recorded run](board_desktop.png)

![The board on mobile](board_mobile.png)

## How it works

1. **Build the universe.** A token gets in only if it trades with real volume
   on at least one major exchange and in at least one Solana pool, and only
   if its Solana mint matches the official platform address CoinGecko lists
   for the coin. Stablecoins and wrapped duplicates stay out.
2. **Take credible prices.** Each side gets one credible price: the median of
   the tickers that are not stale, not flagged as anomalies, and above a
   volume floor. One bad ticker cannot move the price.
3. **Charge the full cost stack.** The raw gap is charged, line by line, with
   the exchange taker fee, the pool fee, half the bid and ask spread on each
   side, the price impact at the trade size worked out from real pool
   reserves, a flat withdrawal fee labelled on screen as an assumption, a
   small network fee allowance, and any transfer tax the mint carries. The
   stack is computed at four sizes: $100, $500, $1,000 and $5,000.
4. **Run eight trap checks.** Museum (the pool has stopped trading, so its
   price is frozen), Cage (the gap stays wide while movement between venues
   looks stopped), Fake Twin (the mint does not match the real coin),
   One Sided (the pool reserves are badly unbalanced), Thin Floor (the pool
   is too shallow for the size shown), Painted (the price rests on a handful
   of tiny trades), Tax Token (the mint carries a Token 2022 transfer fee or
   a freeze authority), and Clock Lie (the two price stamps are too far
   apart in time to trust the gap).
5. **Give a verdict.** LIVE means the net gap is still positive after every
   cost and every check passed. WATCH means the gap is real but the costs
   ate it. KILLED means a trap check caught it, and the reason is printed.
   UNVERIFIED means the data was too old or the clocks were too far apart to
   stand behind the number. The board also states the largest size each live
   gap can take before its own price impact kills it.

## What the board shows

- A summary strip: cycles run today, gaps assessed today, live gaps right
  now, gaps killed today, and the best raw and best net gap of the day.
- **Live gaps.** One card per surviving gap: both credible prices with their
  venues and price stamps, the raw gap, the cost stack itemised line by
  line, the net gap, the largest size the gap can take, the gap age, and
  every trap check with its status and reason.
- **Near misses.** Real gaps the costs ate, shown smaller, with the best net
  figure after costs, so the size of the cost stack is never a secret. Gaps
  the board could not stand behind appear here too, labelled Unverified.
- **The graveyard.** Every gap killed today, with the apparent gap and the
  kill reason in plain words.
- When there are no live gaps, the page says so plainly at the top of the
  live section. An empty board is the product working, not a failure.

## Recorded results

The recorder ran from Dec 7 to Dec 9, 2026, over a universe of about 54 dual
listed, mint verified tokens. The full store ships in this repo under
`data/`, and every number below is taken from it.

- 6,394 observations recorded and 863 gaps assessed.
- 7 gaps earned a LIVE verdict. 75 gaps were killed, most of them frozen
  pool mirages.
- The survivors included:
  - Claudia (CLAUDIA), Dec 7: buy on LBank at $0.01276, sell in the Solana
    pools at $0.01331. Raw gap 4.32%, net 2.85% at $1,000 after every cost,
    largest viable size about $9,100.
  - Starknet (STRK), Dec 7: raw gap 3.19%, net 1.61% at $500, buying in the
    pools and selling on the exchanges. Largest viable size about $2,540.
  - peaq (PEAQ), Dec 8: raw gap 3.34%, net 1.63% at $500. Largest viable
    size about $2,200.
  - Bubblemaps (BMT), Dec 9: raw gap 3.02%, net 1.03% at $500. Largest
    viable size about $1,340.
- The graveyard's most regular guest was io.net (IO), killed again and
  again on all three days: its main pool recorded zero swaps in 24 hours,
  so the pool price was frozen and the apparent gap could never be traded.
  Magic Eden (ME) showed an apparent 1.55% gap on Dec 9 and was killed for
  the same reason.
- Most cycles end with an empty live section. One full recorded run on
  Dec 9 assessed 8 gaps, killed 1, and found nothing live. The board said
  so. See `data/run_report.md`.

## How CoinGecko API is used

- `/coins/markets?category=solana-ecosystem` screens the candidate universe.
- `/coins/{id}/tickers` (all pages) provides per venue prices on both sides:
  major centralised exchanges and Solana DEXes. Credible prices are medians
  of non stale, non anomaly tickers above a volume floor.
- `/coins/{id}` provides the official platform addresses. The Solana mint
  must match before a token enters the universe (the fake twin filter).
- `/onchain/networks/solana/tokens/{mint}/pools` provides pool reserves
  (for price impact and depth checks) and transaction counts (for the
  museum and painted price checks).

## How Solana is used

The pool side of every comparison is Solana onchain data: Raydium, Orca,
Meteora and PumpSwap pools, their reserves and their trades. Mint accounts
are read directly over read only Solana RPC to detect Token 2022 transfer
fees and freeze authorities (the tax token check). The product is read
only: no wallet, no signing, no trading.

## Run it

You need Python 3 and a CoinGecko Pro API key. There are no third party
packages to install. The key is read from the environment only; copy
`.env.example` to `.env` or export it directly:

```
export COINGECKO_API_KEY=your_key_here
python3 -m tpb.runner --cycles 3 --sleep 120
```

Outputs land in `data/`: `observations.jsonl`, `assessments.jsonl`,
`events.jsonl`, `kills.jsonl`, a per run `run_report.md` and a daily
`summary-YYYY-MM-DD.md`. The store already in `data/` is the recorded
evidence from Dec 7 to Dec 9, 2026, so the board below renders real
history even before you run a single new cycle.

A quick one shot probe of whether any gaps exist right now:

```
python3 probe.py    # writes probe_result.json
```

## The board

The renderer reads the recorder store and writes one self contained page.
It needs no API key and never writes to the store.

Render a static page:

```
python3 -m tpb.board            # writes board.html
```

Serve it live, re-rendered from the store on every request so it is
always as current as the latest recorder cycle:

```
python3 board_server.py         # http://127.0.0.1:8765/
```

Fonts (Inter and Space Grotesk) are vendored under `assets/fonts/` and
loaded with `@font-face`; the page works fully offline once rendered.

## Tests

```
python3 -m unittest discover -s tests -t .
```

54 tests cover the cost stack maths, every trap check, the mint parser,
the universe rules and the recorder, all with fixtures. All passing.

## Repository layout

- `tpb/`: the engine (`engine.py`), universe builder (`universe.py`),
  CoinGecko client (`cgclient.py`), Solana mint reader (`solana.py`),
  recorder (`recorder.py`), poll cycle runner (`runner.py`) and the board
  renderer (`board.py`).
- `board_server.py`: the small live server for the board.
- `board.html`: a rendered snapshot of the board from a real recorded run.
- `probe.py` and `probe_result.json`: the seed probe from Dec 7, 2026
  (90 coins checked, 35 dual listed), kept as evidence of how the project
  started.
- `data/`: the recorder store and daily summaries from the Dec 7 to Dec 9
  runs. This is the evidence behind the recorded results above.
- `SPEC.md`: the build spec the project was built against.
- `tests/`: the test suite.

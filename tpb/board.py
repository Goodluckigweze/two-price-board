"""Board renderer: turns the recorder store into one HTML page.

Read-only by design. This module never writes to the data directory and
never touches the network or an API key. It reads observations,
assessments, events and kills from the JSONL store and renders the
latest cycle as a single self-contained page (fonts are vendored files
under assets/fonts/, referenced by relative path).

The board has three sections, per the SPEC:
1. LIVE GAPS   - gaps that survived the full cost stack and trap checks
2. NEAR MISSES - real gaps the costs ate (WATCH), plus UNVERIFIED gaps
3. THE GRAVEYARD - today's kills, each with its reason in plain words

An empty live section is a valid, honest output and the page says so.
"""
import argparse
import html
import json
import os
from datetime import datetime, timezone

from . import config

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATA_DIR = os.path.join(PROJECT_ROOT, "data")
DEFAULT_OUT = os.path.join(PROJECT_ROOT, "board.html")

CHECK_LABELS = {
    "museum": "Dead pool check",
    "painted": "Painted price check",
    "thin_floor": "Pool depth check",
    "one_sided": "One sided pool check",
    "clock": "Clock check",
    "fake_twin": "Fake twin check",
    "tax_token": "Transfer tax check",
    "cage": "Cage check",
}

DIRECTION_PLAIN = {
    "buy DEX sell CEX": "Cheaper in the Solana pool",
    "buy CEX sell DEX": "Cheaper on the exchanges",
}


# -- store loading (read-only) --------------------------------------------

def _read_all(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def load_store(data_dir):
    return {
        "observations": _read_all(os.path.join(data_dir, "observations.jsonl")),
        "assessments": _read_all(os.path.join(data_dir, "assessments.jsonl")),
        "events": _read_all(os.path.join(data_dir, "events.jsonl")),
        "kills": _read_all(os.path.join(data_dir, "kills.jsonl")),
    }


# -- formatting ------------------------------------------------------------

def esc(value):
    return html.escape(str(value), quote=True)


def fmt_price(p):
    if p is None:
        return "n/a"
    if p >= 1000:
        return f"{p:,.2f}"
    if p >= 100:
        return f"{p:.2f}"
    if p >= 1:
        raw = f"{p:.4f}"
    elif p >= 0.01:
        raw = f"{p:.5f}"
    else:
        raw = f"{p:.8f}"
    if "." in raw:
        raw = raw.rstrip("0")
        if raw.endswith("."):
            raw += "00"
        elif len(raw.split(".")[1]) == 1:
            raw += "0"
    return raw


def fmt_pct(v, signed=False):
    if v is None:
        return "n/a"
    return f"{v:+.2f}%" if signed else f"{v:.2f}%"


def fmt_usd(v):
    if v is None:
        return "n/a"
    if abs(v) >= 100:
        return f"${v:,.0f}"
    return f"${v:,.2f}"


def fmt_clock(epoch):
    if not epoch:
        return "n/a"
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%H:%M:%S UTC")


def fmt_day_time(epoch):
    if not epoch:
        return "n/a"
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%H:%M UTC")


def fmt_duration(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "under a minute"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    hours, rem = divmod(minutes, 60)
    if rem:
        return f"{hours} h {rem:02d} min"
    return f"{hours} h"


def venue_label(identifier):
    return str(identifier).replace("-", " ").replace("_", " ").title()


def venue_list(identifiers, limit=4):
    labels = [venue_label(v) for v in identifiers or []]
    if len(labels) > limit:
        return ", ".join(labels[:limit]) + f" and {len(labels) - limit} more"
    return ", ".join(labels)


# -- view model ------------------------------------------------------------

def _open_events(events):
    open_map = {}
    for rec in events:
        if rec.get("kind") == "opened":
            open_map[rec["coin_id"]] = rec["ts"]
        elif rec.get("kind") == "closed":
            open_map.pop(rec["coin_id"], None)
    return open_map


def gap_age_seconds(coin_id, observations, open_events):
    """How long the current gap has been open, from the event log when
    available, else from the trailing streak of observations at or above
    the event threshold. Returns None when neither source knows."""
    if coin_id in open_events:
        latest = max((o["ts"] for o in observations if o["coin_id"] == coin_id),
                     default=None)
        if latest is not None:
            return latest - open_events[coin_id]
    streak_start = None
    last_ts = None
    in_streak = False
    for obs in sorted((o for o in observations if o["coin_id"] == coin_id),
                      key=lambda o: o["ts"]):
        last_ts = obs["ts"]
        if abs(obs.get("raw_gap_pct") or 0) >= config.EVENT_OPEN_PCT:
            if not in_streak:
                streak_start = obs["ts"]
                in_streak = True
        else:
            in_streak = False
            streak_start = None
    if in_streak and streak_start is not None and last_ts is not None:
        return last_ts - streak_start
    return None


def build_view(store):
    observations = store["observations"]
    assessments = store["assessments"]
    kills = store["kills"]
    open_events = _open_events(store["events"])

    if not observations and not assessments:
        return {"empty": True}

    all_ts = [r["ts"] for r in observations + assessments if r.get("ts")]
    latest_ts = max(all_ts) if all_ts else 0
    day_start = datetime.fromtimestamp(latest_ts, timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0).timestamp()

    latest_cycle = max((r["cycle"] for r in observations + assessments
                        if r.get("cycle") is not None), default=None)
    cycle_obs = [o for o in observations if o.get("cycle") == latest_cycle]
    cycle_asm = [a for a in assessments if a.get("cycle") == latest_cycle]
    last_cycle_time = max((o["ts"] for o in cycle_obs), default=latest_ts)
    universe_size = len({o["coin_id"] for o in cycle_obs})

    def by_verdict(verdict):
        rows = [a for a in cycle_asm if a.get("verdict") == verdict]
        return sorted(rows, key=lambda a: abs(a.get("raw_gap_pct") or 0),
                      reverse=True)

    live = by_verdict("LIVE")
    for a in live:
        a["_gap_age_s"] = gap_age_seconds(a["coin_id"], observations,
                                          open_events)
    watch = by_verdict("WATCH")
    unverified = by_verdict("UNVERIFIED")

    today_obs = [o for o in observations if o["ts"] >= day_start]
    today_asm = [a for a in assessments if a["ts"] >= day_start]
    today_kills = sorted((k for k in kills if k["ts"] >= day_start),
                         key=lambda k: k["ts"], reverse=True)
    best_raw = max((abs(o.get("raw_gap_pct") or 0) for o in today_obs),
                   default=None)
    best_net = max((a.get("best_net_gap_pct") for a in today_asm
                    if a.get("best_net_gap_pct") is not None), default=None)

    return {
        "empty": False,
        "latest_cycle": latest_cycle,
        "last_cycle_time": last_cycle_time,
        "universe_size": universe_size,
        "live": live,
        "watch": watch,
        "unverified": unverified,
        "kills_today": today_kills,
        "stats": {
            "cycles_today": len({o["cycle"] for o in today_obs}),
            "gaps_assessed_today": len(today_asm),
            "live_now": len(live),
            "killed_today": len(today_kills),
            "best_raw_today": best_raw,
            "best_net_today": best_net,
        },
    }


# -- HTML pieces -----------------------------------------------------------

CSS = """
@font-face {
  font-family: "Inter";
  src: url("assets/fonts/inter-latin-400-normal.woff2") format("woff2");
  font-weight: 400; font-style: normal; font-display: swap;
}
@font-face {
  font-family: "Inter";
  src: url("assets/fonts/inter-latin-500-normal.woff2") format("woff2");
  font-weight: 500; font-style: normal; font-display: swap;
}
@font-face {
  font-family: "Inter";
  src: url("assets/fonts/inter-latin-600-normal.woff2") format("woff2");
  font-weight: 600; font-style: normal; font-display: swap;
}
@font-face {
  font-family: "Space Grotesk";
  src: url("assets/fonts/space-grotesk-latin-500-normal.woff2") format("woff2");
  font-weight: 500; font-style: normal; font-display: swap;
}
@font-face {
  font-family: "Space Grotesk";
  src: url("assets/fonts/space-grotesk-latin-700-normal.woff2") format("woff2");
  font-weight: 700; font-style: normal; font-display: swap;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: #f6f6f3; color: #1d1f23;
  font-family: "Inter", -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  font-size: 16px; line-height: 1.55;
}
.wrap { max-width: 1060px; margin: 0 auto; padding: 40px 24px 64px; }
h1, h2, h3 {
  font-family: "Space Grotesk", "Inter", -apple-system, sans-serif;
  color: #14161a; margin: 0;
}
h1 { font-size: 40px; font-weight: 700; letter-spacing: 0.01em; }
h2 { font-size: 24px; font-weight: 700; margin-bottom: 6px; }
h3 { font-size: 19px; font-weight: 600; }
.site-head { border-bottom: 2px solid #14161a; padding-bottom: 24px; }
.tagline { font-size: 18px; color: #3c4046; max-width: 46em; margin: 12px 0 0; }
.meta { margin-top: 16px; color: #5b5f66; font-size: 14px; }
.meta strong { color: #1d1f23; font-weight: 600; }
.attribution { font-weight: 600; color: #1d1f23; }
.stats {
  display: grid; grid-template-columns: repeat(6, 1fr); gap: 12px;
  margin: 28px 0 8px;
}
.stat {
  background: #ffffff; border: 1px solid #e2e2da; border-radius: 10px;
  padding: 14px 16px;
}
.stat .num { font-family: "Space Grotesk", sans-serif; font-size: 26px; font-weight: 700; }
.stat .lbl { font-size: 13px; color: #5b5f66; margin-top: 2px; }
section { margin-top: 44px; }
.section-note { color: #5b5f66; margin: 0 0 18px; max-width: 48em; }
.card {
  background: #ffffff; border: 1px solid #e2e2da; border-radius: 12px;
  padding: 22px 24px; margin-bottom: 16px;
}
.card.live { border-left: 6px solid #177245; }
.card.watch { border-left: 6px solid #c9c9c0; padding: 16px 20px; }
.card.kill { border-left: 6px solid #b3382e; }
.card-top { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px 14px; }
.symbol { color: #5b5f66; font-weight: 600; }
.direction { color: #3c4046; font-size: 14px; }
.verdict-chip {
  margin-left: auto; font-size: 13px; font-weight: 600; padding: 3px 10px;
  border-radius: 999px; background: #e8f3ec; color: #177245;
  border: 1px solid #bcd8c6;
}
.verdict-chip.watch { background: #f2f2ec; color: #5b5f66; border-color: #dcdcd2; }
.verdict-chip.kill { background: #f9ecea; color: #b3382e; border-color: #ecc7c2; }
.verdict-chip.unverified { background: #fdf6e0; color: #8a6400; border-color: #eadfae; }
.prices {
  display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 16px 0;
}
.price-box { background: #f6f6f3; border: 1px solid #e8e8e0; border-radius: 8px; padding: 12px 14px; }
.price-box .side { font-size: 13px; font-weight: 600; color: #5b5f66; text-transform: uppercase; letter-spacing: 0.05em; }
.price-box .price { font-family: "Space Grotesk", sans-serif; font-size: 24px; font-weight: 700; margin: 2px 0; }
.price-box .venues { font-size: 13px; color: #5b5f66; }
table.stack { width: 100%; border-collapse: collapse; margin: 8px 0 4px; }
table.stack td { padding: 6px 0; border-bottom: 1px solid #eeeedf; vertical-align: top; }
table.stack td.val { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; padding-left: 16px; }
table.stack tr.total td { font-weight: 600; border-bottom: 2px solid #14161a; }
table.stack tr.net td { font-weight: 700; font-size: 18px; border-bottom: none; }
.positive { color: #177245; }
.negative { color: #b3382e; }
.method-note { font-size: 13px; color: #5b5f66; margin: 4px 0 0; }
.checks { margin: 14px 0 0; padding: 0; list-style: none; }
.checks li { padding: 5px 0; border-bottom: 1px solid #f0f0e8; font-size: 14px; }
.checks li:last-child { border-bottom: none; }
.check-status { font-weight: 600; }
.check-status.pass { color: #177245; }
.check-status.caution { color: #8a6400; }
.check-status.kill { color: #b3382e; }
.check-status.unknown { color: #5b5f66; }
.check-reason { color: #3c4046; }
.gap-facts { display: flex; flex-wrap: wrap; gap: 6px 28px; margin-top: 14px; font-size: 15px; }
.gap-facts .fact b { font-weight: 600; }
.empty-state {
  background: #ffffff; border: 1px solid #e2e2da; border-left: 6px solid #177245;
  border-radius: 12px; padding: 24px;
}
.empty-state p { margin: 0 0 10px; max-width: 46em; }
.empty-state p:last-child { margin-bottom: 0; }
.watch-line { display: flex; flex-wrap: wrap; gap: 4px 22px; margin-top: 8px; font-size: 15px; }
.watch-reason { color: #5b5f66; font-size: 14px; margin-top: 6px; }
.kill-reasons { margin: 8px 0 0; padding-left: 20px; color: #3c4046; }
.kill-reasons li { margin: 2px 0; }
footer {
  margin-top: 56px; border-top: 1px solid #dcdcd2; padding-top: 18px;
  color: #5b5f66; font-size: 14px;
}
@media (max-width: 860px) {
  .stats { grid-template-columns: repeat(3, 1fr); }
  .prices { grid-template-columns: 1fr; }
  h1 { font-size: 32px; }
}
@media (max-width: 520px) {
  .stats { grid-template-columns: repeat(2, 1fr); }
  .wrap { padding: 28px 16px 48px; }
}
"""


def _check_status_class(status):
    return {"PASS": "pass", "CAUTION": "caution", "KILL": "kill"}.get(
        status, "unknown")


def _size_entry(assessment):
    sizes = assessment.get("sizes") or []
    for entry in sizes:
        if entry.get("size_usd") == assessment.get("best_size_usd"):
            return entry
    if sizes:
        return max(sizes, key=lambda s: s.get("net_gap_pct") or 0)
    return None


def render_live_card(a):
    stack = a.get("cost_stack") or {}
    size = _size_entry(a)
    size_usd = size["size_usd"] if size else a.get("best_size_usd")
    rows = []
    rows.append(("Exchange taker fee", fmt_pct(stack.get("cex_taker_fee_pct"))))
    rows.append(("Solana pool fee", fmt_pct(stack.get("dex_pool_fee_pct"))))
    rows.append(("Half the bid ask spread, both sides",
                 fmt_pct(stack.get("half_spread_pct"))))
    if size is not None:
        rows.append((f"Price impact at {fmt_usd(size_usd)}",
                     fmt_pct(size.get("impact_pct"))))
    withdrawal = stack.get("withdrawal_fee_usd_assumption")
    network = stack.get("network_fee_usd_allowance")
    if size_usd:
        if withdrawal is not None:
            rows.append(("Withdrawal fee, flat, an assumption",
                         f"{fmt_usd(withdrawal)} "
                         f"({fmt_pct(withdrawal / size_usd * 100)} at this size)"))
        if network is not None:
            rows.append(("Solana network fee allowance",
                         f"{fmt_usd(network)} "
                         f"({fmt_pct(network / size_usd * 100)} at this size)"))
    if stack.get("tax_pct"):
        rows.append(("Transfer tax charged by the token",
                     fmt_pct(stack.get("tax_pct"))))
    if size is not None:
        rows.append(("Total cost", fmt_pct(size.get("total_cost_pct"))))
    stack_rows = "".join(
        f"<tr><td>{esc(label)}</td><td class='val'>{esc(value)}</td></tr>"
        for label, value in rows)
    net_row = ""
    if size is not None:
        net = size.get("net_gap_pct")
        cls = "positive" if (net or 0) > 0 else "negative"
        net_row = (f"<tr class='net'><td>Net gap at {esc(fmt_usd(size_usd))}</td>"
                   f"<td class='val {cls}'>{esc(fmt_pct(net, signed=True))}</td></tr>")
    method = stack.get("impact_method")
    method_note = (f"<p class='method-note'>Price impact method: {esc(method)}. "
                   f"Pool depth behind the quote: "
                   f"{esc(fmt_usd(stack.get('quote_depth_usd')))}.</p>"
                   if method else "")
    checks = "".join(
        f"<li><span class='check-status {_check_status_class(c.get('status'))}'>"
        f"{esc(c.get('status'))}</span> "
        f"<b>{esc(CHECK_LABELS.get(c.get('check'), c.get('check')))}</b>: "
        f"<span class='check-reason'>{esc(c.get('reason'))}</span></li>"
        for c in a.get("checks") or [])
    age = a.get("_gap_age_s")
    age_text = fmt_duration(age) if age is not None else "first seen this cycle"
    return f"""
<article class="card live">
  <div class="card-top">
    <h3>{esc(a.get('name'))}</h3>
    <span class="symbol">{esc(a.get('symbol'))}</span>
    <span class="direction">{esc(DIRECTION_PLAIN.get(a.get('direction'), a.get('direction')))}</span>
    <span class="verdict-chip">Live gap</span>
  </div>
  <div class="prices">
    <div class="price-box">
      <div class="side">Exchanges</div>
      <div class="price">${esc(fmt_price(a.get('cex_price')))}</div>
      <div class="venues">{esc(venue_list(a.get('cex_venues')))}<br>
      Price stamp {esc(fmt_clock(a.get('cex_ts')))}</div>
    </div>
    <div class="price-box">
      <div class="side">Solana pools</div>
      <div class="price">${esc(fmt_price(a.get('dex_price')))}</div>
      <div class="venues">{esc(venue_list(a.get('dex_venues')))}<br>
      Price stamp {esc(fmt_clock(a.get('dex_ts')))}</div>
    </div>
  </div>
  <table class="stack">
    <tr><td>Raw gap between the two prices</td>
        <td class="val">{esc(fmt_pct(a.get('raw_gap_pct'), signed=True))}</td></tr>
    {stack_rows}
    {net_row}
  </table>
  {method_note}
  <div class="gap-facts">
    <span class="fact">Largest size the gap can take: <b>{esc(fmt_usd(a.get('max_viable_size_usd')))}</b></span>
    <span class="fact">Gap age: <b>{esc(age_text)}</b></span>
  </div>
  <ul class="checks">{checks}</ul>
</article>"""


def render_watch_card(a, chip_label, chip_class):
    net = a.get("best_net_gap_pct")
    net_cls = "positive" if (net or 0) > 0 else "negative"
    return f"""
<article class="card watch">
  <div class="card-top">
    <h3>{esc(a.get('name'))}</h3>
    <span class="symbol">{esc(a.get('symbol'))}</span>
    <span class="direction">{esc(DIRECTION_PLAIN.get(a.get('direction'), a.get('direction')))}</span>
    <span class="verdict-chip {chip_class}">{esc(chip_label)}</span>
  </div>
  <div class="watch-line">
    <span>Exchanges <b>${esc(fmt_price(a.get('cex_price')))}</b></span>
    <span>Solana pools <b>${esc(fmt_price(a.get('dex_price')))}</b></span>
    <span>Raw gap <b>{esc(fmt_pct(a.get('raw_gap_pct'), signed=True))}</b></span>
    <span>Best net after costs <b class="{net_cls}">{esc(fmt_pct(net, signed=True))}</b>
      at {esc(fmt_usd(a.get('best_size_usd')))}</span>
  </div>
  <p class="watch-reason">{esc(a.get('verdict_reason'))}</p>
</article>"""


def render_kill_card(k):
    reasons = "".join(f"<li>{esc(r)}</li>" for r in k.get("reasons") or [])
    return f"""
<article class="card kill">
  <div class="card-top">
    <h3>{esc(k.get('name'))}</h3>
    <span class="symbol">{esc(k.get('symbol'))}</span>
    <span class="direction">{esc(DIRECTION_PLAIN.get(k.get('direction'), k.get('direction')))}</span>
    <span class="verdict-chip kill">Killed {esc(fmt_day_time(k.get('ts')))}</span>
  </div>
  <div class="watch-line">
    <span>Apparent gap <b>{esc(fmt_pct(k.get('apparent_raw_gap_pct'), signed=True))}</b></span>
  </div>
  <ul class="kill-reasons">{reasons}</ul>
</article>"""


def render_html(view):
    if view.get("empty"):
        body_sections = """
<section>
  <div class="empty-state">
    <h2>No data recorded yet</h2>
    <p>The recorder has not written any cycles yet. Run the engine first,
    then render this page again.</p>
  </div>
</section>"""
        header_meta = "No cycles recorded yet."
        stats_html = ""
    else:
        stats = view["stats"]
        stat_blocks = [
            (str(stats["cycles_today"]), "Cycles run today"),
            (str(stats["gaps_assessed_today"]), "Gaps assessed today"),
            (str(stats["live_now"]), "Live gaps right now"),
            (str(stats["killed_today"]), "Gaps killed today"),
            (fmt_pct(stats["best_raw_today"], signed=True)
             if stats["best_raw_today"] is not None else "n/a",
             "Best raw gap today"),
            (fmt_pct(stats["best_net_today"], signed=True)
             if stats["best_net_today"] is not None else "n/a",
             "Best net gap today"),
        ]
        stats_html = "<div class='stats'>" + "".join(
            f"<div class='stat'><div class='num'>{esc(num)}</div>"
            f"<div class='lbl'>{esc(lbl)}</div></div>"
            for num, lbl in stat_blocks) + "</div>"
        header_meta = (
            f"Latest cycle <strong>{esc(view['latest_cycle'])}</strong> at "
            f"<strong>{esc(fmt_clock(view['last_cycle_time']))}</strong>. "
            f"<strong>{esc(view['universe_size'])}</strong> tokens watched. "
            f"<span class='attribution'>Data by Coingecko API</span>")

        if view["live"]:
            live_html = "".join(render_live_card(a) for a in view["live"])
        else:
            live_html = """
<div class="empty-state">
  <h3>No live gaps right now, and that is the honest answer</h3>
  <p>Every gap the board saw in the latest cycle was either eaten by real
  trading costs or killed as a trap. A gap only earns a place in this
  section when money could actually survive the trip between the two
  prices, at a stated size, with every cost on the table.</p>
  <p>Most boards would fill this space with fantasy numbers. This one
  would rather show you an empty section and the evidence below.</p>
</div>"""

        watch_html = "".join(
            render_watch_card(a, "Near miss", "watch") for a in view["watch"])
        if view["unverified"]:
            watch_html += ("<h3 style='margin: 22px 0 10px;'>Unverified this "
                           "cycle</h3><p class='section-note'>These gaps "
                           "could not be stood behind, usually because the "
                           "two price stamps were too far apart in time to "
                           "trust the comparison.</p>")
            watch_html += "".join(
                render_watch_card(a, "Unverified", "unverified")
                for a in view["unverified"])
        if not watch_html:
            watch_html = ("<div class='empty-state'><p>No near misses in the "
                          "latest cycle.</p></div>")

        if view["kills_today"]:
            kills_html = "".join(render_kill_card(k)
                                 for k in view["kills_today"])
        else:
            kills_html = ("<div class='empty-state'><p>No kills recorded "
                          "today. Nothing tried to fool the board, or nothing "
                          "was caught trying.</p></div>")

        body_sections = f"""
<section>
  <h2>Live gaps</h2>
  <p class="section-note">Gaps that survived the full cost stack and every
  trap check, at a size the pool can actually take.</p>
  {live_html}
</section>
<section>
  <h2>Near misses</h2>
  <p class="section-note">Real gaps between the two prices that the costs
  ate. They are shown so the size of the cost stack is never a secret.</p>
  {watch_html}
</section>
<section>
  <h2>The graveyard</h2>
  <p class="section-note">Gaps the board killed today because they were
  traps: frozen prices, painted prices, and other mirages. Each kill keeps
  its reason.</p>
  {kills_html}
</section>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Two Price Board</title>
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
  <header class="site-head">
    <h1>Two Price Board</h1>
    <p class="tagline">The same token trades on big exchanges and inside
    Solana pools at the same time, and the two prices drift apart. This
    board shows only the gaps that survive real trading costs and trap
    checks, and it shows its working for every number.</p>
    <p class="meta">{header_meta}</p>
  </header>
  {stats_html}
  {body_sections}
  <footer>
    <p><span class="attribution">Data by Coingecko API.</span>
    Pool reserves and trade counts come from Solana onchain data served by
    CoinGecko. Token mint checks are read directly from the Solana chain.
    This board records and reports prices. It never trades, never holds
    funds, and never connects a wallet.</p>
  </footer>
</div>
</body>
</html>
"""


def render_board(data_dir=DEFAULT_DATA_DIR):
    return render_html(build_view(load_store(data_dir)))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Render the Two Price Board from the recorder store.")
    parser.add_argument("--data-dir", default=DEFAULT_DATA_DIR)
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    page = render_board(args.data_dir)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(page)
    print(f"wrote {args.out} ({len(page)} bytes) from {args.data_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

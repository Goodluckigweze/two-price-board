"""Poll-cycle runner.

Builds the universe once, then polls it for a set number of cycles,
recording every observation, assessment, gap event and kill.

Run it through the vault wrapper so the CoinGecko key is present:

    python3 ~/workspace/custom-connectors/custom.coingecko/bin/run_fantasy_cmd.py \
        -- python3 -m tpb.runner --cycles 3 --sleep 120

An empty live board is a valid result. Nothing here trades, signs or
touches a wallet; it only reads market data.
"""
import argparse
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone

from . import config, engine, solana
from .cgclient import CGClient, CGError
from .recorder import EventTracker, Recorder
from .universe import build_universe

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_cycle(client, recorder, tracker, entries, mint_cache, cycle_no, refetch):
    stats = {"observations": 0, "assessments": 0, "errors": 0}
    now = time.time()
    for entry in entries:
        if refetch:
            try:
                entry.tickers = client.tickers_all_pages(entry.coin_id)
            except CGError:
                stats["errors"] += 1
                continue
        cex_rows = engine.credible_rows(entry.tickers, config.CEX_VENUES)
        dex_rows = engine.credible_rows(entry.tickers, config.SOL_DEX_VENUES)
        obs = engine.observation(entry.coin_id, entry.symbol, entry.name,
                                 cex_rows, dex_rows)
        if obs is None:
            continue
        recorder.append_observation(obs, now, cycle_no)
        stats["observations"] += 1

        assessment = None
        event_open = tracker.cycles_open(entry.coin_id) > 0
        if abs(obs["raw_gap_pct"]) >= config.ASSESS_FLOOR_PCT or event_open:
            try:
                pools_raw = client.token_pools(entry.mint)
            except CGError:
                # No pool data means no honest assessment this cycle.
                # Skipping beats killing a gap on missing evidence.
                pools_raw = None
                stats["errors"] += 1
            if pools_raw is not None:
                assessment = engine.assess(
                    entry.coin_id, entry.symbol, entry.name, cex_rows, dex_rows,
                    pools_raw, mint_cache.get(entry.mint), entry.mint_verified,
                    tracker.cycles_open(entry.coin_id), now)
            if assessment is not None:
                recorder.append_assessment(assessment, now, cycle_no)
                stats["assessments"] += 1
                if assessment["verdict"] == "KILLED":
                    recorder.append_kill(assessment, now, cycle_no)
        tracker.update(entry.coin_id, entry.symbol, obs["raw_gap_pct"],
                       assessment["best_net_gap_pct"] if assessment else None,
                       assessment["verdict"] if assessment else None,
                       now, cycle_no)
    return stats


def write_run_report(path, started, finished, entries, excluded, cycles,
                     request_count, summary):
    excl_reasons = Counter(e["reason"].split(":")[0] for e in excluded)
    lines = [
        "# Two Price Board run report",
        "",
        "Data by Coingecko API.",
        "",
        f"Run window (UTC): {datetime.fromtimestamp(started, timezone.utc).isoformat()}"
        f" to {datetime.fromtimestamp(finished, timezone.utc).isoformat()}",
        f"Poll cycles completed: {cycles}",
        f"CoinGecko API requests used: {request_count}",
        f"Universe size: {len(entries)} dual-listed, mint-verified tokens",
        "",
        "## Universe funnel",
        "",
    ]
    for reason, count in excl_reasons.most_common():
        lines.append(f"- excluded, {reason}: {count}")
    lines += [
        "",
        "## Headline numbers",
        "",
        f"Observations recorded: {summary['observations']}",
        f"Gaps assessed: {summary['assessments']}",
        f"Gap events opened: {summary['events_opened']}, "
        f"closed: {summary['events_closed']}",
        "",
        "## Verdicts",
        "",
    ]
    if summary["verdicts"]:
        for verdict, count in sorted(summary["verdicts"].items()):
            lines.append(f"- {verdict}: {count}")
    else:
        lines.append("- no gaps reached the assessment floor this run")
    lines += ["", "## Best real gap", ""]
    if summary["best_live"]:
        b = summary["best_live"]
        lines.append(
            f"{b['name']} ({b['symbol']}): net {b['best_net_gap_pct']:.2f}% at "
            f"${b['best_size_usd']:,.0f}, raw {b['raw_gap_pct']:.2f}%, {b['direction']}.")
    else:
        lines.append("No LIVE gap in this run. The board was honestly empty.")
    if summary["best_raw_observation"]:
        o = summary["best_raw_observation"]
        lines += ["", "## Largest raw gap observed", "",
                  f"{o['name']} ({o['symbol']}): {o['raw_gap_pct']:.2f}% raw "
                  f"(CEX ${o['cex_price']:.6g}, DEX ${o['dex_price']:.6g})."]
    lines += ["", "## Kills", ""]
    if summary["kills"]:
        for k in summary["kills"]:
            lines.append(
                f"- {k['name']} ({k['symbol']}): apparent gap "
                f"{k['apparent_raw_gap_pct']:.2f}%. " + "; ".join(k["reasons"]))
    else:
        lines.append("- no kills recorded this run")
    lines.append("")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Two Price Board poll runner")
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--sleep", type=int, default=config.DEFAULT_CYCLE_SLEEP_S,
                    help="seconds between cycles")
    ap.add_argument("--limit", type=int, default=config.CANDIDATE_LIMIT,
                    help="market candidates to screen for the universe")
    ap.add_argument("--data-dir", default=os.path.join(HERE, "data"))
    args = ap.parse_args(argv)

    client = CGClient()
    recorder = Recorder(args.data_dir)
    tracker = EventTracker(recorder)
    started = time.time()

    print(f"[{datetime.now(timezone.utc).isoformat()}] building universe "
          f"from top {args.limit} market candidates...", flush=True)
    try:
        entries, excluded = build_universe(client, candidate_limit=args.limit)
    except CGError as e:
        print(f"FATAL: {e}", file=sys.stderr)
        return 2
    print(f"universe: {len(entries)} tokens, {len(excluded)} excluded, "
          f"{client.request_count} API requests so far", flush=True)
    for e in entries:
        print(f"  {e.symbol:12s} {e.coin_id} mint {e.mint}", flush=True)

    print("reading mint accounts (read-only Solana RPC)...", flush=True)
    mint_cache = {}
    for e in entries:
        mint_cache[e.mint] = solana.fetch_mint(e.mint)
    bad = [e.symbol for e in entries if mint_cache[e.mint].error]
    if bad:
        print(f"  mint reads failed for: {', '.join(bad)} "
              f"(their tax checks will report UNKNOWN)", flush=True)

    for cycle in range(1, args.cycles + 1):
        print(f"[{datetime.now(timezone.utc).isoformat()}] cycle {cycle} "
              f"of {args.cycles}", flush=True)
        stats = run_cycle(client, recorder, tracker, entries, mint_cache,
                          cycle, refetch=(cycle > 1))
        print(f"  observations {stats['observations']}, assessments "
              f"{stats['assessments']}, errors {stats['errors']}, "
              f"API requests total {client.request_count}", flush=True)
        if cycle < args.cycles and args.sleep > 0:
            time.sleep(args.sleep)

    finished = time.time()
    summary = recorder.summarize(ts_from=started, ts_to=finished)
    report = write_run_report(
        os.path.join(args.data_dir, "run_report.md"),
        started, finished, entries, excluded, args.cycles,
        client.request_count, summary)
    recorder.write_daily_summary()
    print(report, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

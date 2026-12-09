"""Recorder: the memory of the board.

Append-only JSONL store:
- observations.jsonl: one line per token per cycle (credible prices, raw gap)
- assessments.jsonl:  full cost stack, trap checks and verdict per assessed gap
- events.jsonl:       gap event lifecycle (opened / updated / closed)
- kills.jsonl:        every KILLED verdict with token, apparent gap, reason

Gap events open when a raw gap first reaches EVENT_OPEN_PCT and close
when it falls back below it. Open events are rebuilt by replaying
events.jsonl, so a restarted runner keeps tracking (and the CAGE check
keeps its history) instead of starting blind.
"""
import json
import os
import time
from datetime import datetime, timezone

from . import config


def _append(path, record):
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, default=str) + "\n")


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


class EventTracker:
    """Tracks open gap events, rebuilt from the events log on start."""

    def __init__(self, recorder):
        self.recorder = recorder
        self.open_events = {}  # coin_id -> event state dict
        for rec in _read_all(recorder.events_path):
            self._apply(rec)

    def _apply(self, rec):
        coin = rec["coin_id"]
        kind = rec["kind"]
        if kind == "opened":
            self.open_events[coin] = {
                "coin_id": coin, "symbol": rec["symbol"],
                "opened_ts": rec["ts"], "cycles_open": 1,
                "peak_raw_gap_pct": rec["raw_gap_pct"],
                "peak_net_gap_pct": rec.get("net_gap_pct"),
                "verdicts": [rec.get("verdict")] if rec.get("verdict") else [],
            }
        elif kind == "updated" and coin in self.open_events:
            ev = self.open_events[coin]
            ev["cycles_open"] += 1
            ev["peak_raw_gap_pct"] = max(ev["peak_raw_gap_pct"], rec["raw_gap_pct"])
            net = rec.get("net_gap_pct")
            if net is not None:
                ev["peak_net_gap_pct"] = max(
                    ev["peak_net_gap_pct"] if ev["peak_net_gap_pct"] is not None else net,
                    net)
            if rec.get("verdict"):
                ev["verdicts"].append(rec["verdict"])
        elif kind == "closed":
            self.open_events.pop(coin, None)

    def cycles_open(self, coin_id):
        ev = self.open_events.get(coin_id)
        return ev["cycles_open"] if ev else 0

    def update(self, coin_id, symbol, raw_gap_pct, net_gap_pct, verdict, ts, cycle):
        """Feed one cycle's observation for a token. Returns the record
        written, or None when nothing changed."""
        ev = self.open_events.get(coin_id)
        if ev is None:
            if abs(raw_gap_pct) >= config.EVENT_OPEN_PCT:
                rec = {"kind": "opened", "ts": ts, "cycle": cycle,
                       "coin_id": coin_id, "symbol": symbol,
                       "raw_gap_pct": raw_gap_pct, "net_gap_pct": net_gap_pct,
                       "verdict": verdict}
                self.recorder.append_event(rec)
                self._apply(rec)
                return rec
            return None
        if abs(raw_gap_pct) < config.EVENT_OPEN_PCT:
            rec = {"kind": "closed", "ts": ts, "cycle": cycle,
                   "coin_id": coin_id, "symbol": symbol,
                   "raw_gap_pct": raw_gap_pct,
                   "lifetime_s": ts - ev["opened_ts"],
                   "cycles_open": ev["cycles_open"],
                   "peak_raw_gap_pct": ev["peak_raw_gap_pct"],
                   "peak_net_gap_pct": ev["peak_net_gap_pct"],
                   "verdicts": ev["verdicts"]}
            self.recorder.append_event(rec)
            self._apply(rec)
            return rec
        rec = {"kind": "updated", "ts": ts, "cycle": cycle,
               "coin_id": coin_id, "symbol": symbol,
               "raw_gap_pct": raw_gap_pct, "net_gap_pct": net_gap_pct,
               "verdict": verdict}
        self.recorder.append_event(rec)
        self._apply(rec)
        return rec


class Recorder:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self.observations_path = os.path.join(data_dir, "observations.jsonl")
        self.assessments_path = os.path.join(data_dir, "assessments.jsonl")
        self.events_path = os.path.join(data_dir, "events.jsonl")
        self.kills_path = os.path.join(data_dir, "kills.jsonl")

    def append_observation(self, obs, ts, cycle):
        _append(self.observations_path, {"ts": ts, "cycle": cycle, **obs})

    def append_assessment(self, assessment, ts, cycle):
        _append(self.assessments_path, {"ts": ts, "cycle": cycle, **assessment})

    def append_event(self, rec):
        _append(self.events_path, rec)

    def append_kill(self, assessment, ts, cycle):
        kill_reasons = [c["reason"] for c in assessment["checks"]
                        if c["status"] == "KILL"]
        _append(self.kills_path, {
            "ts": ts, "cycle": cycle,
            "coin_id": assessment["coin_id"], "symbol": assessment["symbol"],
            "name": assessment["name"],
            "apparent_raw_gap_pct": assessment["raw_gap_pct"],
            "direction": assessment["direction"],
            "reasons": kill_reasons,
        })

    # -- summaries ---------------------------------------------------------

    def summarize(self, ts_from=None, ts_to=None):
        """Aggregate the store over a time window into headline numbers."""
        def in_window(rec):
            ts = rec.get("ts") or 0
            if ts_from is not None and ts < ts_from:
                return False
            if ts_to is not None and ts > ts_to:
                return False
            return True

        obs = [r for r in _read_all(self.observations_path) if in_window(r)]
        asm = [r for r in _read_all(self.assessments_path) if in_window(r)]
        kills = [r for r in _read_all(self.kills_path) if in_window(r)]
        events = [r for r in _read_all(self.events_path) if in_window(r)]
        by_verdict = {}
        for a in asm:
            by_verdict[a["verdict"]] = by_verdict.get(a["verdict"], 0) + 1
        live = [a for a in asm if a["verdict"] == "LIVE"]
        best_live = max(live, key=lambda a: a["best_net_gap_pct"], default=None)
        best_raw = max(obs, key=lambda o: o["raw_gap_pct"], default=None)
        return {
            "observations": len(obs),
            "assessments": len(asm),
            "verdicts": by_verdict,
            "kills": kills,
            "events_opened": sum(1 for e in events if e["kind"] == "opened"),
            "events_closed": sum(1 for e in events if e["kind"] == "closed"),
            "best_live": best_live,
            "best_raw_observation": best_raw,
            "live_assessments": live,
        }

    def write_daily_summary(self, date_str=None):
        """Write summary-<date>.md for one UTC day. Returns the path."""
        if date_str is None:
            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        day = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        start = day.timestamp()
        s = self.summarize(ts_from=start, ts_to=start + 86400)
        lines = [
            f"# Two Price Board daily summary, {date_str}",
            "",
            "Data by Coingecko API.",
            "",
            f"Observations recorded: {s['observations']}",
            f"Gaps assessed: {s['assessments']}",
            f"Gap events opened: {s['events_opened']}, closed: {s['events_closed']}",
            "",
            "## Verdicts",
            "",
        ]
        if s["verdicts"]:
            for verdict, count in sorted(s["verdicts"].items()):
                lines.append(f"- {verdict}: {count}")
        else:
            lines.append("- none recorded")
        lines += ["", "## Best real gap", ""]
        if s["best_live"]:
            b = s["best_live"]
            lines.append(
                f"{b['name']} ({b['symbol']}): net {b['best_net_gap_pct']:.2f}% "
                f"at ${b['best_size_usd']:,.0f}, raw {b['raw_gap_pct']:.2f}%, "
                f"{b['direction']}.")
        else:
            lines.append("No LIVE gap today. An empty board is an honest board.")
        lines += ["", "## Kills", ""]
        if s["kills"]:
            for k in s["kills"]:
                when = datetime.fromtimestamp(k["ts"], timezone.utc).strftime("%H:%M UTC")
                lines.append(
                    f"- {when} {k['name']} ({k['symbol']}): apparent gap "
                    f"{k['apparent_raw_gap_pct']:.2f}%. " + "; ".join(k["reasons"]))
        else:
            lines.append("- no kills recorded")
        lines.append("")
        path = os.path.join(self.data_dir, f"summary-{date_str}.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
        return path

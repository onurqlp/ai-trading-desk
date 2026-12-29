"""Arastirma hatti: hipotez -> walk-forward backtest -> skeptik dogrulama -> kayit.

Kullanim:
    python -m desk.pipeline --research

Tum sonuclar gercek 2026 BTC 8s verisinden (binance_btcusdt_2026_8h.csv)
uretilir; maliyet, kayma, funding ve coklu-test duzeltmesi zorunludur.
Hicbir performans rakami uydurulmaz; gecemeyen REJECT edilir.
"""

import argparse
import datetime as dt
import hashlib
import importlib
import json
import math
from pathlib import Path
import statistics

from . import config as C
from . import storage as S

bt = importlib.import_module("desk.components.05_backtester")
va = importlib.import_module("desk.components.06_validator")


def _zvol(history, window=60):
    if len(history) < window + 1:
        return 0.0
    vols = [r["volume"] for r in history[-(window + 1) : -1]]
    sd = statistics.pstdev(vols)
    return (history[-1]["volume"] - statistics.fmean(vols)) / sd if sd else 0.0


def signal_fn(name):
    """Her sinyal yalnizca history=rows[:i+1] uzerinden hesaplanir."""

    def fn(row, i, history):
        if name == "post_drop_2pct_4h":
            return i >= 1 and (row["close"] / history[i - 1]["close"] - 1.0) < -0.02
        if name == "funding_extreme_short":
            return row["funding"] >= 0.0005
        if name == "funding_negative_long":
            return row["funding"] <= -0.0002
        if name == "high_wick_reversion":
            return (row["high"] / row["open"] - 1.0) >= 0.02
        if name == "volume_surge_long":
            return _zvol(history) >= 2.0
        return False

    return fn


def direction_of(name):
    return -1 if name in ("funding_extreme_short", "high_wick_reversion") else 1


HYPOTHESES = [
    "post_drop_2pct_4h",
    "funding_extreme_short",
    "funding_negative_long",
    "high_wick_reversion",
    "volume_surge_long",
]


def validate_research_source(source_path=None, *, require_volume=True):
    """Pure CSV validation: no database is opened and no values are filled."""
    rows = (
        bt.load_btc_csv(source_path) if source_path is not None else bt.load_btc_csv()
    )
    coverage = bt.series_coverage(rows)
    bt.split_research_rows(rows)
    if require_volume and any(
        isinstance(r.get("volume"), bool)
        or not isinstance(r.get("volume"), (int, float))
        or not math.isfinite(r["volume"])
        or r["volume"] < 0
        for r in rows
    ):
        raise bt.SeriesIntegrityError(
            "observed source volume incomplete or invalid; research blocked"
        )
    return rows, coverage


def _activated_source():
    """Onayli ve hash sabitli arastirma kaynagi; degismisse fail-closed."""
    import hashlib

    if not C.ACTIVE_RESEARCH_SOURCE:
        return None
    p = C.RESEARCH_CSV
    if (
        not p.exists()
        or hashlib.sha256(p.read_bytes()).hexdigest() != C.RESEARCH_CSV_SHA256
    ):
        raise bt.SeriesIntegrityError(
            "activated research source hash mismatch; research blocked"
        )
    return p


def run_research(names=None, con=None, source_path=None):
    # Gate source integrity before opening any research connection or writing.
    if source_path is not None:
        raise bt.SeriesIntegrityError(
            "explicit candidate is validation-only; database activation not approved"
        )
    source = _activated_source()
    names = names or HYPOTHESES
    rows, coverage = validate_research_source(
        source, require_volume="volume_surge_long" in names
    )
    if not coverage.get("contiguous"):
        raise bt.SeriesIntegrityError(
            "activated source coverage invalid; research blocked"
        )
    own = con is None
    con = con if con is not None else S.connect()
    _, holdout = bt.split_research_rows(rows)
    n_prior = con.execute("SELECT count(*) FROM experiments").fetchone()[0]
    n_trials = n_prior + len(names)
    results = []
    for name in names:
        fn, direction = signal_fn(name), direction_of(name)
        wf = bt.walk_forward(rows, fn, hold_bars=4, direction=direction)
        fee2 = bt.event_study(
            holdout, fn, hold_bars=4, fee_rt=2 * C.ROUND_TRIP_COST, direction=direction
        )[0]
        grid = {
            str(h): bt.event_study(holdout, fn, hold_bars=h, direction=direction)[0]
            for h in (3, 4, 5)
        }
        v = va.validate(
            wf["in_sample"],
            wf["out_of_sample"],
            n_trials_context=n_trials,
            fee_2x=fee2,
            param_grid=grid,
        )
        hid = "H-" + hashlib.sha256(name.encode()).hexdigest()[:8]
        con.execute(
            "INSERT INTO hypotheses VALUES (?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
            (
                hid,
                dt.datetime.now(dt.timezone.utc).isoformat(),
                "desk-pipeline-v1",
                2026,
                json.dumps(
                    {
                        "name": name,
                        "direction": direction,
                        "hold_bars": 4,
                        "rationale": "2026 BTC 8s gercek veri, makale+funding mekanizmalari",
                    }
                ),
            ),
        )
        eid = "E-" + hashlib.sha256((name + str(n_trials)).encode()).hexdigest()[:10]
        va.record(
            eid,
            hid,
            rows[0]["utc"],
            rows[-1]["utc"],
            len(rows),
            wf["in_sample"],
            wf["out_of_sample"],
            v,
            con=con,
        )
        results.append(
            {
                "name": name,
                "verdict": v["verdict"],
                "oos_n": wf["out_of_sample"]["n_trades"],
                "oos_avg_net": round(wf["out_of_sample"]["avg_net"], 5),
                "p_adj": round(v["p_adj"], 4),
                "reasons": v["reasons"],
            }
        )
    if own:
        con.close()
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--research", action="store_true")
    ap.add_argument(
        "--source-csv", type=Path, help="Explicit candidate source; dry-run only"
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate source coverage without DB or research output",
    )
    a = ap.parse_args()
    if a.source_csv is not None and not a.dry_run:
        ap.error("explicit candidate requires --dry-run; activation is not approved")
    try:
        if a.dry_run:
            _, coverage = validate_research_source(a.source_csv)
            print(
                json.dumps(
                    {
                        "mode": "source_validation_only",
                        "coverage": coverage,
                        "db_opened": False,
                        "candidate_activated": False,
                    },
                    indent=2,
                )
            )
            return
        res = run_research()
    except bt.SeriesIntegrityError as exc:
        raise SystemExit(f"RESEARCH_BLOCKED: {exc}") from exc
    print(
        json.dumps(
            {
                "n": len(res),
                "accepted": sum(r["verdict"] == "ACCEPT" for r in res),
                "rejected": sum(r["verdict"] == "REJECT" for r in res),
                "results": res,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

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


def _attach_volume(rows):
    """CSV'de hacim yok: gercek 8s hacim DuckDB candles tablosundan alinir."""
    con = S.connect()
    got = {
        (int(r[0]) // 1000): r[1]
        for r in con.execute(
            "SELECT ts_ms, volume FROM candles WHERE symbol='BTCUSDT' AND interval='8h' AND volume IS NOT NULL"
        ).fetchall()
    }
    con.close()
    for r in rows:
        ts = int(
            dt.datetime.strptime(r["utc"], "%Y-%m-%d %H:%M")
            .replace(tzinfo=dt.timezone.utc)
            .timestamp()
        )
        r["volume"] = got.get(ts, 0.0)
    return rows


def run_research(names=None, con=None):
    own = con is None
    con = con or S.connect()
    rows = _attach_volume(bt.load_btc_csv())
    names = names or HYPOTHESES
    n_prior = con.execute("SELECT count(*) FROM experiments").fetchone()[0]
    n_trials = n_prior + len(names)
    results = []
    for name in names:
        fn, direction = signal_fn(name), direction_of(name)
        wf = bt.walk_forward(rows, fn, hold_bars=4, direction=direction)
        fee2 = bt.event_study(
            rows, fn, hold_bars=4, fee_rt=2 * C.ROUND_TRIP_COST, direction=direction
        )[0]
        grid = {
            str(h): bt.event_study(rows, fn, hold_bars=h, direction=direction)[0]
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
    a = ap.parse_args()
    res = run_research()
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

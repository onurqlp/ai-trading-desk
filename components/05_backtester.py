"""Bilesen 05 — Look-ahead'siz olay calismasi / backtest motoru.

Kurallar:
 - Sinyal yalnizca bar i kapanisina kadar olan veriyle hesaplanir (history=rows[:i+1]).
 - Giris i+1 barinin ACILIS fiyatidir; cikis i+1+hold barinin ACILIS fiyatidir.
 - Komisyon + kayma (ROUND_TRIP_COST) ve funding carry dahildir.
 - Varsayilan olarak cakisAN sinyaller atlanir (allow_overlap=False).
 - Train/validation/holdout bolunmesi walk_forward() ile zorunlu kilar.

Kullanim:
    python -m desk.components.05_backtester --regression
    python -m desk.components.05_backtester --study
"""

import argparse
import csv
import json
import math
import statistics

from .. import config as C

CSV = C.PARENT / "binance_btcusdt_2026_8h.csv"
WINDOWS_CSV = C.PARENT / "binance_futures_30g_kayan_pencereler_2026.csv"


def load_btc_csv(path=None):
    rows = []
    with (path or CSV).open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            rows.append(
                {
                    "utc": r["utc"],
                    "open": float(r["open"]),
                    "high": float(r["high"]),
                    "low": float(r["low"]),
                    "close": float(r["close"]),
                    "funding": float(r["funding_rate"]),
                    "ret": float(r["log_ret"]),
                }
            )
    return rows


def metrics(trades, span_days=365):
    if not trades:
        return {
            "n_trades": 0,
            "avg_net": 0.0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "expectancy": 0.0,
            "sharpe": 0.0,
            "max_dd": 0.0,
            "avg_hold_h": 0.0,
        }
    vals = [t["net"] for t in trades]
    wins = [v for v in vals if v > 0]
    losses = [v for v in vals if v < 0]
    eq, peak, mdd = 0.0, 0.0, 0.0
    for v in vals:
        eq += v
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
    sd = statistics.pstdev(vals)
    per_year = len(vals) / max(span_days / 365.0, 1e-9)
    sharpe = (statistics.fmean(vals) / sd * math.sqrt(per_year)) if sd > 0 else 0.0
    return {
        "n_trades": len(vals),
        "avg_net": statistics.fmean(vals),
        "sd_net": statistics.pstdev(vals),
        "win_rate": len(wins) / len(vals),
        "profit_factor": (sum(wins) / abs(sum(losses))) if losses else float("inf"),
        "expectancy": statistics.fmean(vals),
        "sharpe": sharpe,
        "max_dd": mdd,
        "avg_hold_h": statistics.fmean([t["hold_h"] for t in trades]),
    }


def event_study(
    rows,
    signal_fn,
    hold_bars=4,
    fee_rt=C.ROUND_TRIP_COST,
    allow_overlap=False,
    direction=1,
    funding_carry=True,
):
    """signal_fn(row, idx, history) -> bool; history yalnizca rows[:idx+1]."""
    trades, last_exit = [], -1
    for i in range(len(rows) - 1 - hold_bars):
        if not allow_overlap and i < last_exit:
            continue
        if not signal_fn(rows[i], i, rows[: i + 1]):
            continue
        entry_idx = i + 1
        exit_idx = entry_idx + hold_bars
        entry, exit_ = rows[entry_idx]["open"], rows[exit_idx]["open"]
        gross = direction * (exit_ / entry - 1.0)
        fund_sum = (
            sum(rows[j]["funding"] for j in range(entry_idx, exit_idx))
            if funding_carry
            else 0.0
        )
        fund_pnl = -direction * fund_sum
        net = gross - fee_rt + fund_pnl
        trades.append(
            {
                "signal_idx": i,
                "entry_idx": entry_idx,
                "exit_idx": exit_idx,
                "gross": gross,
                "fee": fee_rt,
                "funding_pnl": fund_pnl,
                "net": net,
                "hold_h": hold_bars * 8,
            }
        )
        last_exit = exit_idx
    span = max(1, len(rows)) * 8 / 24.0
    return metrics(trades, span), trades


def walk_forward(rows, signal_fn, **kw):
    cut = int(len(rows) * 0.6)
    ins, ins_tr = event_study(rows[:cut], signal_fn, **kw)
    oos, oos_tr = event_study(rows[cut:], signal_fn, **kw)
    return {
        "in_sample": ins,
        "out_of_sample": oos,
        "oos_to_is_ratio": (oos["avg_net"] / ins["avg_net"])
        if ins["avg_net"] > 0
        else None,
    }


def regression():
    """Mevcut 2026 gerçek ölçümleriyle birebir regresyon (uydurma yok)."""
    rows = load_btc_csv()
    rets = [r["ret"] for r in rows]
    buf50 = 1 / 50 - C.MMR - 2 * C.TAKER
    wick50 = (
        sum(
            1
            for r in rows
            if max(
                abs(r["ret"]),
                abs(math.log(r["high"] / r["open"])),
                abs(math.log(r["low"] / r["open"])),
            )
            >= buf50
        )
        / len(rows)
        * 100
    )
    cum_fund = sum(r["funding"] for r in rows) * 100
    carry_net = cum_fund - 0.20  # mevcut rapordaki tek seferlik %0,20 tur komisyonu
    link = None
    if WINDOWS_CSV.exists():
        with WINDOWS_CSV.open("r", encoding="utf-8", newline="") as f:
            lk = [r for r in csv.DictReader(f) if r["symbol"] == "LINKUSDT"]
            if lk:
                link = (
                    sum(float(r["net30_after_fee_pct"]) > 0 for r in lk) / len(lk) * 100
                )
    got = {
        "n_obs": len(rows),
        "sigma_8h_pct": round(statistics.pstdev(rets) * 100, 2),
        "pct_8h_outside_50x": round(wick50, 2),
        "cash_carry_net_notional_pct": round(carry_net, 2),
        "link_30g_profitable_pct": round(link, 1) if link is not None else None,
    }
    exp = {
        "n_obs": 524,
        "sigma_8h_pct": 1.32,
        "pct_8h_outside_50x": 39.12,
        "cash_carry_net_notional_pct": 1.49,
        "link_30g_profitable_pct": 93.7,
    }
    tol = {
        "n_obs": 0,
        "sigma_8h_pct": 0.03,
        "pct_8h_outside_50x": 0.1,
        "cash_carry_net_notional_pct": 0.03,
        "link_30g_profitable_pct": 0.15,
    }
    checks = {
        k: {"expected": v, "got": got[k], "pass": abs((got[k] or -999) - v) <= tol[k]}
        for k, v in exp.items()
    }
    return {"checks": checks, "all_pass": all(c["pass"] for c in checks.values())}


def article_hypothesis(row, idx, history):
    """Makaledeki ornek: onceki 8s kapanisi %2+ dusmusse."""
    if idx < 1:
        return False
    return (row["close"] / history[idx - 1]["close"] - 1.0) < -0.02


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--regression", action="store_true")
    ap.add_argument("--study", action="store_true")
    a = ap.parse_args()
    if a.regression:
        r = regression()
        print(json.dumps(r, indent=2))
        if not r["all_pass"]:
            raise SystemExit("REGRESSION_FAIL")
        print("REGRESSION_PASS")
    if a.study:
        rows = load_btc_csv()
        res = walk_forward(rows, article_hypothesis, hold_bars=4)
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()

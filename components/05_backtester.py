"""Bilesen 05 — Look-ahead'siz olay calismasi / backtest motoru.

Kurallar:
 - Sinyal yalnizca bar i kapanisina kadar olan veriyle hesaplanir (history=rows[:i+1]).
 - Giris i+1 barinin ACILIS fiyatidir; cikis i+1+hold barinin ACILIS fiyatidir.
 - Komisyon + kayma (ROUND_TRIP_COST) ve funding carry dahildir.
 - Varsayilan olarak cakisAN sinyaller atlanir (allow_overlap=False).
 - Gercek 8 saatlik zaman ekseni ve eksiksiz funding zorunludur; boslukta fail-closed.
 - walk_forward() kronolojik 60% in-sample / 40% out-of-sample bolmesi kullanir.

Kullanim:
    python -m desk.components.05_backtester --regression
    python -m desk.components.05_backtester --study
"""

import argparse
import csv
import datetime as dt
import json
import math
from pathlib import Path
import statistics

from .. import config as C

CSV = C.PARENT / "binance_btcusdt_2026_8h.csv"
WINDOWS_CSV = C.PARENT / "binance_futures_30g_kayan_pencereler_2026.csv"

INTERVAL = dt.timedelta(hours=8)


class SeriesIntegrityError(ValueError):
    """Research cannot proceed with invalid or incomplete market/funding data."""


def _utc_timestamp(value):
    try:
        if not isinstance(value, str) or not ("T" in value or " " in value):
            raise ValueError("timestamp requires date and time")
        stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        # The source column is explicitly UTC; its legacy format is naive UTC.
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=dt.timezone.utc)
        if stamp.utcoffset() != dt.timedelta(0):
            raise ValueError("non-UTC offset")
        if stamp.hour % 8 or stamp.minute or stamp.second or stamp.microsecond:
            raise ValueError("not aligned to UTC 8-hour candles")
        return stamp.astimezone(dt.timezone.utc)
    except (ValueError, TypeError, OverflowError) as exc:
        raise SeriesIntegrityError(f"invalid UTC 8h timestamp: {value!r}") from exc


def series_coverage(rows, *, require_contiguous=True, require_funding_time=True):
    """Validate source records without filling gaps; report only observed coverage.

    Research requires the raw millisecond funding event timestamp for every bar.
    The historical checksum explicitly permits missing intervals and event times
    but still rejects malformed, duplicate, unordered or invalid data.
    Coverage is between first and last observed candles, not an assertion that
    the entire calendar year was collected.
    """
    if not rows:
        raise SeriesIntegrityError("no observed candles/funding records")
    previous = first = None
    missing = gap_intervals = missing_funding_times = 0
    for i, row in enumerate(rows):
        try:
            stamp = _utc_timestamp(row["utc"])
            for key in ("open", "high", "low", "close", "funding"):
                value = row[key]
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or (key != "funding" and value <= 0)
                ):
                    raise SeriesIntegrityError(f"invalid {key} at row {i}")
            event_ms = row.get("funding_time_ms")
            if event_ms is None:
                missing_funding_times += 1
            else:
                open_ms = int(stamp.timestamp() * 1000)
                if (
                    isinstance(event_ms, bool) or not isinstance(event_ms, int)
                    or not open_ms <= event_ms < open_ms + 8 * 3600 * 1000
                ):
                    raise SeriesIntegrityError(f"funding event not in UTC 8h candle at row {i}")
            if row["high"] < max(row["open"], row["close"]) or row["low"] > min(
                row["open"], row["close"]
            ):
                raise SeriesIntegrityError(f"inconsistent OHLC at row {i}")
        except (KeyError, TypeError) as exc:
            raise SeriesIntegrityError(f"missing/malformed candle or funding at row {i}") from exc
        if first is None:
            first = stamp
        if previous is not None:
            delta = stamp - previous
            if delta <= dt.timedelta(0):
                raise SeriesIntegrityError(f"duplicate or unordered UTC timestamp at row {i}")
            steps, remainder = divmod(delta, INTERVAL)
            if remainder:
                raise SeriesIntegrityError(f"timestamp interval is not a multiple of 8h at row {i}")
            if steps > 1:
                missing += steps - 1
                gap_intervals += 1
        previous = stamp
    result = {
        "observed": len(rows),
        "expected_between_observed_bounds": len(rows) + missing,
        "missing": missing,
        "gap_intervals": gap_intervals,
        "missing_funding_event_timestamps": missing_funding_times,
        "first_utc": first.isoformat(),
        "last_utc": previous.isoformat(),
        "contiguous": missing == 0,
    }
    if require_contiguous and missing:
        raise SeriesIntegrityError(
            f"incomplete UTC 8h research data: {len(rows)}/{len(rows) + missing} "
            f"observations, {missing} missing intervals across {gap_intervals} gaps; "
            "research blocked (no invented bars/funding)"
        )
    if require_funding_time and missing_funding_times:
        raise SeriesIntegrityError(
            f"{missing_funding_times}/{len(rows)} raw funding event timestamps missing; research blocked"
        )
    return result


def load_btc_csv(path=None):
    rows = []
    source = Path(path) if isinstance(path, (str, bytes)) else (path or CSV)
    with source.open("r", encoding="utf-8", newline="") as f:
        for i, r in enumerate(csv.DictReader(f), 2):
            try:
                row = {
                    "utc": r["utc"],
                    "open": float(r["open"]),
                    "high": float(r["high"]),
                    "low": float(r["low"]),
                    "close": float(r["close"]),
                    "funding": float(r["funding_rate"]),
                    "ret": float(r["log_ret"]),
                }
                if "funding_time_ms" in r:
                    row["funding_time_ms"] = int(r["funding_time_ms"])
                if "volume" in r:
                    row["volume"] = float(r["volume"])
                rows.append(row)
            except (KeyError, TypeError, ValueError) as exc:
                raise SeriesIntegrityError(f"malformed source CSV candle/funding at line {i}") from exc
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
    """signal_fn sees only closed history; entry/exit are next/hold opens.

    Funding uses preserved raw event timestamps in [entry, exit).
    If event and modeled fill share a timestamp, entry-inclusive is an
    explicit simulation convention, not evidence of actual exchange execution.
    No missing rates or bars are imputed.
    """
    series_coverage(rows)
    if isinstance(hold_bars, bool) or not isinstance(hold_bars, int) or hold_bars < 1:
        raise ValueError("hold_bars must be a positive integer")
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
        entry_ms = int(_utc_timestamp(rows[entry_idx]["utc"]).timestamp() * 1000)
        exit_ms = int(_utc_timestamp(rows[exit_idx]["utc"]).timestamp() * 1000)
        fund_sum = (
            sum(
                rows[j]["funding"]
                for j in range(entry_idx, exit_idx)
                if entry_ms <= rows[j]["funding_time_ms"] < exit_ms
            )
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


def split_research_rows(rows):
    series_coverage(rows)
    if len(rows) < 2:
        raise SeriesIntegrityError("not enough contiguous UTC 8h data for IS/OOS split")
    cut = int(len(rows) * 0.6)
    return rows[:cut], rows[cut:]


def walk_forward(rows, signal_fn, **kw):
    train, holdout = split_research_rows(rows)
    ins, ins_tr = event_study(train, signal_fn, **kw)
    oos, oos_tr = event_study(holdout, signal_fn, **kw)
    return {
        "in_sample": ins,
        "out_of_sample": oos,
        "oos_to_is_ratio": (oos["avg_net"] / ins["avg_net"])
        if ins["avg_net"] > 0
        else None,
    }


def regression():
    """Historical observed-subset checksum; NOT a validated annual result."""
    rows = load_btc_csv()
    coverage = series_coverage(rows, require_contiguous=False, require_funding_time=False)
    rets = [r["ret"] for r in rows]
    if not all(math.isfinite(v) for v in rets):
        raise SeriesIntegrityError("non-finite historical return")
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
    return {
        "mode": "historical_observed_subset_checksum_not_validated_year",
        "year_result_validated": False,
        "coverage": coverage,
        "checks": checks,
        "all_pass": all(c["pass"] for c in checks.values()),
    }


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
        try:
            res = walk_forward(rows, article_hypothesis, hold_bars=4)
        except SeriesIntegrityError as exc:
            raise SystemExit(f"RESEARCH_BLOCKED: {exc}") from exc
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()

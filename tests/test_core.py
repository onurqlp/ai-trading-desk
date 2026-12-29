import importlib
import math

import duckdb
import pytest

from desk import config as C
from desk import storage as S

bt = importlib.import_module("desk.components.05_backtester")
an = importlib.import_module("desk.components.02_anomaly_scanner")
va = importlib.import_module("desk.components.06_validator")


def _rows(n=20):
    return [
        {
            "utc": f"t{i}",
            "open": 100.0 + i * 0.1,
            "high": 101.0 + i * 0.1,
            "low": 99.0 + i * 0.1,
            "close": 100.0 + i * 0.1,
            "funding": 0.0001,
            "ret": 0.001,
        }
        for i in range(n)
    ]


def test_regression_2026_baseline():
    r = bt.regression()
    assert r["all_pass"] is True, r
    assert r["checks"]["n_obs"]["got"] == 524
    assert r["checks"]["link_30g_profitable_pct"]["got"] == 93.7


def test_no_lookahead_and_entry_at_next_open():
    rows = _rows()
    seen = {}

    def sig(row, idx, history):
        assert len(history) == idx + 1 and history[-1] is row
        if idx == 3:
            seen["len"] = len(history)
            seen["last_is_row"] = history[-1] is row
            return True
        return False

    m, trades = bt.event_study(rows, sig, hold_bars=4)
    assert seen["len"] == 4
    assert seen["last_is_row"] is True
    assert len(trades) == 1
    assert trades[0]["signal_idx"] == 3
    assert trades[0]["entry_idx"] == 4
    assert trades[0]["exit_idx"] == 8


def test_costs_and_funding_are_applied():
    rows = _rows(30)
    sig = lambda r, i, h: i % 6 == 0
    m0, t0 = bt.event_study(rows, sig, hold_bars=4, fee_rt=0.0, funding_carry=False)
    m1, t1 = bt.event_study(rows, sig, hold_bars=4, fee_rt=0.003, funding_carry=False)
    m2, t2 = bt.event_study(rows, sig, hold_bars=4, fee_rt=0.0, funding_carry=True)
    assert t0[0]["net"] > t1[0]["net"]
    assert t2[0]["funding_pnl"] < 0  # uzun pozisyon pozitif funding ode


def test_overlap_disabled():
    rows = _rows(30)
    m, trades = bt.event_study(
        rows, lambda r, i, h: True, hold_bars=4, allow_overlap=False
    )
    assert [t["entry_idx"] for t in trades] == [1, 6, 11, 16, 21]


def test_validator_rejects_multiple_testing_and_small_sample():
    m = {"n_trades": 10, "avg_net": 0.02, "sd_net": 0.02, "sharpe": 1.0}
    v = va.validate(m, m, n_trials_context=100)
    assert v["verdict"] == "REJECT"
    assert v["checks"]["multiple_testing"] is False
    assert v["checks"]["min_trades"] is False


def test_validator_accepts_robust_oos():
    ins = {"n_trades": 120, "avg_net": 0.010, "sd_net": 0.02, "sharpe": 5.0}
    oos = {"n_trades": 80, "avg_net": 0.008, "sd_net": 0.02, "sharpe": 4.0}
    v = va.validate(
        ins, oos, n_trials_context=1, fee_2x=oos, param_grid={"a": oos, "b": oos}
    )
    assert v["verdict"] == "ACCEPT", v


def test_anomaly_synthetic_volume():
    con = duckdb.connect(":memory:")
    con.execute(S.SCHEMA)
    for i in range(60):
        vol = 900.0 + i
        if i == 59:
            vol = 5000.0
        con.execute(
            "INSERT INTO candles VALUES ('BTCUSDT','8h',?,100,101,99,100,?)",
            (1700000000000 + i * 8 * 3600 * 1000, vol),
        )
    out = an.scan(con)
    assert any(x["symbol"] == "BTCUSDT" and x["kind"] == "VOLUME" for x in out), out
    con.close()

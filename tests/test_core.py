import datetime as dt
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
            "utc": (
                dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
                + i * dt.timedelta(hours=8)
            ).isoformat(),
            "open": 100.0 + i * 0.1,
            "high": 101.0 + i * 0.1,
            "low": 99.0 + i * 0.1,
            "close": 100.0 + i * 0.1,
            "funding": 0.0001,
            "funding_time_ms": int(
                dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc).timestamp() * 1000
                + i * 8 * 3600 * 1000
                + (i % 7)
            ),
            "ret": 0.001,
        }
        for i in range(n)
    ]


def test_regression_2026_baseline():
    r = bt.regression()
    assert r["all_pass"] is True, r
    assert r["checks"]["n_obs"]["got"] == 524
    assert r["checks"]["link_30g_profitable_pct"]["got"] == 93.7
    assert r["coverage"]["observed"] == 524
    assert r["coverage"]["expected_between_observed_bounds"] == 1081
    assert r["coverage"]["missing"] == 557
    assert r["coverage"]["contiguous"] is False
    assert r["year_result_validated"] is False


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


def test_contiguous_exact_funding_and_hold():
    rows = _rows(15)
    seen = []

    def sig(row, idx, history):
        assert len(history) == idx + 1 and row is history[-1]
        seen.append(idx)
        return idx == 2

    for direction in (1, -1):
        _, trades = bt.event_study(rows, sig, hold_bars=4, direction=direction)
        trade = trades[0]
        assert (trade["signal_idx"], trade["entry_idx"], trade["exit_idx"]) == (2, 3, 7)
        assert trade["hold_h"] == 32
        assert dt.datetime.fromisoformat(rows[7]["utc"]) - dt.datetime.fromisoformat(
            rows[3]["utc"]
        ) == dt.timedelta(hours=32)
        assert trade["funding_pnl"] == pytest.approx(-direction * 4 * 0.0001)
        gross = direction * (rows[7]["open"] / rows[3]["open"] - 1)
        assert trade["net"] == pytest.approx(
            gross - C.ROUND_TRIP_COST - direction * 4 * 0.0001
        )


@pytest.mark.parametrize(
    "case",
    [
        "gap",
        "duplicate",
        "unordered",
        "malformed",
        "non_utc",
        "misaligned",
        "bad_price",
        "bad_funding",
        "missing_funding",
        "funding_timestamp_missing",
        "funding_timestamp_outside",
    ],
)
def test_research_rejects_invalid_time_or_values(case):
    rows = _rows(12)
    if case == "gap":
        del rows[4]
    elif case == "duplicate":
        rows[4]["utc"] = rows[3]["utc"]
    elif case == "unordered":
        rows[3], rows[4] = rows[4], rows[3]
    elif case == "malformed":
        rows[4]["utc"] = "not-a-time"
    elif case == "non_utc":
        rows[4]["utc"] = "2026-01-02T08:00:00+03:00"
    elif case == "misaligned":
        rows[4]["utc"] = "2026-01-02T08:05:00+00:00"
    elif case == "bad_price":
        rows[4]["open"] = float("nan")
    elif case == "bad_funding":
        rows[4]["funding"] = float("inf")
    elif case == "missing_funding":
        del rows[4]["funding"]
    elif case == "funding_timestamp_missing":
        del rows[4]["funding_time_ms"]
    elif case == "funding_timestamp_outside":
        rows[4]["funding_time_ms"] += 8 * 3600 * 1000

    def no_signal(*args):
        pytest.fail("invalid source must fail before signal evaluation")

    with pytest.raises(bt.SeriesIntegrityError):
        bt.event_study(rows, no_signal)
    with pytest.raises(bt.SeriesIntegrityError):
        bt.walk_forward(rows, no_signal)


def test_research_activated_source_hash_guard_before_db(monkeypatch):
    pipe = importlib.import_module("desk.pipeline")

    def forbidden(*args):
        pytest.fail(
            "unverified activated source must not open or mutate the research DB"
        )

    monkeypatch.setattr(C, "RESEARCH_CSV_SHA256", "0" * 64)
    monkeypatch.setattr(pipe.S, "connect", forbidden)
    with pytest.raises(bt.SeriesIntegrityError, match="hash mismatch"):
        pipe.run_research()


def test_bad_csv_funding_fails_with_source_line():
    import io

    class MemoryCSV:
        def open(self, *args, **kwargs):
            return io.StringIO(
                "utc,open,high,low,close,funding_rate,log_ret\n"
                "2026-01-01 00:00,100,101,99,100,,0\n"
            )

    with pytest.raises(bt.SeriesIntegrityError, match="line 2"):
        bt.load_btc_csv(MemoryCSV())


def test_research_cost_and_grid_use_holdout_only(monkeypatch):
    pipe = importlib.import_module("desk.pipeline")
    rows = _rows(40)
    calls = []
    original_study = bt.event_study

    class MemoryConnection:
        def execute(self, query, params=None):
            return self

        def fetchone(self):
            return (0,)

    def study_spy(used_rows, signal_fn, **kw):
        calls.append(
            (used_rows[0]["utc"], len(used_rows), kw.get("fee_rt"), kw.get("hold_bars"))
        )
        return original_study(used_rows, signal_fn, **kw)

    def forbidden(*args, **kwargs):
        pytest.fail("synthetic test must not open actual research DB")

    monkeypatch.setattr(bt, "load_btc_csv", lambda path=None: rows)
    monkeypatch.setattr(bt, "event_study", study_spy)
    monkeypatch.setattr(pipe.S, "connect", forbidden)
    monkeypatch.setattr(pipe.va, "record", lambda *args, **kw: None)
    result = pipe.run_research(["post_drop_2pct_4h"], con=MemoryConnection())
    assert len(result) == 1
    assert calls[0][:2] == (rows[0]["utc"], 24)
    assert len(calls) == 6
    assert all(c[:2] == (rows[24]["utc"], 16) for c in calls[1:])
    assert calls[2][2] == 2 * C.ROUND_TRIP_COST
    assert [c[3] for c in calls[3:]] == [3, 4, 5]


def test_funding_timestamp_and_volume_preserved_and_candidate_validation_no_db(
    monkeypatch,
):
    import io

    pipe = importlib.import_module("desk.pipeline")
    local = _rows(2)
    moment = local[0]["funding_time_ms"] + 8

    class MemoryCSV:
        def open(self, *args, **kwargs):
            return io.StringIO(
                "utc,open,high,low,close,volume,funding_rate,funding_time_ms,log_ret\n"
                f"2026-01-01 00:00,100,101,99,100,20,0.0001,{moment},0\n"
                f"2026-01-01 08:00,100,101,99,100,30,0.0002,{moment + 28800000},0\n"
            )

    def forbidden(*args):
        pytest.fail("candidate validation must not open DB")

    monkeypatch.setattr(pipe.S, "connect", forbidden)
    source = MemoryCSV()
    rows, coverage = pipe.validate_research_source(source)
    assert coverage["contiguous"] and coverage["missing_funding_event_timestamps"] == 0
    assert [r["funding_time_ms"] for r in rows] == [moment, moment + 28800000]
    assert [r["volume"] for r in rows] == [20, 30]
    with pytest.raises(bt.SeriesIntegrityError, match="activation not approved"):
        pipe.run_research(source_path=source)


def test_explicit_candidate_rejected_even_with_provided_connection(monkeypatch):
    pipe = importlib.import_module("desk.pipeline")

    class ForbiddenConnection:
        def execute(self, *args, **kwargs):
            pytest.fail(
                "validation-only candidate must not execute even with supplied connection"
            )

    def forbidden(*args, **kwargs):
        pytest.fail(
            "candidate run_research must reject before validating or opening DB"
        )

    monkeypatch.setattr(pipe, "validate_research_source", forbidden)
    monkeypatch.setattr(pipe.S, "connect", forbidden)
    with pytest.raises(bt.SeriesIntegrityError, match="activation not approved"):
        pipe.run_research(
            source_path="nonactivated-candidate.csv", con=ForbiddenConnection()
        )

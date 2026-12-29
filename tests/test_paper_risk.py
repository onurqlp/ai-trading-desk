import importlib
import json
import time
from pathlib import Path

import duckdb
import pytest

from desk import config as C
from desk import storage as S

rm = importlib.import_module("desk.components.07_risk_manager")
pt = importlib.import_module("desk.components.08_paper_trader")


def test_risk_limits_fail_closed():
    assert C.verify_risk_config() is True
    assert rm.check(100, 0, 0, data_age_sec=0, price_ok=True)[0] is True
    assert rm.check(501, 0, 0, data_age_sec=0, price_ok=True)[0] is False
    assert rm.check(100, 2950, 0, data_age_sec=0, price_ok=True)[0] is False
    assert rm.check(100, 0, -200, data_age_sec=0, price_ok=True)[0] is False
    assert rm.check(100, 0, 0, data_age_sec=999, price_ok=True)[0] is False
    assert rm.check(100, 0, 0, data_age_sec=0, price_ok=False)[0] is False


def test_no_private_api_or_real_orders_in_source():
    """AST düzeyinde: kodda private alanlar veya emir uclari bulunmaz."""
    import ast

    attrs = {"apiKey", "secret", "create_order", "new_order"}
    paths = ["/fapi/v1/order", "/api/v3/order", "/v5/order/create"]
    root = Path(__file__).resolve().parents[1]
    files = sorted(root.glob("**/*.py"))
    assert files
    hits = []
    for f in files:
        if ".venv" in str(f) or "tests" in f.parts:
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in attrs:
                hits.append((f.name, node.attr))
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if any(p in node.value for p in paths):
                    hits.append((f.name, node.value))
    assert not hits, hits


def test_paper_order_and_reject():
    con = duckdb.connect(":memory:")
    con.execute(S.SCHEMA)
    r1 = pt.submit("BTCUSDT", "BUY", 0.002, 48000.0, con=con, source_ts_ms=int(time.time()*1000))
    assert r1["status"] == "FILLED_PAPER"
    assert r1["fee"] == pytest.approx(0.002 * 48000.0 * C.TAKER)
    r2 = pt.submit("BTCUSDT", "BUY", 1.0, 48000.0, con=con, source_ts_ms=int(time.time()*1000))  # 48k > 500
    assert r2["status"] == "REJECTED"
    assert con.execute("SELECT count(*) FROM paper_orders").fetchone()[0] == 1
    con.close()

PINNED_SHA = "f756c15f5aedec81435f7b77da86b574cb25cdc3d4f9e94bc6173d2dbb56d747"
NOW_MS = 1_800_000_000_000


class MemoryRiskConfig:
    def __init__(self, raw=None):
        self.raw = raw

    def exists(self):
        return self.raw is not None

    def read_bytes(self):
        if self.raw is None:
            raise FileNotFoundError("synthetic")
        return self.raw

    def read_text(self, *args, **kwargs):
        return self.read_bytes().decode("utf-8")

    def write_text(self, *args, **kwargs):
        pytest.fail("missing risk config must never be created")


def test_risk_sha_pinned_and_missing_never_created(monkeypatch):
    assert C.risk_config_sha256() == PINNED_SHA
    monkeypatch.setattr(C, "RISK_CONFIG", MemoryRiskConfig())
    assert C.verify_risk_config() is False
    assert C.risk_config_sha256() is None
    assert rm.check(100, 0, 0, data_age_sec=0, price_ok=True)[0] is False


def test_risk_config_rejects_byte_and_type_changes(monkeypatch):
    raw = C.RISK_CONFIG.read_bytes()
    limits = dict(C.RISK_LIMITS)
    cases = [
        raw + b" ",
        json.dumps(limits).encode(),
        json.dumps({**limits, "paper_only": 1, "allow_private_api": 0}).encode(),
        json.dumps({**limits, "max_order_notional": 501.0}).encode(),
        b'{',
    ]
    for modified in cases:
        monkeypatch.setattr(C, "RISK_CONFIG", MemoryRiskConfig(modified))
        assert C.verify_risk_config() is False
        assert rm.check(100, 0, 0, data_age_sec=0, price_ok=True)[0] is False


def test_in_memory_risk_limits_cannot_be_modified(monkeypatch):
    with pytest.raises(TypeError):
        C.RISK_LIMITS["max_order_notional"] = C.RISK_LIMITS["max_order_notional"]
    monkeypatch.setattr(C, "RISK_LIMITS", {**C.RISK_LIMITS, "max_order_notional": 1000.0})
    assert C.verify_risk_config() is False
    assert rm.check(600, 0, 0, data_age_sec=0, price_ok=True)[0] is False


@pytest.mark.parametrize("order,exposure,pnl,age,price", [
    (True, 0, 0, 0, True),
    (float("nan"), 0, 0, 0, True),
    (float("inf"), 0, 0, 0, True),
    (100, -1, 0, 0, True),
    (100, float("nan"), 0, 0, True),
    (100, float("inf"), 0, 0, True),
    (100, False, 0, 0, True),
    (100, 0, float("nan"), 0, True),
    (100, 0, float("inf"), 0, True),
    (100, 0, False, 0, True),
    (100, 0, 0, None, True),
    (100, 0, 0, float("nan"), True),
    (100, 0, 0, float("inf"), True),
    (100, 0, 0, -1, True),
    (100, 0, 0, False, True),
    (100, 0, 0, 0, 1),
    (100, 0, 0, 0, None),
])
def test_invalid_risk_inputs_fail_closed(order, exposure, pnl, age, price):
    assert rm.check(order, exposure, pnl, data_age_sec=age, price_ok=price)[0] is False


def test_unknown_age_and_price_fail_closed():
    assert rm.check(100, 0, 0, price_ok=True)[0] is False
    assert rm.check(100, 0, 0, data_age_sec=0)[0] is False


@pytest.mark.parametrize("symbol,side,qty,price,source_ts_ms", [
    ("BTCUSDT", "BUY", 1, 100, None),
    ("BTCUSDT", "BUY", 1, 100, NOW_MS + 1),
    ("BTCUSDT", "BUY", 1, 100, 10**400),
    ("BTCUSDT", "BUY", 1, 100, NOW_MS - 601_000),
    ("BTCUSDT", "BUY", 1, 100, True),
    ("BTCUSDT", "BUY", 1, 100, float("nan")),
    ("BTCUSDT", "BUY", 1, 100, NOW_MS / 1000),
    ("BTCUSDT", "BUY", True, 100, NOW_MS),
    ("BTCUSDT", "BUY", -1, 100, NOW_MS),
    ("BTCUSDT", "BUY", float("inf"), 100, NOW_MS),
    ("BTCUSDT", "BUY", 1, True, NOW_MS),
    ("BTCUSDT", "BUY", 1, -100, NOW_MS),
    ("BTCUSDT", "BUY", 1, float("nan"), NOW_MS),
    ("UNKNOWN", "BUY", 1, 100, NOW_MS),
    ("BTCUSDT", "INVALID", 1, 100, NOW_MS),
    ("BTCUSDT", "BUY", 10, 100, NOW_MS),
])
def test_invalid_paper_order_rejected_before_connect(monkeypatch, symbol, side, qty, price, source_ts_ms):
    monkeypatch.setattr(pt.time, "time", lambda: NOW_MS / 1000)
    def forbidden_connect():
        pytest.fail("invalid input reached persistent DB connection")
    monkeypatch.setattr(S, "connect", forbidden_connect)
    result = pt.submit(symbol, side, qty, price, source_ts_ms=source_ts_ms)
    assert result["status"] == "REJECTED"


def test_fresh_paper_order_simulates_in_memory(monkeypatch):
    monkeypatch.setattr(pt.time, "time", lambda: NOW_MS / 1000)
    con = duckdb.connect(":memory:")
    try:
        con.execute(S.SCHEMA)
        result = pt.submit("BTCUSDT", "BUY", 1, 100, con=con, source_ts_ms=NOW_MS-600_000)
        assert result["status"] == "FILLED_PAPER"
        assert result["notional"] == 100
        assert con.execute("SELECT count(*) FROM paper_orders").fetchone()[0] == 1
        invalid = pt.submit("BTCUSDT", "BUY", 1, 100, con=con, source_ts_ms=NOW_MS-600_001)
        assert invalid["status"] == "REJECTED"
        assert con.execute("SELECT count(*) FROM paper_orders").fetchone()[0] == 1
    finally:
        con.close()


def test_demo_is_memory_only(monkeypatch, capsys):
    import sys
    monkeypatch.setattr(sys, "argv", ["08_paper_trader", "--demo"])
    def forbidden_connect():
        pytest.fail("demo reached persistent DB connection")
    monkeypatch.setattr(S, "connect", forbidden_connect)
    pt.main()
    assert json.loads(capsys.readouterr().out)["status"] == "FILLED_PAPER"

def test_corrupt_existing_paper_rows_fail_closed(monkeypatch):
    monkeypatch.setattr(pt.time, "time", lambda: NOW_MS / 1000)
    con = duckdb.connect(":memory:")
    try:
        con.execute(S.SCHEMA)
        con.execute("INSERT INTO paper_orders VALUES (?,?,?,?,?,?,?,?,?,?)",
                    ("bad", NOW_MS, "BTCUSDT", "BUY", 1, 100, 0, "FILLED_PAPER",
                     float("nan"), "synthetic corrupt row"))
        result = pt.submit("BTCUSDT", "BUY", 1, 100, con=con, source_ts_ms=NOW_MS)
        assert result["status"] == "REJECTED"
        assert con.execute("SELECT count(*) FROM paper_orders").fetchone()[0] == 1
    finally:
        con.close()

def _insert_paper_fixture(con, oid, ts, qty, price, pnl):
    con.execute("INSERT INTO paper_orders VALUES (?,?,?,?,?,?,?,?,?,?)",
                (oid, ts, "BTCUSDT", "BUY", qty, price, 0, "FILLED_PAPER",
                 pnl, "synthetic test row"))


def _istanbul_day_start_ms(now_ms):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tr_now = datetime.fromtimestamp(now_ms/1000, ZoneInfo("Europe/Istanbul"))
    return int(tr_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()*1000)


def test_yesterday_profit_cannot_offset_today_daily_loss(monkeypatch):
    monkeypatch.setattr(pt.time, "time", lambda: NOW_MS / 1000)
    day_start = _istanbul_day_start_ms(NOW_MS)
    con = duckdb.connect(":memory:")
    try:
        con.execute(S.SCHEMA)
        _insert_paper_fixture(con, "yesterday", day_start - 1, 1, 100, 300)
        _insert_paper_fixture(con, "today", day_start, 1, 100, -200)
        result = pt.submit("BTCUSDT", "BUY", 1, 100, con=con, source_ts_ms=NOW_MS)
        assert result["status"] == "REJECTED"
        assert con.execute("SELECT count(*) FROM paper_orders").fetchone()[0] == 2
    finally:
        con.close()


def test_yesterday_loss_is_outside_current_istanbul_day(monkeypatch):
    monkeypatch.setattr(pt.time, "time", lambda: NOW_MS / 1000)
    day_start = _istanbul_day_start_ms(NOW_MS)
    con = duckdb.connect(":memory:")
    try:
        con.execute(S.SCHEMA)
        _insert_paper_fixture(con, "yesterday", day_start - 1, 1, 100, -200)
        result = pt.submit("BTCUSDT", "BUY", 1, 100, con=con, source_ts_ms=NOW_MS)
        assert result["status"] == "FILLED_PAPER"
        assert con.execute("SELECT count(*) FROM paper_orders").fetchone()[0] == 2
    finally:
        con.close()


@pytest.mark.parametrize("qty,price,ts", [(-1, -100, NOW_MS), (1, 100, NOW_MS+1)])
def test_invalid_legacy_paper_values_cannot_be_netted(monkeypatch, qty, price, ts):
    monkeypatch.setattr(pt.time, "time", lambda: NOW_MS / 1000)
    con = duckdb.connect(":memory:")
    try:
        con.execute(S.SCHEMA)
        _insert_paper_fixture(con, "corrupt", ts, qty, price, 0)
        result = pt.submit("BTCUSDT", "BUY", 1, 100, con=con, source_ts_ms=NOW_MS)
        assert result["status"] == "REJECTED"
        assert con.execute("SELECT count(*) FROM paper_orders").fetchone()[0] == 1
    finally:
        con.close()


def test_concurrent_submissions_cannot_exceed_exposure(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    monkeypatch.setattr(pt.time, "time", lambda: NOW_MS / 1000)
    con = duckdb.connect(":memory:")
    con.execute(S.SCHEMA)
    for i, qty in enumerate([5, 5, 5, 5, 5, 4]):
        _insert_paper_fixture(con, f"opening{i}", NOW_MS-1000, qty, 100, 0)
    lock = threading.Lock()
    both_read = threading.Event()
    simultaneous = threading.Barrier(2)
    original = pt._exposure_and_pnl
    count = 0

    def slowed_read(*args, **kwargs):
        nonlocal count
        result = original(*args, **kwargs)
        with lock:
            count += 1
            if count == 2:
                both_read.set()
        # Old code lets both read 2900 before either inserts.
        # Serialized code blocks the second read; first proceeds after timeout.
        both_read.wait(0.20)
        return result

    monkeypatch.setattr(pt, "_exposure_and_pnl", slowed_read)

    def run(cursor):
        simultaneous.wait(timeout=3)
        return pt.submit("BTCUSDT", "BUY", 1, 100, con=cursor, source_ts_ms=NOW_MS)

    c1, c2 = con.cursor(), con.cursor()
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1, f2 = pool.submit(run, c1), pool.submit(run, c2)
            results = [f1.result(timeout=5), f2.result(timeout=5)]
        assert sorted(r["status"] for r in results) == ["FILLED_PAPER", "REJECTED"]
        assert con.execute("SELECT sum(qty*price) FROM paper_orders").fetchone()[0] == 3000
    finally:
        c1.close()
        c2.close()
        con.close()

def test_active_caller_transactions_rejected_and_preserved(monkeypatch):
    monkeypatch.setattr(pt.time, "time", lambda: NOW_MS / 1000)
    con = duckdb.connect(":memory:")
    con.execute(S.SCHEMA)
    for i in range(5):
        _insert_paper_fixture(con, f"opening{i}", NOW_MS-1000, 5, 100, 0)
    c1, c2 = con.cursor(), con.cursor()
    try:
        c1.execute("BEGIN TRANSACTION")
        c2.execute("BEGIN TRANSACTION")
        _insert_paper_fixture(c1, "caller_one_pending", NOW_MS, 1, 10, 0)
        _insert_paper_fixture(c2, "caller_two_pending", NOW_MS, 1, 10, 0)
        result1 = pt.submit("BTCUSDT", "BUY", 4, 100, con=c1, source_ts_ms=NOW_MS)
        result2 = pt.submit("BTCUSDT", "BUY", 4, 100, con=c2, source_ts_ms=NOW_MS)
        assert [result1["status"], result2["status"]] == ["REJECTED", "REJECTED"]
        assert c1.execute("SELECT count(*) FROM paper_orders WHERE id='caller_one_pending'").fetchone()[0] == 1
        assert c2.execute("SELECT count(*) FROM paper_orders WHERE id='caller_two_pending'").fetchone()[0] == 1
        c1.execute("COMMIT")
        c2.execute("COMMIT")
        assert con.execute("SELECT count(*) FROM paper_orders").fetchone()[0] == 7
        assert con.execute("SELECT sum(qty*price) FROM paper_orders").fetchone()[0] == 2520
    finally:
        c1.close()
        c2.close()
        con.close()


def test_rejected_own_transaction_leaves_autocommit_usable(monkeypatch):
    monkeypatch.setattr(pt.time, "time", lambda: NOW_MS / 1000)
    con = duckdb.connect(":memory:")
    try:
        con.execute(S.SCHEMA)
        for i in range(6):
            _insert_paper_fixture(con, f"opening{i}", NOW_MS-1000, 5, 100, 0)
        rejected = pt.submit("BTCUSDT", "BUY", 1, 100, con=con, source_ts_ms=NOW_MS)
        assert rejected["status"] == "REJECTED"
        # Rejection must close only submit's own transaction.
        a = con.execute("SELECT current_transaction_id()").fetchone()[0]
        b = con.execute("SELECT current_transaction_id()").fetchone()[0]
        assert a != b
        assert con.execute("SELECT count(*) FROM paper_orders").fetchone()[0] == 6
    finally:
        con.close()

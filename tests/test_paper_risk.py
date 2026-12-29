import importlib
from pathlib import Path

import duckdb
import pytest

from desk import config as C
from desk import storage as S

rm = importlib.import_module("desk.components.07_risk_manager")
pt = importlib.import_module("desk.components.08_paper_trader")


def test_risk_limits_fail_closed():
    assert C.verify_risk_config() is True
    assert rm.check(100, 0, 0)[0] is True
    assert rm.check(501, 0, 0)[0] is False
    assert rm.check(100, 2950, 0)[0] is False
    assert rm.check(100, 0, -200)[0] is False
    assert rm.check(100, 0, 0, data_age_sec=999)[0] is False
    assert rm.check(100, 0, 0, price_ok=False)[0] is False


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
    r1 = pt.submit("BTCUSDT", "BUY", 0.002, 48000.0, con=con)
    assert r1["status"] == "FILLED_PAPER"
    assert r1["fee"] == pytest.approx(0.002 * 48000.0 * C.TAKER)
    r2 = pt.submit("BTCUSDT", "BUY", 1.0, 48000.0, con=con)  # 48k > 500
    assert r2["status"] == "REJECTED"
    assert con.execute("SELECT count(*) FROM paper_orders").fetchone()[0] == 1
    con.close()

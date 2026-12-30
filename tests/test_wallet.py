import duckdb
import pytest

from desk import config as C
from desk import storage as S
from desk import paper_wallet as W


def _con():
    c = duckdb.connect(":memory:")
    c.execute(S.SCHEMA)
    return c


def test_init_100_and_idempotent():
    c = _con()
    s1 = W.init(con=c)
    s2 = W.init(con=c)
    assert (
        s1["starting_cash"] == 100.0 and s1["cash"] == 100.0 and s1["equity"] == 100.0
    )
    assert s2["cash"] == 100.0
    c.close()


def test_buy_sell_fee_and_realized_pnl():
    c = _con()
    W.init(con=c)
    px = {"BTCUSDT": 50000.0}
    b = W.buy("BTCUSDT", 0.001, prices=px, con=c)
    assert b["status"] == "FILLED_PAPER"
    assert b["notional"] == pytest.approx(50.0)
    assert b["fee"] == pytest.approx(50.0 * C.TAKER)
    assert b["cash_after"] == pytest.approx(100.0 - 50.0 - 0.025)
    s = W.snapshot(prices={"BTCUSDT": 51000.0}, con=c)
    assert s["equity"] == pytest.approx(100.0 - 0.025 + 1.0)
    assert s["total_pnl"] == pytest.approx(0.975)
    r = W.sell("BTCUSDT", 0.001, prices={"BTCUSDT": 51000.0}, con=c)
    assert r["status"] == "FILLED_PAPER"
    assert r["realized_pnl"] == pytest.approx(1.0 - 51.0 * C.TAKER)
    assert W.snapshot(prices=px, con=c)["positions"] == []
    c.close()


def test_cash_guard_and_no_leverage():
    c = _con()
    W.init(con=c)
    px = {"BTCUSDT": 50000.0}
    r = W.buy("BTCUSDT", 0.01, prices=px, con=c)  # $500 > $100 kasa
    assert r["status"] == "REJECTED"
    assert W.snapshot(prices=px, con=c)["cash"] == 100.0
    c.close()


def test_no_private_api_in_wallet():
    import ast
    from pathlib import Path

    tree = ast.parse(Path(W.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in (
            "apiKey",
            "secret",
            "create_order",
        ):
            pytest.fail(f"forbidden attribute {node.attr}")

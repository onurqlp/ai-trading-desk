import ast
import duckdb
from pathlib import Path
import pytest

from desk import paper_strategy as PS
from desk import paper_wallet as W
from desk import storage as S


def _con():
    c = duckdb.connect(":memory:")
    c.execute(S.SCHEMA)
    return c


def _synthetic_klines(prices):
    # Sentetik test fixture'i: gerçek piyasa verisi değildir.
    return [[0, p, p, p, p, 1] for p in prices]


def test_ema_crossover_signals():
    rising = [100 + i * 0.5 for i in range(40)]
    falling = [120 - i * 0.5 for i in range(40)]
    assert PS.signal_from_klines(_synthetic_klines(rising)) == "BUY"
    assert PS.signal_from_klines(_synthetic_klines(falling)) == "SELL"
    assert PS.signal_from_klines(_synthetic_klines([100] * 40)) == "HOLD"
    assert PS.signal_from_klines([]) is None


def test_strategy_no_leverage_and_cash_guard():
    c = _con()
    W.init(con=c)
    prices = {"BTCUSDT": 50000.0}
    rising = _synthetic_klines([49000 + i * 2 for i in range(40)])
    r = PS.run_once(prices=prices, klines=rising, con=c)
    assert r["order"]["status"] == "FILLED_PAPER"
    snap = W.snapshot(prices=prices, con=c)
    assert snap["cash"] >= 0
    assert snap["market_value"] <= 100.0 * PS.MAX_ALLOC + 1e-6
    assert snap["equity"] <= 100.0  # komisyon nedeniyle <= başlangıç
    falling = _synthetic_klines([51000 - i * 2 for i in range(40)])
    r2 = PS.run_once(prices=prices, klines=falling, con=c)
    assert r2["order"]["status"] == "FILLED_PAPER"
    assert W.snapshot(prices=prices, con=c)["positions"] == []
    c.close()


def test_strategy_no_private_api():
    tree = ast.parse(Path(PS.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in (
            "apiKey",
            "secret",
            "create_order",
        ):
            pytest.fail(f"forbidden attribute {node.attr}")

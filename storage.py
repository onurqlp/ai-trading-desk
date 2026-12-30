"""DuckDB veri deposu: tum ham veri, anomaliler, deneyler ve paper kayitlari.

Kullanim:
    python -m desk.storage --backfill     # mevcut 2026 CSV'den BTC 8s mum + funding yukle
    python -m desk.storage --stats        # tablo satir sayilari
"""

import argparse
import csv
import datetime as dt
import json
from pathlib import Path

import duckdb

from . import config as C

SCHEMA = """
CREATE TABLE IF NOT EXISTS candles (
  symbol VARCHAR NOT NULL, interval VARCHAR NOT NULL, ts_ms BIGINT NOT NULL,
  open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume DOUBLE,
  PRIMARY KEY (symbol, interval, ts_ms)
);
CREATE TABLE IF NOT EXISTS funding (
  symbol VARCHAR NOT NULL, ts_ms BIGINT NOT NULL, rate DOUBLE NOT NULL,
  mark_price DOUBLE, index_price DOUBLE, rate_type VARCHAR,
  PRIMARY KEY (symbol, ts_ms)
);
CREATE TABLE IF NOT EXISTS premium_index (
  symbol VARCHAR NOT NULL, ts_ms BIGINT NOT NULL, mark_price DOUBLE,
  index_price DOUBLE, last_funding_rate DOUBLE, next_funding_time BIGINT,
  PRIMARY KEY (symbol, ts_ms)
);
CREATE TABLE IF NOT EXISTS anomalies (
  ts_ms BIGINT NOT NULL, symbol VARCHAR NOT NULL, kind VARCHAR NOT NULL,
  value DOUBLE, threshold DOUBLE, note VARCHAR,
  PRIMARY KEY (ts_ms, symbol, kind)
);
CREATE TABLE IF NOT EXISTS hypotheses (
  id VARCHAR PRIMARY KEY, created_utc VARCHAR, prompt_version VARCHAR,
  seed INTEGER, spec_json VARCHAR
);
CREATE TABLE IF NOT EXISTS experiments (
  id VARCHAR PRIMARY KEY, hypothesis_id VARCHAR, created_utc VARCHAR,
  data_from VARCHAR, data_to VARCHAR, n_obs INTEGER,
  metrics_json VARCHAR, verdict VARCHAR, n_trials_context INTEGER
);
CREATE TABLE IF NOT EXISTS signals (
  ts_ms BIGINT, symbol VARCHAR, experiment_id VARCHAR, direction VARCHAR,
  confidence DOUBLE, PRIMARY KEY (ts_ms, symbol, experiment_id)
);
CREATE TABLE IF NOT EXISTS paper_orders (
  id VARCHAR PRIMARY KEY, ts_ms BIGINT, symbol VARCHAR, side VARCHAR,
  qty DOUBLE, price DOUBLE, fee DOUBLE, status VARCHAR, pnl DOUBLE, note VARCHAR
);
CREATE TABLE IF NOT EXISTS reports (
  id VARCHAR PRIMARY KEY, created_tr VARCHAR, content_md VARCHAR
);
CREATE TABLE IF NOT EXISTS state (
  key VARCHAR PRIMARY KEY, value_json VARCHAR, updated_tr VARCHAR
);
CREATE TABLE IF NOT EXISTS paper_wallet (
  id VARCHAR PRIMARY KEY, base_currency VARCHAR, starting_cash DOUBLE,
  cash DOUBLE, created_tr VARCHAR
);
CREATE TABLE IF NOT EXISTS paper_positions (
  symbol VARCHAR PRIMARY KEY, qty DOUBLE, avg_price DOUBLE, opened_tr VARCHAR
);
CREATE TABLE IF NOT EXISTS paper_trades (
  id VARCHAR PRIMARY KEY, ts_ms BIGINT, symbol VARCHAR, side VARCHAR,
  qty DOUBLE, price DOUBLE, fee DOUBLE, cash_after DOUBLE,
  realized_pnl DOUBLE, note VARCHAR
);
"""


def connect():
    C.DATA.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(C.DB))
    con.execute(SCHEMA)
    return con


def backfill_2026(con=None):
    """Mevcut empirical_study.py cikti CSV'sinden 524 x 8s BTC verisini yukle."""
    own = con is None
    con = con or connect()
    src = C.PARENT / "binance_btcusdt_2026_8h.csv"
    if not src.exists():
        raise FileNotFoundError(src)
    rows = []
    with src.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            ts = int(
                dt.datetime.strptime(r["utc"], "%Y-%m-%d %H:%M")
                .replace(tzinfo=dt.timezone.utc)
                .timestamp()
                * 1000
            )
            rows.append((ts, r))
    con.execute("DELETE FROM candles WHERE symbol='BTCUSDT' AND interval='8h'")
    con.execute("DELETE FROM funding WHERE symbol='BTCUSDT'")
    con.executemany(
        "INSERT INTO candles VALUES ('BTCUSDT','8h',?,?,?,?,?,?)",
        [
            (
                ts,
                float(r["open"]),
                float(r["high"]),
                float(r["low"]),
                float(r["close"]),
                None,
            )
            for ts, r in rows
        ],
    )
    con.executemany(
        "INSERT INTO funding VALUES ('BTCUSDT',?,?,NULL,NULL,'Regular')",
        [(ts, float(r["funding_rate"])) for ts, r in rows],
    )
    if own:
        con.close()
    return len(rows)


def backfill_complete_csv(con=None):
    """Onayli eksiksiz 2026 8s kaynagini DuckDB'ye append-only yukle (hash sabitli)."""
    import hashlib

    own = con is None
    con = con or connect()
    p = C.RESEARCH_CSV
    if (
        not p.exists()
        or hashlib.sha256(p.read_bytes()).hexdigest() != C.RESEARCH_CSV_SHA256
    ):
        raise ValueError("activated research CSV hash mismatch")
    nc = nf = 0
    with p.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            ts = int(
                dt.datetime.strptime(r["utc"], "%Y-%m-%d %H:%M")
                .replace(tzinfo=dt.timezone.utc)
                .timestamp()
                * 1000
            )
            o, h, l, c = (
                float(r["open"]),
                float(r["high"]),
                float(r["low"]),
                float(r["close"]),
            )
            vol = float(r["volume"]) if r.get("volume") else None
            fr = float(r["funding_rate"])
            nc += con.execute(
                "INSERT INTO candles VALUES ('BTCUSDT','8h',?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (ts, o, h, l, c, vol),
            ).rowcount
            nf += con.execute(
                "INSERT INTO funding VALUES ('BTCUSDT',?,?,NULL,NULL,'Regular') ON CONFLICT DO NOTHING",
                (ts, fr),
            ).rowcount
    if own:
        con.close()
    return {"candles_added": nc, "funding_added": nf}


def stats(con=None):
    own = con is None
    con = con or connect()
    out = {}
    for (t,) in con.execute("SHOW TABLES").fetchall():
        out[t] = con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]
    if own:
        con.close()
    return out


def set_state(key, value, updated_tr=None):
    with connect() as con:
        con.execute(
            "INSERT INTO state VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_tr=excluded.updated_tr",
            (key, json.dumps(value, ensure_ascii=False), updated_tr or _now_tr()),
        )


def _now_tr():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=3))).strftime(
        "%Y-%m-%d %H:%M:%S TR"
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", action="store_true")
    ap.add_argument("--backfill-complete", action="store_true")
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args()
    if a.backfill:
        n = backfill_2026()
        print(f"BACKFILL_OK rows={n}")
    if a.backfill_complete:
        print("BACKFILL_COMPLETE_OK", json.dumps(backfill_complete_csv()))
    if a.stats or a.backfill or a.backfill_complete:
        print(json.dumps(stats(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

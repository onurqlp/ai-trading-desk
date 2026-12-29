"""Bilesen 04 — Makine okunabilir hipotez ureteci (deterministik sablon kutuphanesi).

Kullanim:
    python -m desk.components.04_hypothesis_gen --generate
    python -m desk.components.04_hypothesis_gen --generate --seed 2026 --max-n 5

Nasil dogrulanir:
    generate(seed=2026, max_n=5) ayni seed ile birebir ayni spec uretir;
    her satirda id, created_utc, prompt_version, seed ve spec_json bulunur;
    spec_json {name, rationale, universe, timeframe, entry_rule, exit_rule,
    holding_bars, direction, cost_model, data_split} alanlarini tasir;
    save() DuckDB hypotheses tablosuna yazar (ayni id tekrar yazilmaz);
    hicbir performans rakami, getiri, Sharpe veya uydurulmus sonuc icermez.
"""

import argparse
import datetime as dt
import hashlib
import json
import random
import sys

from .. import config as C
from .. import storage as S

PROMPT_VERSION = "desk-hyp-v1"

COST_MODEL = {
    "taker_fee": C.TAKER,
    "maker_fee": C.MAKER,
    "slippage_per_side": C.SLIPPAGE,
    "round_trip_bps": C.ROUND_TRIP_COST * 10000,
    "funding": "settled_8h_from_funding_table",
    "lookahead": "bar_close_confirmation_only",
    "paper_only": True,
}

DATA_SPLIT = {
    "train": "2026-01-01/2026-04-30",
    "validation": "2026-05-01/2026-07-31",
    "test": "2026-08-01/2026-12-31",
    "out_of_sample": True,
    "walk_forward": True,
    "multiple_testing_control": "holm_bonferroni_in_06_validator",
}


def _spec(
    name,
    rationale,
    universe,
    timeframe,
    direction,
    entry_rule,
    exit_rule,
    holding_bars,
    tags,
):
    """Tek bir test edilebilir hipotez spesifikasyonu olusturur (sonuc icermez)."""
    return {
        "name": name,
        "rationale": rationale,
        "universe": universe,
        "timeframe": timeframe,
        "entry_rule": entry_rule,
        "exit_rule": exit_rule,
        "holding_bars": holding_bars,
        "direction": direction,
        "cost_model": dict(COST_MODEL),
        "data_split": dict(DATA_SPLIT),
        "tags": list(tags),
    }


TEMPLATES = (
    {
        "key": "funding_extreme_reversion",
        "grids": {
            "funding_z": (2.0, 2.5, 3.0),
            "holding_bars": (6, 12, 18),
        },
        "build": lambda p: _spec(
            name="funding_extreme_reversion",
            rationale=(
                "Asiri pozitif 8s funding, kalabalik long pozisyon ve asiri kaldıraç gostergesidir; "
                "funding normale donerken fiyat baskisi azalabilir. Yalnizca test edilebilir "
                "bir mekanizma hipotezidir, performans iddiasi icermez."
            ),
            universe=list(C.ADL_CORE),
            timeframe="8h",
            direction="short",
            entry_rule={
                "metric": "funding_rate_8h_zscore",
                "window_bars": 30,
                "condition": "z >= funding_z and close > open",
                "funding_z": p["funding_z"],
                "confirm": "bar_close",
            },
            exit_rule={
                "condition": "funding_z <= 0.5 or stop_hit or holding_bars_reached",
                "stop_atr_mult": 1.5,
                "time_stop_bars": p["holding_bars"],
            },
            holding_bars=p["holding_bars"],
            tags=("funding", "crowding", "mean_reversion"),
        ),
    },
    {
        "key": "volume_zscore_continuation",
        "grids": {
            "volume_z": (2.0, 2.5, 3.0),
            "holding_bars": (4, 6, 8),
        },
        "build": lambda p: _spec(
            name="volume_zscore_continuation",
            rationale=(
                "Ortalamanin cok ustundeki 8s hacim, yonlu akisin katilimini gosterebilir; "
                "mum yonuyle teyit edilen hacim sikisi sonrasi momentum devam edebilir."
            ),
            universe=list(C.SYMBOLS),
            timeframe="8h",
            direction="long",
            entry_rule={
                "metric": "volume_zscore",
                "window_bars": 30,
                "condition": "z >= volume_z and close > open and close > high*0.98",
                "volume_z": p["volume_z"],
                "confirm": "bar_close",
            },
            exit_rule={
                "condition": "volume_z <= 0.0 or stop_hit or holding_bars_reached",
                "stop_atr_mult": 1.5,
                "time_stop_bars": p["holding_bars"],
            },
            holding_bars=p["holding_bars"],
            tags=("volume", "momentum", "continuation"),
        ),
    },
    {
        "key": "wick_liquidation_reclaim",
        "grids": {
            "wick_atr": (1.5, 2.0, 2.5),
            "holding_bars": (6, 8, 12),
        },
        "build": lambda p: _spec(
            name="wick_liquidation_reclaim",
            rationale=(
                "Uzun alt fitil, zorunlu likidasyon/stop birikimini isaret edebilir; "
                "kapanisin araligin ust yarisini geri almasi likidite emilimini teyit eder."
            ),
            universe=list(C.SYMBOLS),
            timeframe="8h",
            direction="long",
            entry_rule={
                "metric": "lower_wick_atr_ratio",
                "condition": "(min(open, close) - low) / atr >= wick_atr and close > low + 0.5*(high - low)",
                "wick_atr": p["wick_atr"],
                "atr_window_bars": 14,
                "confirm": "bar_close",
            },
            exit_rule={
                "condition": "close < low_of_entry_bar or stop_hit or holding_bars_reached",
                "stop_atr_mult": 1.0,
                "time_stop_bars": p["holding_bars"],
            },
            holding_bars=p["holding_bars"],
            tags=("wick", "liquidation", "reclaim"),
        ),
    },
    {
        "key": "cross_exchange_spread_reversion",
        "grids": {
            "spread_z": (2.0, 2.5, 3.0),
            "holding_bars": (4, 8, 12),
        },
        "build": lambda p: _spec(
            name="cross_exchange_spread_reversion",
            rationale=(
                "Binance/OKX/Bybit arasindaki mark-premium veya funding farki "
                "normalden acildiginda borsalar arasi fiyat yakinsamasi beklenebilir; "
                "pahali borsada kisa, ucuz borsada hedge long yapisi test edilir."
            ),
            universe=list(C.ADL_CORE),
            timeframe="8h",
            direction="short",
            entry_rule={
                "metric": "cross_exchange_premium_spread_zscore",
                "venues": ("Binance", "OKX", "Bybit"),
                "window_bars": 30,
                "condition": "spread_z >= threshold; short_rich_venue + long_cheap_venue",
                "spread_z": p["spread_z"],
                "hedge": "delta_neutral_cross_venue",
                "confirm": "bar_close",
            },
            exit_rule={
                "condition": "abs(spread_z) <= 0.5 or stop_hit or holding_bars_reached",
                "stop_atr_mult": 1.5,
                "time_stop_bars": p["holding_bars"],
            },
            holding_bars=p["holding_bars"],
            tags=("cross_exchange", "spread", "market_neutral"),
        ),
    },
    {
        "key": "post_drop_recovery_event_study",
        "grids": {
            "drop_pct": (5.0, 7.0, 10.0),
            "holding_bars": (8, 12, 16),
        },
        "build": lambda p: _spec(
            name="post_drop_recovery_event_study",
            rationale=(
                "Makale'deki olay calismasina benzer sekilde, keskin 8s dusus sonrasi "
                "ileri fiyat davranisi incelenir; yalnizca dusus olayi ve teyit mumu "
                "tanimlanir, sonuc/iddea onceden varsayilmaz."
            ),
            universe=list(C.ADL_CORE),
            timeframe="8h",
            direction="long",
            entry_rule={
                "metric": "bar_return_pct",
                "event": "ret <= -drop_pct on bar t",
                "trigger": "bar t+1 close > high of bar t",
                "drop_pct": p["drop_pct"],
                "event_study": True,
                "confirm": "bar_close",
            },
            exit_rule={
                "condition": "stop_hit or holding_bars_reached",
                "stop_atr_mult": 1.5,
                "time_stop_bars": p["holding_bars"],
            },
            holding_bars=p["holding_bars"],
            tags=("event_study", "post_drop", "recovery"),
        ),
    },
)


def _make_id(seed, spec):
    payload = (
        f"{PROMPT_VERSION}|{seed}|{spec['name']}|{json.dumps(spec, sort_keys=True)}"
    )
    return "hyp_" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def generate(seed=2026, max_n=5):
    """Seed'den deterministik hipotez listesi uretir; ag/performans verisi kullanmaz."""
    seed = int(seed)
    max_n = max(0, min(int(max_n), len(TEMPLATES)))
    rng = random.Random(seed)
    order = list(TEMPLATES)
    rng.shuffle(order)
    created_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    for tpl in order[:max_n]:
        params = {k: rng.choice(grid) for k, grid in tpl["grids"].items()}
        spec = tpl["build"](params)
        rows.append(
            {
                "id": _make_id(seed, spec),
                "created_utc": created_utc,
                "prompt_version": PROMPT_VERSION,
                "seed": seed,
                "spec_json": json.dumps(spec, ensure_ascii=False, sort_keys=True),
            }
        )
    return rows


def save(con=None, seed=2026, max_n=5):
    """Uretilen hipotezleri DuckDB hypotheses tablosuna ekler; uretilen id'leri dondurur."""
    own = con is None
    con = con or S.connect()
    rows = generate(seed=seed, max_n=max_n)
    con.executemany(
        "INSERT INTO hypotheses VALUES (?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
        [
            (r["id"], r["created_utc"], r["prompt_version"], r["seed"], r["spec_json"])
            for r in rows
        ],
    )
    if own:
        con.close()
    return [r["id"] for r in rows]


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="Deterministic hypothesis generator")
    ap.add_argument("--generate", action="store_true")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--max-n", type=int, default=5)
    a = ap.parse_args()
    ids = save(seed=a.seed, max_n=a.max_n)
    rows = generate(seed=a.seed, max_n=a.max_n)
    print(
        json.dumps(
            {
                "saved_ids": ids,
                "prompt_version": PROMPT_VERSION,
                "seed": a.seed,
                "generated": len(rows),
                "hypotheses": [json.loads(r["spec_json"]) for r in rows],
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()

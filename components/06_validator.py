"""Bilesen 06 — Bagimsiz/skeptik strateji dogrulama kapisi.

Bir strateji ancak tum kontrollerden gecerse ACCEPT olur; asagidakilerden biri
bile FAIL ise REJECT. Hicbir performans rakami uydurulmaz.

SKEPTICAL_PROMPT (makaledeki 'skeptik kantitatif arastirmaci' rolune karsilik):
  "Find weaknesses: data leakage, overfitting, unrealistic execution, missing
   fees, parameter sensitivity, sample size. Review total experiments. Attempt
   to reproduce every result. Report all inconsistencies."
"""

import argparse
import json
import math

from .. import config as C
from .. import storage as S

MIN_TRADES = 30
MAX_OOS_DECAY = 0.30  # OOS/IS orani alt siniri
ALPHA = 0.05  # Bonferroni sonrasi anlamlilik


def _norm_sf(z):
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def _finite_number(value):
    """Only real finite int/float metrics; bool is not a numeric proof."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _count(value, minimum):
    return isinstance(value, int) and _finite_number(value) and value >= minimum


def _positive(value):
    return _finite_number(value) and value > 0


def _stress_pass(metrics):
    """An observed stress run, not just a bare profit claim."""
    return (
        isinstance(metrics, dict)
        and _count(metrics.get("n_trades"), 1)
        and _positive(metrics.get("avg_net"))
        and ("sd_net" not in metrics or (
            _finite_number(metrics["sd_net"]) and metrics["sd_net"] >= 0
        ))
    )


def validate(
    ins, oos, n_trials_context=1, fee_2x=None, param_grid=None, min_trades=MIN_TRADES
):
    """ACCEPT only with a complete, finite set of positive evidence."""
    reasons = []
    is_metrics = ins if isinstance(ins, dict) else {}
    os_metrics = oos if isinstance(oos, dict) else {}
    is_n, n = is_metrics.get("n_trades"), os_metrics.get("n_trades")
    is_avg, avg = is_metrics.get("avg_net"), os_metrics.get("avg_net")
    is_sd, sd = is_metrics.get("sd_net"), os_metrics.get("sd_net")
    threshold_ok = _count(min_trades, 2)
    trials_ok = _count(n_trials_context, 1)
    is_sample = _count(is_n, 2)
    os_sample = _count(n, 2)
    min_ok = threshold_ok and os_sample and n >= min_trades
    is_positive = _positive(is_avg)
    os_positive = _positive(avg)
    variance_ok = _positive(is_sd) and _positive(sd)

    if not is_sample:
        reasons.append("in-sample örneklem eksik veya geçersiz")
    if not min_ok:
        reasons.append("yetersiz veya geçersiz out-of-sample örneklem/eşik")
    if not is_positive:
        reasons.append("in-sample net getiri eksik, geçersiz veya <= 0")
    if not os_positive:
        reasons.append("out-of-sample net getiri eksik, geçersiz veya <= 0")
    if not variance_ok:
        reasons.append("IS/OOS varyans eksik veya geçersiz")
    if not trials_ok:
        reasons.append("çoklu-test deneme sayısı eksik veya geçersiz")

    ratio = None
    ratio_ok = False
    if is_positive and os_positive:
        candidate = avg / is_avg
        if _finite_number(candidate):
            ratio = candidate
            ratio_ok = ratio >= MAX_OOS_DECAY
    if not ratio_ok:
        reasons.append("OOS/IS çöküşü veya oran doğrulanamadı")

    # Bonferroni, tek yanlı z. Eksik/taşan hesapta anlamlılık iddiası yok.
    z = 0.0
    p_raw = p_adj = 1.0
    multiple_ok = False
    if os_sample and os_positive and _positive(sd) and trials_ok:
        denominator = sd / math.sqrt(n)
        candidate = avg / denominator if denominator > 0 else None
        if _finite_number(candidate):
            z = candidate
            p_raw = _norm_sf(z)
            p_adj = min(1.0, p_raw * n_trials_context)
            multiple_ok = p_adj < ALPHA
    if not multiple_ok:
        reasons.append(f"çoklu-test sonrası anlamsız veya kanıt eksik: p_adj={p_adj:.3f}")

    fee_ok = _stress_pass(fee_2x)
    if not fee_ok:
        reasons.append("2x maliyet: örneklem/net getiri kanıtı eksik, geçersiz veya <= 0")
    grid_ok = bool(isinstance(param_grid, dict) and param_grid
                   and all(_stress_pass(v) for v in param_grid.values()))
    if not grid_ok:
        reasons.append("parametre hassasiyeti FAIL: stres kanıtı eksik veya geçersiz")

    return {
        "verdict": "ACCEPT" if not reasons else "REJECT",
        "reasons": reasons,
        "oos_to_is": ratio,
        "z": z,
        "p_raw": p_raw,
        "p_adj": p_adj,
        "n_trials_context": n_trials_context if trials_ok else None,
        "checks": {
            "min_trades": min_ok,
            "is_sample": is_sample,
            "is_positive": is_positive,
            "oos_positive": os_positive,
            "variance": variance_ok,
            "trials_valid": trials_ok,
            "oos_not_collapsed": ratio_ok,
            "multiple_testing": multiple_ok,
            "cost_2x": fee_ok,
            "param_sensitivity": grid_ok,
        },
    }


def record(
    experiment_id,
    hypothesis_id,
    data_from,
    data_to,
    n_obs,
    ins,
    oos,
    verdict_obj,
    con=None,
):
    own = con is None
    con = con or S.connect()
    import datetime as dt

    con.execute(
        "INSERT INTO experiments VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
        "metrics_json=excluded.metrics_json, verdict=excluded.verdict",
        (
            experiment_id,
            hypothesis_id,
            dt.datetime.now(dt.timezone.utc).isoformat(),
            data_from,
            data_to,
            n_obs,
            json.dumps(
                {"in_sample": ins, "out_of_sample": oos, "validation": verdict_obj},
                ensure_ascii=False,
            ),
            verdict_obj["verdict"],
            verdict_obj["n_trials_context"],
        ),
    )
    if own:
        con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        dummy = {"n_trades": 10, "avg_net": 0.02, "sharpe": 1.0, "sd_net": 0.02}
        r = validate(dummy, dummy, n_trials_context=100)
        print(json.dumps(r, indent=2, ensure_ascii=False))
        assert r["verdict"] == "REJECT"


if __name__ == "__main__":
    main()

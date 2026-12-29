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


def validate(
    ins, oos, n_trials_context=1, fee_2x=None, param_grid=None, min_trades=MIN_TRADES
):
    reasons = []
    n = oos.get("n_trades", 0)
    if n < min_trades:
        reasons.append(f"yetersiz örneklem: {n} < {min_trades}")
    if oos.get("avg_net", 0) <= 0:
        reasons.append("out-of-sample net getiri <= 0")
    ratio = None
    if ins.get("avg_net", 0) > 0:
        ratio = oos["avg_net"] / ins["avg_net"]
        if ratio < MAX_OOS_DECAY:
            reasons.append(f"OOS/IS çöküşü: {ratio:.2f} < {MAX_OOS_DECAY}")
    # Çoklu test duzeltmesi (Bonferroni, tek yanli z)
    z = p_raw = p_adj = 0.0
    if n >= 2 and oos.get("avg_net", 0) > 0:
        # event_study metrics 'sd_net' alanini dondurur; yoksa muhafazakar red.
        sd = oos.get("sd_net")
        if sd and sd > 0:
            z = oos["avg_net"] / (sd / math.sqrt(n))
            p_raw = _norm_sf(z)
            p_adj = min(1.0, p_raw * max(1, n_trials_context))
            if p_adj >= ALPHA:
                reasons.append(
                    f"çoklu-test sonrası anlamsız: p_adj={p_adj:.3f} >= {ALPHA}"
                )
        else:
            reasons.append("varyans bilinmiyor; istatistiksel anlamlılık doğrulanamadı")
    if fee_2x is not None and fee_2x.get("avg_net", 0) <= 0:
        reasons.append("2x maliyette kâr edemiyor")
    if param_grid is not None:
        bad = [k for k, v in param_grid.items() if v.get("avg_net", 0) <= 0]
        if bad:
            reasons.append("parametre hassasiyeti FAIL: " + ", ".join(map(str, bad)))
    return {
        "verdict": "ACCEPT" if not reasons else "REJECT",
        "reasons": reasons,
        "oos_to_is": ratio,
        "z": z,
        "p_raw": p_raw,
        "p_adj": p_adj,
        "n_trials_context": n_trials_context,
        "checks": {
            "min_trades": n >= min_trades,
            "oos_positive": oos.get("avg_net", 0) > 0,
            "oos_not_collapsed": ratio is None or ratio >= MAX_OOS_DECAY,
            "multiple_testing": not any("çoklu-test" in r for r in reasons),
            "cost_2x": fee_2x is None or fee_2x.get("avg_net", 0) > 0,
            "param_sensitivity": param_grid is None
            or not any(v.get("avg_net", 0) <= 0 for v in param_grid.values()),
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

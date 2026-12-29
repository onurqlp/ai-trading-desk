"""Fail-closed validator gates; no storage, network or real orders."""
import importlib
import math

import pytest

va = importlib.import_module("desk.components.06_validator")


def robust():
    ins = {"n_trades": 120, "avg_net": 0.010, "sd_net": 0.02}
    oos = {"n_trades": 80, "avg_net": 0.008, "sd_net": 0.02}
    fee = dict(oos, avg_net=0.006)
    grid = {"3": dict(oos, avg_net=0.006), "4": oos.copy(),
            "5": dict(oos, avg_net=0.007)}
    return dict(ins=ins, oos=oos, n_trials_context=5, fee_2x=fee,
                param_grid=grid)


def check_reject(args):
    got = va.validate(**args)
    assert got["verdict"] == "REJECT", got
    assert got["reasons"]
    assert not all(got["checks"].values()), got
    assert math.isfinite(got["p_adj"]) and 0 <= got["p_adj"] <= 1
    return got


def test_robust_original_gates_still_accept():
    got = va.validate(**robust())
    assert got["verdict"] == "ACCEPT", got
    assert all(got["checks"].values())
    assert got["oos_to_is"] == pytest.approx(0.8)
    assert 0 <= got["p_adj"] < va.ALPHA


@pytest.mark.parametrize("side", ["ins", "oos"])
@pytest.mark.parametrize("bad", [0, -0.01, float("nan"), float("inf"), True, "0.01", None])
def test_rejects_invalid_or_nonpositive_avg_net(side, bad):
    args = robust()
    args[side]["avg_net"] = bad
    check_reject(args)


@pytest.mark.parametrize("side", ["ins", "oos"])
@pytest.mark.parametrize("bad", [None, [], "metrics"])
def test_rejects_nonmapping_metrics(side, bad):
    args = robust()
    args[side] = bad
    check_reject(args)


@pytest.mark.parametrize("side", ["ins", "oos"])
@pytest.mark.parametrize("bad", [0, 1, -1, True, 80.0, float("nan"), "80", None])
def test_rejects_invalid_sample_count(side, bad):
    args = robust()
    args[side]["n_trades"] = bad
    check_reject(args)


@pytest.mark.parametrize("side", ["ins", "oos"])
@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf"), True, "0.02", None])
def test_rejects_invalid_variance(side, bad):
    args = robust()
    args[side]["sd_net"] = bad
    check_reject(args)


@pytest.mark.parametrize("bad", [None, {}, [], "proof", {"avg_net": 0.006}, {"n_trades": 0, "avg_net": 0.006},
    {"n_trades": 80, "avg_net": float("nan")}, {"n_trades": 80, "avg_net": float("inf")},
    {"n_trades": 80, "avg_net": True}, {"n_trades": 80, "avg_net": -0.001}])
def test_requires_actual_positive_double_fee_stress(bad):
    args = robust()
    args["fee_2x"] = bad
    got = check_reject(args)
    assert not got["checks"]["cost_2x"]


@pytest.mark.parametrize("bad", [None, {}, [], "proof", {"a": None}, {"a": {"avg_net": 0.006}},
    {"a": {"n_trades": 0, "avg_net": 0.006}}, {"a": {"n_trades": 80, "avg_net": float("nan")}},
    {"a": {"n_trades": 80, "avg_net": True}}, {"a": {"n_trades": 80, "avg_net": 0.0}}])
def test_requires_nonempty_positive_param_stress(bad):
    args = robust()
    args["param_grid"] = bad
    got = check_reject(args)
    assert not got["checks"]["param_sensitivity"]


@pytest.mark.parametrize("bad", [0, -1, True, 5.5, "5", None, float("nan"), float("inf"), 10**400])
def test_rejects_invalid_trial_count(bad):
    args = robust()
    args["n_trials_context"] = bad
    check_reject(args)


@pytest.mark.parametrize("bad", [0, 1, -1, True, float("nan"), "30", None])
def test_rejects_invalid_min_trade_threshold(bad):
    args = robust()
    args["min_trades"] = bad
    check_reject(args)

"""Lead-lag Stage C (plan, Stage C): synthetic events only."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from semiedge.research import leadlag_stage_c as sc

D, M = 100, 390


def test_events_need_a_quiet_follower_and_respect_separate_cooldowns():
    zl = np.zeros((1, M))
    zf = np.zeros((1, M))
    ok = np.ones((1, M), dtype=bool)
    zl[0, [10, 20, 45, 50]] = [3.5, 3.2, 3.1, -3.4]
    zf[0, 45] = 1.5  # the follower already moved: not an event
    events = sc.find_events(zl, zf, ok)
    assert [(e.t, e.sign) for e in events] == [(10, 1), (50, -1)]  # 20 is inside the cooldown


def test_gross_return_uses_the_t_plus_two_open_and_refuses_missing_bars():
    lo = np.log(np.full((1, M), 100.0))
    lo[0, 12] = np.log(101.0)  # exit open for t=5, offset 2, h=5
    ev = sc.Event(0, 5, 1)
    assert sc.gross_bps(lo, ev, 5, 2) == pytest.approx(10_000 * np.log(1.01))
    lo[0, 7] = np.nan
    assert sc.gross_bps(lo, ev, 5, 2) is None


def test_costs_use_quotes_then_the_same_day_median_then_drop_the_day():
    lo = np.log(np.full((2, M), 100.0))
    events = [sc.Event(0, 10, 1), sc.Event(0, 50, 1), sc.Event(1, 10, 1)]
    spreads = {(0, 12): 1.0, (0, 17): 3.0, (0, 52): None, (0, 57): None}

    def half(ev, minute):
        return spreads.get((ev.day, minute))

    out = sc.net_returns(events, lo, 5, half_spread=half)
    # day 0: first event 1+3 bps + 2x5 fixed = 14; second uses the day median (2) both sides = 14
    np.testing.assert_allclose(out["net"], [-14.0, -14.0])
    assert out["dropped"]["no_quote_that_day"] == 1  # day 1 had no accepted quote
    assumed = sc.net_returns(events, lo, 5)
    np.testing.assert_allclose(assumed["net"], [-20.0] * 3)
    assert assumed["cost"] == "assumed, not measured"


def _flat(net_by_day):
    days, net = [], []
    for d, values in enumerate(net_by_day):
        days += [d] * len(values)
        net += values
    return {"days": np.array(days), "net": np.array(net, dtype=float)}


def test_gates_pass_a_broad_positive_edge_and_fail_a_few_lucky_days():
    rng = np.random.default_rng(1)
    broad = _flat([list(rng.normal(3, 10, 5)) for _ in range(D)])
    good = sc.gates(broad, broad)
    assert good["passes"], good["failed"]
    lucky = _flat([[500.0] * 5 if d < 3 else list(rng.normal(-2, 10, 5)) for d in range(D)])
    bad = sc.gates(lucky, lucky)
    assert not bad["passes"]
    assert {"C2", "C4"} <= set(bad["failed"])


def test_too_few_events_or_days_fails_c3():
    small = _flat([[10.0] * 2 for _ in range(30)])
    assert "C3" in sc.gates(small, small)["failed"]


def test_runner_refuses_while_stage_c_is_incomplete(tmp_path: Path) -> None:
    """F-423..F-426: the runner must not produce a Stage C result from the incomplete engine."""
    from semiedge.research import run_stage_c

    assert run_stage_c.INCOMPLETE
    with pytest.raises(SystemExit, match="Stage C is incomplete"):
        run_stage_c.run(tmp_path, tmp_path / "missing.json", None)

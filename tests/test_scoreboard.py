from lab import scoreboard as S
from papertrade import book

EXP = {"day_net_pct": 1.0, "day_sd_pct": 5.0}


def _days(n, r, per_day=1):
    return [("d%d" % (i // per_day), r) for i in range(n)]


def test_too_early_until_fifty_finished():
    assert S.judge(_days(49, -9.0), EXP)["verdict"] == "TOO EARLY TO JUDGE"
    assert S.judge(_days(50, -9.0), EXP)["verdict"] == "BELOW EXPECTED"


def test_against_the_backtest_range():
    assert S.judge(_days(100, 0.5), EXP)["verdict"] == "AS EXPECTED"       # range is 1 +- 0.98
    assert S.judge(_days(100, 2.5), EXP)["verdict"] == "ABOVE EXPECTED"
    assert S.judge(_days(100, 2.5, per_day=10), EXP)["verdict"] == "AS EXPECTED"     # only 10 separate bets
    assert S.judge(_days(100, 1.0), None)["verdict"] == "NO BACKTEST"


def test_half_finished_days_are_not_judged():
    done = _days(50, 1.0) + [("late", -40.0)]
    assert "live +1.00%" in S.judge(done, EXP, {"late"})["why"]
    assert S.judge(done, EXP, {d for d, _ in done})["verdict"] == "TOO EARLY TO JUDGE"


def test_every_scored_rule_has_an_expected_range():
    assert all(S.expected(k) for k in S.RULE)


def test_paper_book_carries_the_verdict():
    t = {"kind": "swing", "status": "closed", "signal_date": "2026-12-01", "entry": 100.0, "qty": 10, "net": 20.0, "gross": 25.0}
    s = book.summary([t])
    assert s["swing"]["judge"]["why"] == "1 of 50 finished trades" and "judge" not in s["all"]

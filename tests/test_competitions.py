import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date, datetime, timedelta

import numpy as np

from predictor.competitions import Extra, load_rows
from predictor.engine import update
from predictor.pool import fit_pool
from predictor.sources import event_row


def ev(status, hs, as_, goals=()):
    return {"id": "9", "date": "2026-12-01T19:00Z", "competitions": [{
        "status": {"type": {"name": status, "completed": True}},
        "competitors": [{"homeAway": "home", "team": {"id": "1", "displayName": "A"}, "score": str(hs)},
                        {"homeAway": "away", "team": {"id": "2", "displayName": "B"}, "score": str(as_)}],
        "details": [{"scoringPlay": True, "shootout": s, "team": {"id": t}, "clock": {"value": c}} for t, c, s in goals]}]}


def test_90_minutes():
    r = event_row(ev("STATUS_FINAL_AET", 1, 2, [("1", 3119.0, False), ("2", 5400.0, False), ("2", 5948.0, False)]))
    assert (r["hg"], r["ag"], r["et"]) == (1, 1, True)
    r = event_row(ev("STATUS_FINAL_PEN", 1, 1, [("1", 60.0, False), ("2", 90.0, False), ("2", 5500.0, True)]))
    assert (r["hg"], r["ag"]) == (1, 1)
    assert event_row(ev("STATUS_FINAL_PEN", 1, 1))["hg"] is None  # sem minutos: não se inventa
    assert event_row(ev("STATUS_ABANDONED", 1, 0))["hg"] is None
    assert event_row(ev("STATUS_FULL_TIME", 3, 1))["ag"] == 1


def synth():
    """Dois campeonatos: o X é muito mais forte, o que só se vê nos jogos entre os dois."""
    rng = np.random.default_rng(3)
    rows, d0 = [], datetime(2026, 1, 1)
    X, Y = [f"x{i}" for i in range(8)], [f"y{i}" for i in range(8)]
    for k in range(700):
        kind = k % 7
        pool = X if kind < 3 else Y
        h, a = rng.choice(pool, 2, replace=False) if kind else (rng.choice(X), rng.choice(Y))
        gap = 0.0 if kind else 0.6
        rows.append(dict(id=str(k), date=d0 + timedelta(hours=11 * k), comp="uefa.europa" if not kind else ("por.1" if pool is X else "gre.1"),
                         h=str(h), a=str(a), hn=str(h), an=str(a), hg=int(rng.poisson(1.4 * np.exp(gap))),
                         ag=int(rng.poisson(1.1 * np.exp(-gap))), neutral=False, done=True, started=True, et=False))
    return rows


def test_pool_league_strength():
    m = fit_pool(synth(), datetime(2026, 12, 20), {"por.1", "gre.1"})
    h, a = m.lambdas("x1", "y1", neutral=True)
    assert h > 1.6 * a
    n, hh = m.lambdas("x1", "x2", neutral=True)[0], m.lambdas("x1", "x2")[0]
    assert hh > n and not m.knows("zz", 1)


def test_update_with_extra():
    rows = synth()
    today = date.today()
    ko = datetime.combine(today + timedelta(days=1), datetime.min.time()) + timedelta(hours=20)
    base = dict(rows[0], date=ko, hg=None, ag=None, done=False, started=False)
    rows += [dict(base, id="n1", h="x1", a="y1", hn="Xis", an="Ipsilon"), dict(base, id="n2", h="x1", a="novo")]
    for r in rows[:700]:
        r["date"] += datetime.combine(today, datetime.min.time()) - datetime(2026, 12, 20)
    st = update({"bets": {"z": dict(kickoff="2026-12-21T17:00:00", result=1, odds=1.8, combo=dict(result=1))}}, log=lambda *_: None,
                history_fn=lambda *a: [], games_fn=lambda *a: [], extra_fn=lambda t, log: Extra(rows))
    assert "n2" not in st["bets"]  # equipa sem histórico: sem aposta
    if "n1" in st["bets"]:
        assert st["bets"]["n1"]["country"] == "Liga Europa" and st["bets"]["n1"]["team_name"] == "Ipsilon"

    def boom(*a, **k):
        raise RuntimeError("sem rede")
    assert "z" in update(dict(st), log=lambda *_: None, history_fn=lambda *a: [], games_fn=lambda *a: [], extra_fn=boom)["bets"]


def test_cache(tmp_path):
    calls = []

    def fetch(job):
        calls.append(job)
        return job[0], job[1], [dict(id="|".join(job), date="2026-01-01T00:00:00", hg=1)]
    p = tmp_path / "c" / "e.json.gz"
    a = load_rows(date(2026, 12, 23), fetch, p, lambda *_: None)
    n = len(calls)
    calls.clear()
    b = load_rows(date(2026, 12, 23), fetch, p, lambda *_: None)
    assert len(a) == len(b) and len(calls) < n / 5 and {m for _, m in calls} == {"202611", "202612"}

from datetime import date, datetime, timedelta

import numpy as np

from predictor.engine import bank, bet_won, underdog_bet, update
from predictor.model import team_goal_bet
from predictor.teams import match_team


def test_rule():
    for lam in (0.80, 0.84, 1.07, 1.30):
        b = team_goal_bet(lam)
        assert (b["line"], b["side"]) == (0.5, "O"), lam
    for lam in (0.55, 0.78, 1.32, 1.61, 2.2):
        assert team_goal_bet(lam) is None, lam


def test_underdog_only():
    b = underdog_bet(2.0, 0.84)
    assert b["team"] == "A" and b["side"] == "O" and b["line"] == 0.5
    assert bet_won("O", 0.5, 1) == 1 and bet_won("U", 1.5, 2) == 0


def test_bank():
    bets = {"1": dict(kickoff="2026-12-21T17:00:00", result=1, odds=1.8),
            "2": dict(kickoff="2026-12-21T18:00:00", result=0, odds=1.5),
            "3": dict(kickoff="2026-12-22T18:00:00", result=None, odds=1.5)}
    bk = bank(bets)
    assert bk["bets"] == 2 and bk["wins"] == 1
    assert abs(bk["balance"] - (100 + 5 * 0.8 - 5)) < 1e-9  # 21/12: 5 €
    bk2 = bank({"4": dict(kickoff="2026-12-23T18:00:00", result=1, odds=1.5)})
    assert abs(bk2["balance"] - 102.5) < 1e-9  # a partir de 23/12: 5 €
    bk3 = bank({"5": dict(kickoff="2026-12-22T18:00:00", result=1, odds=1.5)})
    assert abs(bk3["balance"] - 105) < 1e-9  # só a 22/12: 10 €


def test_team_names():
    assert match_team("FC Famalicao", ["Famalicao", "Porto"]) == "Famalicao"
    assert match_team("Heart of Midlothian", ["Hearts", "Hibernian"]) == "Hearts"


def test_update_end_to_end():
    rng = np.random.default_rng(0)
    teams = ["Alpha", "Beta", "Gamma", "Delta"]
    strength = {"Alpha": 0.5, "Beta": 0.1, "Gamma": -0.1, "Delta": -0.5}
    d0 = datetime(2025, 8, 1)
    hist = []
    for k in range(400):
        h, a = rng.choice(teams, 2, replace=False)
        hist.append(dict(date=d0 + timedelta(days=k), home=h, away=a,
                         fthg=int(rng.poisson(np.exp(0.3 + strength[h] - strength[a]))),
                         ftag=int(rng.poisson(np.exp(0.1 + strength[a] - strength[h])))))
    today = date(2026, 12, 22)
    games = [
        dict(id="1", league="P1", kickoff=datetime(2026, 12, 21, 20), home="Beta", away="Gamma",
             home_name="Beta", away_name="Gamma", finished=True, started=True, hg=2, ag=1),
        dict(id="2", league="P1", kickoff=datetime(2030, 1, 1, 20), home="Alpha", away="Delta",
             home_name="Alpha", away_name="Delta", finished=False, started=False, hg=None, ag=None),
    ]
    st = update({"bets": {}}, today=today, log=lambda *_: None,
                history_fn=lambda lg, t: hist if lg == "P1" else [],
                games_fn=lambda teams, dates: games)
    assert "1" in st["bets"] and st["bets"]["1"]["result"] in (0, 1)
    assert st["bets"]["1"]["team_name"] == "Gamma"
    assert st["bank"]["bets"] == 1
    c = st["bets"]["1"]["combo"]
    assert c["fav"] == "H" and c["result"] == 1  # 2-1: casa favorita ganha e ambas marcam
    # jogo por disputar: a aposta II aparece logo com a aposta I e ainda sem resultado
    st3 = update({"bets": {}}, today=date(2030, 1, 1), log=lambda *_: None,
                 history_fn=lambda lg, t: hist if lg == "P1" else [], games_fn=lambda teams, dates: [dict(games[1], home="Beta", away="Gamma")])
    for b in st3["bets"].values():
        assert b["combo"]["result"] is None and b["combo"]["fav"] == "H"
    assert len(st3["bets"]) == 1
    # aposta antiga sem combo é completada sem alterar a original
    old = dict(st["bets"]["1"]); old.pop("combo")
    st2 = update({"bets": {"1": dict(old)}}, today=date(2026, 12, 24), log=lambda *_: None,
                 history_fn=lambda lg, t: hist if lg == "P1" else [],
                 games_fn=lambda teams, dates: games if date(2026, 12, 21) in dates else [])
    b = st2["bets"]["1"]
    assert b["combo"]["retro"] and b["combo"]["result"] == 1
    assert {k: v for k, v in b.items() if k != "combo"} == old


def test_combo():
    from predictor.engine import combo_won
    from predictor.model import combo_prob
    assert combo_won("H", 1, 1) == 1 and combo_won("H", 2, 0) == 0 and combo_won("H", 1, 2) == 0
    assert combo_won("A", 1, 2) == 1 and combo_won("A", 2, 1) == 0 and combo_won("A", 0, 0) == 0
    rng = np.random.default_rng(1)
    h, a = rng.poisson(1.8, 400000), rng.poisson(0.9, 400000)
    assert abs(combo_prob(1.8, 0.9, 0.0, "H") - np.mean((h >= a) & (a >= 1))) < 0.005
    assert abs(combo_prob(1.8, 0.9, -0.08, "H") - combo_prob(0.9, 1.8, -0.08, "A")) < 1e-9


def test_limit_per_day():
    from predictor.engine import limit_per_day
    now = datetime(2026, 12, 26, 13)

    def mk(day, hour, p, result=None):
        return dict(kickoff=f"2026-12-{day}T{hour}:00:00", p=p, result=result)
    bets = {f"a{i}": mk(26, 20, 0.55 + i / 100) for i in range(12)}
    bets |= {"feito": mk(26, 11, 0.5, 1), "a_decorrer": mk(26, 12, 0.5)}
    bets |= {f"b{i}": mk(28, 20, 0.55 + i / 100) for i in range(15)}
    bets["c"] = mk(27, 20, 0.6)
    limit_per_day(bets, {"a0", "b0"}, now)
    d26 = {k for k in bets if bets[k]["kickoff"][8:10] == "26"}
    assert len(d26) == 10 and {"feito", "a_decorrer", "a0", "a11"} <= d26 and "a1" not in d26
    assert {k for k in bets if k[0] == "b"} == {f"b{i}" for i in range(5, 15)} and "c" in bets
    # véspera: antes das 18h ainda se escolhe pelas melhores, depois das 18h mantém-se o que já apareceu
    for hour, kept in ((17, False), (18, True)):
        x = {f"b{i}": mk(28, 20, 0.55 + i / 100) for i in range(15)}
        limit_per_day(x, {"b0"}, datetime(2026, 12, 27, hour, 5))
        assert len(x) == 10 and ("b0" in x) == kept

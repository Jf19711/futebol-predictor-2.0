from datetime import datetime, timedelta

import numpy as np

from app.bankroll import monte_carlo, replay
from app.data import average_odds, parse_results_csv, season_code
from app.learning import DEFAULT_STATE, evaluate, learn, selection_won
from app.model import fit_league, implied_probs, kelly_fraction, market_probs, score_matrix
from app.teams import match_team


def test_score_matrix_sums_to_one_and_markets_consistent():
    m = score_matrix(1.6, 1.1, -0.08)
    assert abs(m.sum() - 1) < 1e-9
    p = market_probs(m)
    assert abs(p[("1X2", "H")] + p[("1X2", "D")] + p[("1X2", "A")] - 1) < 1e-9
    assert abs(p[("OU25", "O")] + p[("OU25", "U")] - 1) < 1e-9
    assert p[("1X2", "H")] > p[("1X2", "A")]


def test_fit_recovers_stronger_team():
    rng = np.random.default_rng(0)
    teams = ["A", "B", "C", "D"]
    strength = {"A": 0.5, "B": 0.0, "C": 0.0, "D": -0.5}
    rows, d = [], datetime(2025, 8, 1)
    for k in range(400):
        h, a = rng.choice(teams, 2, replace=False)
        rows.append(dict(date=d + timedelta(days=k), home=h, away=a,
                         fthg=rng.poisson(np.exp(0.3 + strength[h] - strength[a])),
                         ftag=rng.poisson(np.exp(0.1 + strength[a] - strength[h]))))
    lm = fit_league(rows, "X", d + timedelta(days=500))
    assert lm.attack["A"] > lm.attack["D"]
    assert lm.defence["A"] < lm.defence["D"]
    assert lm.home_adv > 0


def test_implied_and_ev():
    odds = {"H": 2.0, "D": 3.4, "A": 4.0, "O25": 1.9, "U25": 1.9}
    imp = implied_probs(odds)
    assert abs(imp[("1X2", "H")] + imp[("1X2", "D")] + imp[("1X2", "A")] - 1) < 1e-9
    probs = market_probs(score_matrix(2.2, 0.6))
    out = evaluate(probs, odds, DEFAULT_STATE)
    h = next(x for x in out if x["market"] == "1X2" and x["selection"] == "H")
    assert h["ev"] == round(h["p_final"] * 2.0 - 1, 4)
    assert abs(h["fair_odds"] - 1 / h["p_final"]) < 0.01
    assert kelly_fraction(0.6, 2.0) == 0.2 or abs(kelly_fraction(0.6, 2.0) - 0.2) < 1e-9


def test_selection_won():
    assert selection_won("1X2", "H", 2, 1) == 1
    assert selection_won("1X2", "D", 1, 1) == 1
    assert selection_won("OU25", "O", 2, 1) == 1
    assert selection_won("OU25", "U", 2, 1) == 0
    assert selection_won("BTTS", "Y", 1, 0) == 0


def test_team_matching():
    cands = ["Sp Lisbon", "Benfica", "Porto", "Sp Braga", "Guimaraes", "Arouca"]
    assert match_team("Sporting CP", cands) == "Sp Lisbon"
    assert match_team("FC Porto", cands) == "Porto"
    assert match_team("SC Braga", cands) == "Sp Braga"
    assert match_team("FC Arouca", cands) == "Arouca"
    assert match_team("Manchester United", ["Man United", "Man City"]) == "Man United"


def test_parse_csv_and_season():
    text = "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,AvgH,AvgD,AvgA,Avg>2.5,Avg<2.5\n" \
           "P1,09/08/2026,20:15,Porto,Benfica,2,1,2.1,3.3,3.5,1.9,1.95\n"
    rows = parse_results_csv(text, "P1", "2627")
    assert rows[0]["fthg"] == 2 and rows[0]["odds_h"] == 2.1 and rows[0]["odds_o25"] == 1.9
    assert season_code(datetime(2026, 12, 19).date()) == "2627"
    assert season_code(datetime(2027, 3, 1).date()) == "2627"


def test_average_odds_api_football():
    bms = [{"bets": [{"name": "Match Winner", "values": [{"value": "Home", "odd": "2.00"}, {"value": "Draw", "odd": "3.40"},
                                                          {"value": "Away", "odd": "4.00"}]},
                     {"name": "Goals Over/Under", "values": [{"value": "Over 2.5", "odd": "1.80"}]}]},
           {"bets": [{"name": "Match Winner", "values": [{"value": "Home", "odd": "2.20"}]}]}]
    o = average_odds(bms)
    assert o["H"] == 2.1 and o["maxH"] == 2.2 and o["O25"] == 1.8


def test_learning_and_bankroll():
    rng = np.random.default_rng(1)
    rows = []
    for _ in range(1200):
        p = rng.uniform(0.2, 0.7)
        y = int(rng.random() < p)
        rows.append(dict(market="OU25", p_model=p, p_market=p, odds=round(0.97 / p, 2), result=y, source="backtest"))
    st = learn(rows)
    assert st["markets"]["OU25"]["calib"] is not None
    picks = [dict(p_final=r["p_model"], odds=r["odds"], result=r["result"]) for r in rows[:300]]
    rp = replay(picks, method="kelly")
    assert rp["n_bets"] == 300 and rp["final"] >= 0
    mc = monte_carlo(picks, n_bets=100, n_sims=50)
    assert 0 <= mc["prob_profit"] <= 1


def test_totals_corners_cards():
    from app.model import fit_counts, total_market_probs, total_over_prob
    # Poisson: P(X>9.5) com λ=10 ≈ 0.542
    assert abs(total_over_prob(10, 1.0, 9.5) - 0.5421) < 0.001
    # sobredispersão aumenta as caudas
    assert total_over_prob(10, 1.8, 13.5) > total_over_prob(10, 1.0, 13.5)
    rng = np.random.default_rng(3)
    teams = ["A", "B", "C", "D", "E", "F"]
    rows, d = [], datetime(2025, 8, 1)
    for k in range(300):
        h, a = rng.choice(teams, 2, replace=False)
        rows.append(dict(date=d + timedelta(days=k), home=h, away=a, fthg=1, ftag=1,
                         hc=rng.poisson(7 if h == "A" else 5), ac=rng.poisson(4), hy=rng.poisson(2), ay=rng.poisson(2)))
    cms = {st: fit_counts(rows, "X", d + timedelta(days=400), st) for st in ("corners", "cards")}
    probs, info = total_market_probs(cms, "A", "B")
    assert abs(probs[("CRN95", "O")] + probs[("CRN95", "U")] - 1) < 1e-9
    assert info["corners"]["home"] > info["corners"]["away"]
    assert selection_won("CRN95", "O", 1, 0, {"corners": 10}) == 1
    assert selection_won("CRD45", "U", 1, 0, {"cards": 5}) == 0
    assert selection_won("CRD45", "U", 1, 0, {}) is None


def test_suggestion_always_proposes():
    from app.main import suggestion
    base = dict(league="P1", kickoff="x", home="A", away="B", p_market=0.5, p_final=0.5, fair_odds=2.0,
                ev=-0.05, is_pick=False, stake=0, result=None)
    preds = [dict(base, market="1X2", selection="H", p_model=0.55, odds=1.9),
             dict(base, market="1X2", selection="A", p_model=0.25, odds=4.0),
             dict(base, market="OU25", selection="O", p_model=0.60, odds=1.95)]
    st = {"markets": {}}
    s = suggestion(preds, st)
    assert s["kind"] == "palpite" and s["market"] == "OU25" and s["ev_model"] > 0
    s2 = suggestion([dict(p, is_pick=True, ev=0.08) if p["selection"] == "H" else p for p in preds], st)
    assert s2["kind"] == "valor" and s2["selection"] == "H"
    s3 = suggestion([dict(p, odds=None) for p in preds], st)
    assert s3["kind"] == "probabilidade"


def test_team_goal_strategy_examples():
    from app.model import team_goal_bet
    from app.pipeline import strategy_bets_for, strategy_won
    # boletim do Jorge de 21/12: Kocaelispor 0.71, Rio Ave 0.78, Bétis 1.29, Aston Villa 1.61, Famalicão 0.84
    expected = {0.71: (0.5, "O"), 0.781: (0.5, "O"), 1.286: (1.5, "U"), 1.608: (1.5, "O"), 0.84: (0.5, "O")}
    for lam, want in expected.items():
        b = team_goal_bet(lam)
        assert (b["line"], b["side"]) == want, (lam, b)
    assert team_goal_bet(0.55) is None            # demasiado perto da linha
    bets = strategy_bets_for(2.0, 0.84)
    assert len(bets) == 1 and bets[0]["team"] == "A" and bets[0]["underdog"] and bets[0]["side"] == "O"
    assert strategy_won("O", 0.5, 1) == 1 and strategy_won("U", 1.5, 2) == 0

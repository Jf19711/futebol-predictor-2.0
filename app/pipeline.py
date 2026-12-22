"""Rotina diária, resolução de prognósticos, aprendizagem e backtest."""
import logging
import threading
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, select

from . import config, data
from .db import Fixture, Match, Prediction, Run, SessionLocal, StrategyBet, kv_get, kv_set, utcnow
from .learning import DEFAULT_STATE, evaluate, learn, pick_stats, selection_won
from .model import (TOTAL_MARKETS, VERSION, team_goal_bet, fit_counts, fit_league, market_probs, score_matrix,
                    top_scores, total_market_probs)
from .teams import match_team

log = logging.getLogger("predictor.pipeline")
_lock = threading.Lock()


class RunLog:
    def __init__(self, session, kind):
        self.session = session
        self.run = Run(kind=kind)
        session.add(self.run)
        session.commit()
        self.lines = []

    def __call__(self, msg):
        line = f"{datetime.now(timezone.utc):%H:%M:%S} {msg}"
        log.info(msg)
        self.lines.append(line)
        self.run.log = "\n".join(self.lines[-400:])
        self.session.commit()

    def done(self, status="ok"):
        self.run.status = status
        self.run.finished_at = utcnow()
        self.session.commit()


def is_running() -> bool:
    return _lock.locked()


def get_state(session) -> dict:
    return kv_get(session, "learning", None) or DEFAULT_STATE


def _matches_by_league(session, leagues):
    out = {}
    for lg in leagues:
        out[lg] = [dict(date=m.date, home=m.home, away=m.away, fthg=m.fthg, ftag=m.ftag,
                        hc=m.hc, ac=m.ac, hy=m.hy, ay=m.ay)
                   for m in session.scalars(select(Match).where(Match.league == lg))]
    return out


# ------------------------------------------------------------------ estratégia golos por equipa
def strategy_bets_for(lh: float, la: float) -> list[dict]:
    out = []
    for team, lam, other in (("H", lh, la), ("A", la, lh)):
        if config.STRAT_UNDERDOG_ONLY and lam >= other:
            continue
        b = team_goal_bet(lam, config.STRAT_MARGIN, config.STRAT_P_MIN, config.STRAT_P_MAX)
        if b:
            out.append(dict(b, team=team, lam=round(lam, 3), underdog=lam < other))
    return out


def strategy_won(side: str, line: float, goals: int) -> int:
    return int((goals > line) == (side == "O"))


def reconstruct_strategy(session, leagues, logf=print) -> int:
    """Recria as apostas da estratégia dos jogos recentes já terminados que não estejam na base
    (ex.: depois de o servidor reiniciar e perder a base temporária). Usa só jogos anteriores
    a cada data para treinar o modelo, por isso as apostas são as mesmas que a app teria dado."""
    since = utcnow() - timedelta(days=config.DAYS_BACK)
    past = session.scalars(select(Fixture).where(Fixture.kickoff >= since, Fixture.kickoff < utcnow(),
                                                 Fixture.league.in_(leagues))).all()
    have = {k for (k,) in session.execute(select(StrategyBet.fixture_key).where(StrategyBet.kickoff >= since))}
    todo = [f for f in past if f.key not in have]
    if not todo:
        return 0
    matches = _matches_by_league(session, {f.league for f in todo})
    cache, n = {}, 0
    for f in todo:
        ref = datetime.combine(f.kickoff.date(), datetime.min.time())
        k = (f.league, ref)
        if k not in cache:
            cache[k] = fit_league(matches.get(f.league, []), f.league, ref)
        lm = cache[k]
        if lm is None or f.home not in lm.attack or f.away not in lm.attack:
            continue
        lh, la, _ = lm.lambdas(f.home, f.away)
        for b in strategy_bets_for(lh, la):
            session.add(StrategyBet(fixture_key=f.key, team=b["team"], league=f.league, kickoff=f.kickoff,
                                    home=f.home, away=f.away, line=b["line"], side=b["side"], lam=b["lam"],
                                    p=b["p"], fair_odds=b["fair_odds"], underdog=b["underdog"]))
            n += 1
    session.commit()
    if n:
        logf(f"Histórico reconstruído: {n} apostas de jogos recentes")
    return n


def settle_strategy(session, logf=print) -> int:
    pending = session.scalars(select(StrategyBet).where(
        StrategyBet.result.is_(None), StrategyBet.kickoff < utcnow() - timedelta(hours=2))).all()
    n = 0
    for b in pending:
        f = session.scalar(select(Fixture).where(Fixture.key == b.fixture_key))
        hg = ag = None
        if f and f.fthg is not None:
            hg, ag = f.fthg, f.ftag
        else:
            m = session.scalar(select(Match).where(
                Match.league == b.league, Match.home == b.home, Match.away == b.away,
                Match.date >= datetime.combine(b.kickoff.date() - timedelta(days=1), datetime.min.time()),
                Match.date <= datetime.combine(b.kickoff.date() + timedelta(days=1), datetime.min.time())))
            if m:
                hg, ag = m.fthg, m.ftag
        if hg is None:
            if b.kickoff < utcnow() - timedelta(days=10):
                b.result, b.settled_at = -1, utcnow()
            continue
        b.goals = hg if b.team == "H" else ag
        b.result = strategy_won(b.side, b.line, b.goals)
        b.settled_at = utcnow()
        n += 1
    session.commit()
    if n:
        logf(f"Apostas da estratégia resolvidas: {n}")
    return n


# ------------------------------------------------------------------ resolver
def settle(session, logf=print) -> int:
    pending = session.scalars(select(Prediction).where(
        Prediction.result.is_(None), Prediction.source == "live",
        Prediction.kickoff < utcnow() - timedelta(hours=2))).all()
    if not pending:
        return 0
    fixtures = {f.key: f for f in session.scalars(select(Fixture).where(
        Fixture.key.in_({p.fixture_key for p in pending})))}
    n = 0
    cache = {}
    for p in pending:
        f = fixtures.get(p.fixture_key)
        hg = ag = None
        stats = {}
        k = (p.league, p.kickoff.date())
        if k not in cache:
            cache[k] = session.scalars(select(Match).where(
                Match.league == p.league,
                Match.date >= datetime.combine(p.kickoff.date() - timedelta(days=1), datetime.min.time()),
                Match.date <= datetime.combine(p.kickoff.date() + timedelta(days=1), datetime.min.time()))).all()
        for m in cache[k]:
            if m.home == p.home and m.away == p.away:
                hg, ag = m.fthg, m.ftag
                if m.hc is not None and m.ac is not None:
                    stats["corners"] = m.hc + m.ac
                if m.hy is not None and m.ay is not None:
                    stats["cards"] = m.hy + m.ay
                if f and f.fthg is None:
                    f.fthg, f.ftag, f.status = hg, ag, "FT"
                break
        if hg is None and f and f.fthg is not None and f.ftag is not None:
            hg, ag = f.fthg, f.ftag
        res = selection_won(p.market, p.selection, hg, ag, stats) if hg is not None else None
        if res is None:
            # jogo adiado ou sem estatísticas: desistir após 10 dias
            if p.kickoff < utcnow() - timedelta(days=10):
                p.result = -1
                p.settled_at = utcnow()
            continue
        p.result = res
        p.settled_at = utcnow()
        n += 1
    session.commit()
    logf(f"Prognósticos resolvidos: {n}")
    return n


def relearn(session, logf=print) -> dict:
    rows = [dict(market=p.market, p_model=p.p_model, p_market=p.p_market, odds=p.odds,
                 result=p.result, source=p.source)
            for p in session.scalars(select(Prediction).where(Prediction.result.in_([0, 1])))]
    state = learn(rows)
    state["updated_at"] = utcnow().isoformat()
    kv_set(session, "learning", state)
    session.commit()
    msg = ", ".join(f"{m}: n={s['n']} peso_modelo={s['blend']} margem_min={s['min_edge']} calib={s['calib']}"
                    for m, s in state["markets"].items())
    logf(f"Aprendizagem atualizada -> {msg}")
    return state


# ------------------------------------------------------------------ prever
def predict_fixtures(session, leagues, logf=print) -> int:
    now = utcnow()
    upcoming = session.scalars(select(Fixture).where(Fixture.kickoff > now, Fixture.league.in_(leagues))).all()
    if not upcoming:
        logf("Sem jogos futuros para analisar")
        return 0
    state = get_state(session)
    matches = _matches_by_league(session, {f.league for f in upcoming})
    models = {}
    count_models = {}
    n = 0
    for f in upcoming:
        if f.league not in models:
            models[f.league] = fit_league(matches.get(f.league, []), f.league, now)
            count_models[f.league] = {st: fit_counts(matches.get(f.league, []), f.league, now, st)
                                      for st in ("corners", "cards")}
            if models[f.league]:
                logf(f"Modelo {f.league}: {models[f.league].n_matches} jogos, vantagem casa "
                     f"{models[f.league].home_adv:+.3f}, rho {models[f.league].rho}")
        lm = models[f.league]
        if lm is None:
            continue
        teams = list(lm.attack)
        home = f.home if f.home in lm.attack else (match_team(f.home_src or f.home, teams) or f.home)
        away = f.away if f.away in lm.attack else (match_team(f.away_src or f.away, teams) or f.away)
        lh, la, known = lm.lambdas(home, away)
        m = score_matrix(lh, la, lm.rho)
        probs = market_probs(m)
        tprobs, tinfo = total_market_probs(count_models[f.league], home, away)
        probs.update(tprobs)
        f.model = {"lh": round(lh, 3), "la": round(la, 3), "known": known, "top_scores": top_scores(m),
                   "version": VERSION, **tinfo}
        existing = {b.team: b for b in session.scalars(select(StrategyBet).where(StrategyBet.fixture_key == f.key))}
        new_bets = strategy_bets_for(lh, la) if known else []
        for b in new_bets:
            row = existing.pop(b["team"], None) or StrategyBet(fixture_key=f.key, team=b["team"])
            row.league, row.kickoff, row.home, row.away = f.league, f.kickoff, f.home, f.away
            row.line, row.side, row.lam, row.p, row.fair_odds, row.underdog = (
                b["line"], b["side"], b["lam"], b["p"], b["fair_odds"], b["underdog"])
            session.add(row)
        for old_row in existing.values():  # já não cumpre a regra (golos esperados mudaram)
            if old_row.result is None:
                session.delete(old_row)
        for ev in evaluate(probs, f.odds or {}, state):
            p = session.scalar(select(Prediction).where(
                Prediction.fixture_key == f.key, Prediction.market == ev["market"],
                Prediction.selection == ev["selection"], Prediction.source == "live"))
            if p is None:
                p = Prediction(fixture_key=f.key, source="live", market=ev["market"], selection=ev["selection"])
                session.add(p)
            p.league, p.kickoff, p.home, p.away = f.league, f.kickoff, f.home, f.away
            for k in ("p_model", "p_market", "p_final", "fair_odds", "odds", "ev", "is_pick", "stake"):
                setattr(p, k, ev[k])
            p.model_version = VERSION
            # prognósticos sem odds não são "apostas" — ficam só para calibração
            if not known:
                p.is_pick, p.stake = False, 0.0
        n += 1
    session.commit()
    picks = session.scalars(select(Prediction).where(Prediction.is_pick.is_(True), Prediction.kickoff > now,
                                                     Prediction.source == "live")).all()
    logf(f"Jogos analisados: {n}; oportunidades: {len(picks)}")
    return n


# ------------------------------------------------------------------ diário
def run_daily(kind="daily"):
    if not _lock.acquire(blocking=False):
        return False
    session = SessionLocal()
    rl = RunLog(session, kind)
    try:
        today = datetime.now(timezone.utc).date()
        leagues = config.LEAGUES
        have_history = session.scalar(select(Match.id).limit(1)) is not None
        data.update_history(session, leagues, today, seasons_back=0 if have_history else 2, logf=rl)
        rows, api = data.fixtures_from_api(session, leagues, today, config.DAYS_AHEAD, logf=rl)
        if api is not None:
            kv_set(session, "api_football", {"calls": api.calls, "remaining": api.remaining,
                                              "at": utcnow().isoformat()})
        csv_rows = data.fixtures_from_csv(session, leagues, today, config.DAYS_AHEAD, logf=rl)
        if not rows:
            rows = data.fixtures_from_espn(session, leagues, today, config.DAYS_AHEAD, config.DAYS_BACK, logf=rl)
        if not rows:
            rows = csv_rows
        else:
            # completar odds em falta (ex: plano grátis sem odds) com as do football-data.co.uk
            by_k = {(r["league"], r["kickoff"].date(), r["home"], r["away"]): r for r in csv_rows}
            filled = 0
            for r in rows:
                c = by_k.get((r["league"], r["kickoff"].date(), r["home"], r["away"]))
                if c and c["odds"]:
                    # odds médias do football-data.co.uk são preferíveis às de uma só casa
                    r["odds"] = {**(r["odds"] or {}), **c["odds"]}
                    filled += 1
            if filled:
                rl(f"Odds completadas com football-data.co.uk: {filled} jogos")
        new = data.upsert_fixtures(session, rows)
        rl(f"Jogos guardados: {len(rows)} ({new} novos)")
        settle(session, logf=rl)
        reconstruct_strategy(session, leagues, logf=rl)
        settle_strategy(session, logf=rl)
        if kv_get(session, "backtest") is None or kv_get(session, "strategy_backtest") is None:
            # propostas imediatas com parâmetros por omissão, antes do backtest (que demora)
            predict_fixtures(session, leagues, logf=rl)
            rl("Primeira execução: a correr backtest para aprender com o histórico...")
            _backtest(session, leagues, rl)
        relearn(session, logf=rl)
        predict_fixtures(session, leagues, logf=rl)
        kv_set(session, "last_run", utcnow().isoformat())
        session.commit()
        rl.done("ok")
        return True
    except Exception as e:  # noqa: BLE001
        log.exception("Falha na execução")
        rl(f"ERRO: {e!r}")
        rl.done("error")
        return False
    finally:
        session.close()
        _lock.release()


# ------------------------------------------------------------------ backtest
def _backtest(session, leagues, logf, seasons: int = 2) -> dict:
    """Walk-forward: para cada semana, treina só com jogos anteriores e prevê essa semana.

    Usa o estado de aprendizagem *por omissão* (sem parâmetros ajustados), por isso o
    resultado é fora-da-amostra. As previsões ficam guardadas (source=backtest) e servem
    depois para a calibração.
    """
    session.execute(delete(Prediction).where(Prediction.source == "backtest"))
    session.commit()
    today = datetime.now(timezone.utc).date()
    test_seasons = data.previous_seasons(today, seasons)
    rows_out = []
    strat_rows = []
    for lg in leagues:
        allm = session.scalars(select(Match).where(Match.league == lg).order_by(Match.date)).all()
        if not allm:
            continue
        hist = [dict(date=m.date, home=m.home, away=m.away, fthg=m.fthg, ftag=m.ftag,
                     hc=m.hc, ac=m.ac, hy=m.hy, ay=m.ay) for m in allm]
        test = [m for m in allm if m.season in test_seasons]
        if not test:
            continue
        week_start = test[0].date
        i = 0
        count = 0
        while i < len(test):
            week_end = week_start + timedelta(days=7)
            batch = []
            while i < len(test) and test[i].date < week_end:
                batch.append(test[i])
                i += 1
            if batch:
                lm = fit_league(hist, lg, week_start)
                cms = {st: fit_counts(hist, lg, week_start, st) for st in ("corners", "cards")}
                if lm:
                    for m in batch:
                        if m.home not in lm.attack or m.away not in lm.attack:
                            continue
                        lh, la, _ = lm.lambdas(m.home, m.away)
                        for b in strategy_bets_for(lh, la):
                            goals = m.fthg if b["team"] == "H" else m.ftag
                            strat_rows.append(dict(b, league=lg, kickoff=m.date,
                                                   won=strategy_won(b["side"], b["line"], goals)))
                        probs = market_probs(score_matrix(lh, la, lm.rho))
                        probs.update(total_market_probs(cms, m.home, m.away)[0])
                        stats = {}
                        if m.hc is not None and m.ac is not None:
                            stats["corners"] = m.hc + m.ac
                        if m.hy is not None and m.ay is not None:
                            stats["cards"] = m.hy + m.ay
                        odds = {k: v for k, v in {"H": m.odds_h, "D": m.odds_d, "A": m.odds_a,
                                                  "O25": m.odds_o25, "U25": m.odds_u25}.items() if v}
                        key = data.fixture_key(lg, m.date, m.home, m.away)
                        count += 1
                        for ev in evaluate(probs, odds, DEFAULT_STATE):
                            res = selection_won(ev["market"], ev["selection"], m.fthg, m.ftag, stats)
                            if res is None:
                                continue
                            rows_out.append(dict(fixture_key=key, league=lg, kickoff=m.date, home=m.home,
                                                 away=m.away, source="backtest", model_version=VERSION,
                                                 result=res, settled_at=utcnow(), **ev))
            week_start = week_end
        logf(f"Backtest {lg}: {count} jogos simulados")
    if rows_out:
        session.bulk_insert_mappings(Prediction, rows_out)
        session.commit()
    picks = [r for r in rows_out if r["is_pick"]]
    report = {"seasons": test_seasons, "generated_at": utcnow().isoformat(), "n_predictions": len(rows_out),
              "n_matches": len({r["fixture_key"] for r in rows_out}), "picks": pick_stats(picks),
              "note": "Fora-da-amostra: modelo treinado apenas com jogos anteriores a cada semana; "
                      "odds médias de mercado (football-data.co.uk); 1 unidade por aposta."}
    # mesmas regras mas apenas mercado 1X2 favorito do modelo (referência de acerto)
    kv_set(session, "strategy_backtest", strategy_summary(strat_rows, test_seasons))
    kv_set(session, "backtest", report)
    session.commit()
    a = report["picks"]["all"]
    if a.get("n"):
        logf(f"Backtest: {a['n']} apostas, acerto {a['hit_rate']:.1%}, ROI {a['roi']:+.1%}, "
             f"lucro {a['profit_units']:+.1f}u")
    else:
        logf("Backtest: sem apostas com valor nas regras atuais")
    return report


def run_backtest():
    if not _lock.acquire(blocking=False):
        return False
    session = SessionLocal()
    rl = RunLog(session, "backtest")
    try:
        today = datetime.now(timezone.utc).date()
        data.update_history(session, config.LEAGUES, today, seasons_back=2, logf=rl)
        _backtest(session, config.LEAGUES, rl)
        relearn(session, logf=rl)
        predict_fixtures(session, config.LEAGUES, logf=rl)
        rl.done("ok")
        return True
    except Exception as e:  # noqa: BLE001
        log.exception("Falha no backtest")
        rl(f"ERRO: {e!r}")
        rl.done("error")
        return False
    finally:
        session.close()
        _lock.release()


def strategy_summary(rows: list[dict], seasons=None) -> dict:
    """Taxa de acerto por tipo de aposta e a odd mínima para não perder dinheiro (1 / acerto)."""
    def agg(rs):
        n = len(rs)
        if not n:
            return {"n": 0}
        hit = sum(r["won"] for r in rs) / n
        avg_p = sum(r["p"] for r in rs) / n
        return {"n": n, "hit_rate": round(hit, 4), "avg_prob": round(avg_p, 4),
                "break_even_odds": round(1 / hit, 3) if hit else None}
    by_type = {}
    for r in rows:
        k = f"{r['side']}{r['line']}"
        by_type.setdefault(k, []).append(r)
    return {"seasons": seasons, "all": agg(rows),
            "underdog": agg([r for r in rows if r["underdog"]]),
            "favourite": agg([r for r in rows if not r["underdog"]]),
            "by_type": {k: agg(v) for k, v in sorted(by_type.items())},
            "generated_at": utcnow().isoformat()}

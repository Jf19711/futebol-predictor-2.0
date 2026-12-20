"""Rotina diária, resolução de prognósticos, aprendizagem e backtest."""
import logging
import threading
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, select

from . import config, data
from .db import Fixture, Match, Prediction, Run, SessionLocal, kv_get, kv_set, utcnow
from .learning import DEFAULT_STATE, evaluate, learn, pick_stats, selection_won
from .model import (TOTAL_MARKETS, VERSION, fit_counts, fit_league, market_probs, score_matrix,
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
            rows = csv_rows
        else:
            # completar odds em falta (ex: plano grátis sem odds) com as do football-data.co.uk
            by_k = {(r["league"], r["kickoff"].date(), r["home"], r["away"]): r for r in csv_rows}
            filled = 0
            for r in rows:
                c = by_k.get((r["league"], r["kickoff"].date(), r["home"], r["away"]))
                if c and not r["odds"]:
                    r["odds"] = c["odds"]
                    filled += 1
            if filled:
                rl(f"Odds completadas com football-data.co.uk: {filled} jogos")
        new = data.upsert_fixtures(session, rows)
        rl(f"Jogos guardados: {len(rows)} ({new} novos)")
        settle(session, logf=rl)
        if kv_get(session, "backtest") is None:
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

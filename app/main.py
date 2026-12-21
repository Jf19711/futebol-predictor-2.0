"""API + servidor da PWA."""
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select

from . import config, pipeline
from .bankroll import monte_carlo, replay
from .db import Fixture, Prediction, Run, SessionLocal, StrategyBet, init_db, kv_get, utcnow
from .learning import calibrate, pick_stats

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("predictor")
STATIC = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="Football Predictor", version="1.0")


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def require_admin(x_admin_token: str = Header(default="")):
    if not config.ADMIN_TOKEN:
        raise HTTPException(503, "ADMIN_TOKEN não configurado no servidor")
    if x_admin_token != config.ADMIN_TOKEN:
        raise HTTPException(401, "Token inválido")


def _scheduler():
    """Enquanto o servidor estiver acordado, garante uma análise a cada AUTO_RUN_HOURS."""
    time.sleep(5)
    while True:
        try:
            s = SessionLocal()
            last = kv_get(s, "last_run")
            s.close()
            due = last is None or datetime.fromisoformat(last) < utcnow() - timedelta(hours=config.AUTO_RUN_HOURS)
            if due and not pipeline.is_running():
                log.info("Análise automática a iniciar")
                pipeline.run_daily("auto")
        except Exception:  # noqa: BLE001
            log.exception("scheduler")
        time.sleep(1800)


@app.on_event("startup")
def startup():
    init_db()
    threading.Thread(target=_scheduler, daemon=True).start()


# ------------------------------------------------------------------ helpers
def pred_dict(p: Prediction) -> dict:
    return {"id": p.id, "fixture_key": p.fixture_key, "league": p.league,
            "league_name": config.ALL_LEAGUES.get(p.league, p.league),
            "kickoff": p.kickoff.isoformat() + "Z", "home": p.home, "away": p.away,
            "market": p.market, "selection": p.selection, "p_model": p.p_model, "p_market": p.p_market,
            "p_final": p.p_final, "fair_odds": p.fair_odds, "odds": p.odds, "ev": p.ev,
            "is_pick": p.is_pick, "stake": p.stake, "result": p.result, "source": p.source}


def suggestion(preds: list[dict], state: dict) -> dict | None:
    """Proposta de aposta para um jogo.

    - Se houver seleção com valor (is_pick), é essa ("valor").
    - Senão, a seleção onde o modelo (calibrado) mais diverge a favor face à odd ("palpite"):
      maior p_modelo × odd − 1, com probabilidade ≥ 30%.
    - Sem odds: o resultado/linha mais provável ("probabilidade").
    """
    if not preds:
        return None
    picks = [p for p in preds if p["is_pick"]]
    if picks:
        best = max(picks, key=lambda p: p["ev"] or 0)
        kind = "valor"
    else:
        cands = []
        for p in preds:
            if not p["odds"]:
                continue
            ms = state.get("markets", {}).get(p["market"], {})
            pc = calibrate(p["p_model"], ms.get("calib"))
            if pc >= 0.30:
                cands.append((pc * p["odds"] - 1, p, pc))
        if cands:
            ev_model, best, pc = max(cands, key=lambda c: c[0])
            return dict(best, kind="palpite", p_model_cal=round(pc, 4), ev_model=round(ev_model, 4))
        main = [p for p in preds if p["market"] in ("1X2", "OU25")]
        if not main:
            return None
        best = max(main, key=lambda p: p["p_final"])
        kind = "probabilidade"
    ms = state.get("markets", {}).get(best["market"], {})
    pc = calibrate(best["p_model"], ms.get("calib"))
    return dict(best, kind=kind, p_model_cal=round(pc, 4),
                ev_model=round(pc * best["odds"] - 1, 4) if best["odds"] else None)


# ------------------------------------------------------------------ API
@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/status")
def status(s=Depends(db)):
    last = s.scalar(select(Run).order_by(Run.id.desc()).limit(1))
    return {
        "running": pipeline.is_running(),
        "last_run": kv_get(s, "last_run"),
        "last_run_info": {"id": last.id, "kind": last.kind, "status": last.status,
                          "started_at": last.started_at.isoformat() + "Z",
                          "log": (last.log or "")[-6000:]} if last else None,
        "leagues": {c: config.ALL_LEAGUES[c] for c in config.LEAGUES},
        "data_source": "API-Football + football-data.co.uk" if config.API_FOOTBALL_KEY else "football-data.co.uk",
        "api_football": kv_get(s, "api_football"),
        "admin_configured": bool(config.ADMIN_TOKEN),
        "database": "postgres" if config.DATABASE_URL.startswith("postgresql") else "sqlite",
        "counts": {
            "fixtures": s.scalar(select(func.count(Fixture.id))),
            "live_predictions": s.scalar(select(func.count(Prediction.id)).where(Prediction.source == "live")),
            "backtest_predictions": s.scalar(select(func.count(Prediction.id)).where(Prediction.source == "backtest")),
        },
    }


@app.get("/api/fixtures")
def fixtures(days: int = Query(3, ge=0, le=14), league: str | None = None, s=Depends(db)):
    start = utcnow() - timedelta(hours=3)
    q = select(Fixture).where(Fixture.kickoff >= start, Fixture.kickoff <= utcnow() + timedelta(days=days + 1))
    if league:
        q = q.where(Fixture.league == league)
    fx = s.scalars(q.order_by(Fixture.kickoff)).all()
    preds = s.scalars(select(Prediction).where(Prediction.source == "live",
                                               Prediction.fixture_key.in_([f.key for f in fx]))).all()
    by_key = {}
    for p in preds:
        by_key.setdefault(p.fixture_key, []).append(pred_dict(p))
    state = pipeline.get_state(s)
    return [{"suggestion": suggestion(by_key.get(f.key, []), state), "key": f.key, "league": f.league, "league_name": config.ALL_LEAGUES.get(f.league, f.league),
             "kickoff": f.kickoff.isoformat() + "Z", "home": f.home, "away": f.away, "status": f.status,
             "score": [f.fthg, f.ftag] if f.fthg is not None else None, "odds": f.odds, "model": f.model,
             "source": f.source, "predictions": by_key.get(f.key, [])} for f in fx]


@app.get("/api/picks")
def picks(s=Depends(db)):
    rows = s.scalars(select(Prediction).where(Prediction.source == "live", Prediction.is_pick.is_(True),
                                              Prediction.kickoff > utcnow()).order_by(Prediction.kickoff)).all()
    return [pred_dict(p) for p in rows]


@app.get("/api/suggestions")
def suggestions(limit: int = Query(15, le=100), s=Depends(db)):
    """Melhor proposta de cada jogo por começar, ordenada pela vantagem estimada pelo modelo."""
    rows = s.scalars(select(Prediction).where(Prediction.source == "live", Prediction.kickoff > utcnow())
                     .order_by(Prediction.kickoff)).all()
    by_key = {}
    for p in rows:
        by_key.setdefault(p.fixture_key, []).append(pred_dict(p))
    state = pipeline.get_state(s)
    out = [x for x in (suggestion(v, state) for v in by_key.values()) if x]
    order = {"valor": 0, "palpite": 1, "probabilidade": 2}
    out.sort(key=lambda x: (order[x["kind"]], -(x.get("ev_model") or -1)))
    return out[:limit]


def strat_dict(b: StrategyBet) -> dict:
    team = b.home if b.team == "H" else b.away
    return {"id": b.id, "fixture_key": b.fixture_key, "league": b.league,
            "league_name": config.ALL_LEAGUES.get(b.league, b.league),
            "kickoff": b.kickoff.isoformat() + "Z", "home": b.home, "away": b.away, "team": b.team,
            "team_name": team, "line": b.line, "side": b.side, "lam": b.lam, "p": b.p,
            "fair_odds": b.fair_odds, "underdog": b.underdog, "result": b.result, "goals": b.goals}


@app.get("/api/apostas")
def apostas(s=Depends(db)):
    """Apostas da estratégia de golos esperados por equipa: próximas, histórico e teste histórico."""
    upcoming = s.scalars(select(StrategyBet).where(StrategyBet.kickoff > utcnow() - timedelta(hours=2))
                         .order_by(StrategyBet.kickoff)).all()
    settled = s.scalars(select(StrategyBet).where(StrategyBet.result.in_([0, 1]))
                        .order_by(StrategyBet.kickoff.desc())).all()
    rows = [dict(won=b.result, p=b.p, side=b.side, line=b.line, underdog=b.underdog) for b in settled]
    return {"upcoming": [strat_dict(b) for b in upcoming if b.result is None],
            "recent": [strat_dict(b) for b in settled[:100]],
            "live_stats": pipeline.strategy_summary(rows),
            "backtest": kv_get(s, "strategy_backtest") or {},
            "rules": {"margin": config.STRAT_MARGIN, "p_min": config.STRAT_P_MIN, "p_max": config.STRAT_P_MAX}}


def _settled_picks(s, source):
    return s.scalars(select(Prediction).where(Prediction.source == source, Prediction.is_pick.is_(True),
                                              Prediction.result.in_([0, 1]))
                     .order_by(Prediction.kickoff)).all()


@app.get("/api/history")
def history(limit: int = Query(200, le=2000), s=Depends(db)):
    rows = _settled_picks(s, "live")
    dicts = [dict(pred_dict(p), kickoff=p.kickoff) for p in rows]
    stats = pick_stats(dicts)
    recent = [pred_dict(p) for p in reversed(rows[-limit:])]
    pending = s.scalar(select(func.count(Prediction.id)).where(
        Prediction.source == "live", Prediction.is_pick.is_(True), Prediction.result.is_(None)))
    return {"stats": stats, "recent": recent, "pending": pending}


@app.get("/api/learning")
def learning(s=Depends(db)):
    return pipeline.get_state(s)


@app.get("/api/backtest")
def backtest(s=Depends(db)):
    return kv_get(s, "backtest") or {}


@app.post("/api/run", dependencies=[Depends(require_admin)])
def run(bg: BackgroundTasks):
    if pipeline.is_running():
        return {"started": False, "message": "Já existe uma análise a correr"}
    bg.add_task(pipeline.run_daily, "manual")
    return {"started": True}


@app.post("/api/backtest/run", dependencies=[Depends(require_admin)])
def run_backtest(bg: BackgroundTasks):
    if pipeline.is_running():
        return {"started": False, "message": "Já existe uma análise a correr"}
    bg.add_task(pipeline.run_backtest)
    return {"started": True}


class BankrollReq(BaseModel):
    source: str = "backtest"       # backtest | live
    initial: float = 1000.0
    method: str = "flat"            # flat | percent | kelly
    value: float = 0.01             # fração da banca (flat/percent)
    kelly_mult: float = 0.25
    max_pct: float = 0.05
    simulate: bool = True
    mode: str = "bootstrap"         # bootstrap | model
    n_bets: int = 500
    n_sims: int = 1000
    market: str | None = None


@app.post("/api/bankroll")
def bankroll(req: BankrollReq, s=Depends(db)):
    rows = _settled_picks(s, "live" if req.source == "live" else "backtest")
    picks = [dict(p_final=p.p_final, odds=p.odds, result=p.result) for p in rows
             if p.odds and (not req.market or p.market == req.market)]
    if not picks:
        return JSONResponse({"error": "Ainda não há apostas resolvidas nesta fonte."}, status_code=200)
    out = {"replay": replay(picks, req.initial, req.method, req.value, req.kelly_mult, req.max_pct)}
    if req.simulate:
        out["monte_carlo"] = monte_carlo(picks, req.initial, req.method, req.value, req.kelly_mult, req.max_pct,
                                         n_bets=min(req.n_bets, 3000), n_sims=min(req.n_sims, 3000), mode=req.mode)
    return out


# ------------------------------------------------------------------ PWA
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
def sw():
    return FileResponse(STATIC / "sw.js", media_type="application/javascript",
                        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

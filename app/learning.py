"""Avaliação de mercados (odds justas, EV, Kelly) e aprendizagem com o histórico.

A app aprende de três formas, sempre com regras transparentes:
1. Calibração (Platt) das probabilidades do modelo por mercado.
2. Peso de mistura entre modelo e mercado (as odds já contêm muita informação):
   p_final = w * p_modelo_calibrada + (1 - w) * p_implícita_mercado
3. Margem mínima de EV por mercado, escolhida pelo limite inferior de confiança do ROI histórico.
Só se ajusta um parâmetro quando há amostra suficiente; antes disso usam-se valores prudentes.
"""
from math import exp, log, sqrt

import numpy as np

from . import config
from .model import MARKET_SELECTIONS, ODDS_KEYS, TOTAL_MARKETS, implied_probs, kelly_fraction

DEFAULT_STATE = {
    "markets": {
        "1X2": {"calib": None, "blend": 0.4, "min_edge": config.MIN_EDGE, "n": 0},
        "OU25": {"calib": None, "blend": 0.5, "min_edge": config.MIN_EDGE, "n": 0},
        "BTTS": {"calib": None, "blend": 0.5, "min_edge": config.MIN_EDGE, "n": 0},
    },
    "kelly_multiplier": 0.25,
    "max_stake": 0.03,
    "max_odds": 6.0,
    "min_prob": 0.20,
}
# cantos/cartões: mercados menos líquidos -> margem inicial mais exigente
for _m in TOTAL_MARKETS:
    DEFAULT_STATE["markets"][_m] = {"calib": None, "blend": 0.5, "min_edge": max(config.MIN_EDGE, 0.08), "n": 0}

MIN_SAMPLES_CALIB = 300
MIN_SAMPLES_BLEND = 300
MIN_PICKS_EDGE = 60
LIVE_WEIGHT = 3.0


def _logit(p):
    p = min(max(p, 1e-4), 1 - 1e-4)
    return log(p / (1 - p))


def _sig(x):
    return 1 / (1 + exp(-x))


def calibrate(p: float, calib) -> float:
    if not calib:
        return p
    a, b = calib
    return _sig(a * _logit(p) + b)


def evaluate(probs: dict, odds: dict, state: dict) -> list[dict]:
    """Para cada seleção devolve probabilidades, odd justa, EV e se é oportunidade."""
    state = state or DEFAULT_STATE
    imp = implied_probs(odds or {})
    out = []
    for market, sels in MARKET_SELECTIONS.items():
        if any((market, s) not in probs for s in sels):
            continue
        ms = state["markets"].get(market, DEFAULT_STATE["markets"][market])
        cal = {s: calibrate(probs[(market, s)], ms.get("calib")) for s in sels}
        tot = sum(cal.values())
        cal = {s: v / tot for s, v in cal.items()}
        has_market = all((market, s) in imp for s in sels)
        for s in sels:
            p_model = probs[(market, s)]
            p_mkt = imp.get((market, s)) if has_market else None
            p_final = ms["blend"] * cal[s] + (1 - ms["blend"]) * p_mkt if p_mkt is not None else cal[s]
            o = (odds or {}).get(ODDS_KEYS[(market, s)])
            ev = p_final * o - 1 if o else None
            is_pick = bool(
                o and ev is not None and ev >= ms["min_edge"] and p_final >= state.get("min_prob", 0.2)
                and o <= state.get("max_odds", 6.0)
            )
            stake = 0.0
            if is_pick:
                stake = min(kelly_fraction(p_final, o) * state.get("kelly_multiplier", 0.25),
                            state.get("max_stake", 0.03))
            out.append(dict(market=market, selection=s, p_model=round(p_model, 5),
                            p_market=round(p_mkt, 5) if p_mkt is not None else None,
                            p_final=round(p_final, 5), fair_odds=round(1 / max(p_final, 1e-6), 3),
                            odds=o, ev=round(ev, 4) if ev is not None else None,
                            is_pick=is_pick, stake=round(stake, 4)))
    return out


# ------------------------------------------------------------------ aprendizagem
def _fit_platt(x, y, w, iters=50):
    """Regressão logística 1D (y ~ a*x + b) por Newton-Raphson."""
    a, b = 1.0, 0.0
    for _ in range(iters):
        z = a * x + b
        p = 1 / (1 + np.exp(-z))
        g_a = np.sum(w * (p - y) * x)
        g_b = np.sum(w * (p - y))
        s = w * p * (1 - p) + 1e-9
        h = np.array([[np.sum(s * x * x) + 1e-3, np.sum(s * x)], [np.sum(s * x), np.sum(s) + 1e-3]])
        step = np.linalg.solve(h, np.array([g_a, g_b]))
        a, b = a - step[0], b - step[1]
        if np.max(np.abs(step)) < 1e-7:
            break
    return float(a), float(b)


def _logloss(p, y, w):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.sum(w * (y * np.log(p) + (1 - y) * np.log(1 - p))) / np.sum(w))


def _brier(p, y, w):
    return float(np.sum(w * (p - y) ** 2) / np.sum(w))


def learn(rows: list[dict], prev_state: dict | None = None) -> dict:
    """rows: previsões resolvidas com market, p_model, p_market, odds, result, source."""
    state = {**DEFAULT_STATE, "markets": {k: dict(v) for k, v in DEFAULT_STATE["markets"].items()}}
    metrics = {}
    for market in MARKET_SELECTIONS:
        r = [x for x in rows if x["market"] == market and x["result"] in (0, 1)]
        ms = state["markets"][market]
        ms["n"] = len(r)
        if not r:
            continue
        pm = np.array([x["p_model"] for x in r])
        y = np.array([float(x["result"]) for x in r])
        w = np.array([LIVE_WEIGHT if x.get("source") == "live" else 1.0 for x in r])
        if len(r) >= MIN_SAMPLES_CALIB:
            a, b = _fit_platt(np.array([_logit(p) for p in pm]), y, w)
            # limitar a correção para evitar extremos
            ms["calib"] = [round(min(max(a, 0.5), 1.5), 4), round(min(max(b, -0.5), 0.5), 4)]
        pc = np.array([calibrate(p, ms["calib"]) for p in pm])
        mk = [i for i, x in enumerate(r) if x.get("p_market") is not None]
        met = {"n": len(r), "brier_model": _brier(pc, y, w), "logloss_model": _logloss(pc, y, w)}
        if mk:
            pmk = np.array([r[i]["p_market"] for i in mk])
            yk, wk, pck = y[mk], w[mk], pc[mk]
            met["n_with_odds"] = len(mk)
            met["logloss_market"] = _logloss(pmk, yk, wk)
            met["logloss_model_same"] = _logloss(pck, yk, wk)
            if len(mk) >= MIN_SAMPLES_BLEND:
                grid = np.round(np.arange(0, 1.0001, 0.05), 2)
                losses = [_logloss(g * pck + (1 - g) * pmk, yk, wk) for g in grid]
                ms["blend"] = float(grid[int(np.argmin(losses))])
                met["blend_curve"] = [[float(g), round(l, 5)] for g, l in zip(grid, losses)]
            # margem mínima de EV: maximizar o limite inferior (ROI - 1 erro-padrão)
            pf = ms["blend"] * pck + (1 - ms["blend"]) * pmk
            od = np.array([r[i]["odds"] or 0 for i in mk])
            ok = (od > 1) & (od <= state["max_odds"]) & (pf >= state["min_prob"])
            ev = pf * od - 1
            best_t, best_lcb, table = config.MIN_EDGE, None, []
            for t in [0.02, 0.03, 0.04, 0.05, 0.06, 0.08, 0.10, 0.12, 0.15]:
                sel = ok & (ev >= t)
                n = int(sel.sum())
                if n == 0:
                    table.append([t, 0, None, None])
                    continue
                profit = np.where(yk[sel] == 1, od[sel] - 1, -1.0)
                roi = float(profit.mean())
                se = float(profit.std(ddof=1) / sqrt(n)) if n > 1 else 1.0
                table.append([t, n, round(roi, 4), round(roi - se, 4)])
                if n >= MIN_PICKS_EDGE and (best_lcb is None or roi - se > best_lcb):
                    best_t, best_lcb = t, roi - se
            if best_lcb is not None:
                ms["min_edge"] = best_t
            met["edge_table"] = table
        met["final_reliability"] = reliability(
            np.array([ms["blend"] * pc[i] + (1 - ms["blend"]) * r[i]["p_market"] if r[i].get("p_market") is not None else pc[i]
                      for i in range(len(r))]), y)
        metrics[market] = met
    state["metrics"] = metrics
    return state


def reliability(p, y, bins=10):
    out = []
    edges = np.linspace(0, 1, bins + 1)
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (p >= lo) & (p < hi if hi < 1 else p <= hi)
        if m.sum() >= 5:
            out.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": int(m.sum()),
                        "pred": round(float(p[m].mean()), 4), "obs": round(float(y[m].mean()), 4)})
    return out


def selection_won(market: str, sel: str, hg: int, ag: int, stats: dict | None = None) -> int | None:
    """stats: {"corners": total, "cards": total} para os mercados de totais. None = impossível resolver."""
    if market in TOTAL_MARKETS:
        stat, line = TOTAL_MARKETS[market]
        tot = (stats or {}).get(stat)
        if tot is None:
            return None
        return int((tot > line) == (sel == "O"))
    if market == "1X2":
        return int((sel == "H" and hg > ag) or (sel == "D" and hg == ag) or (sel == "A" and hg < ag))
    if market == "OU25":
        return int((hg + ag > 2.5) == (sel == "O"))
    if market == "BTTS":
        return int((hg > 0 and ag > 0) == (sel == "Y"))
    raise ValueError(market)


def pick_stats(rows: list[dict]) -> dict:
    """Estatísticas de apostas (1 unidade por aposta) e por mercado/liga."""
    def agg(rs):
        n = len(rs)
        if not n:
            return {"n": 0}
        profit = [(x["odds"] - 1) if x["result"] == 1 else -1.0 for x in rs]
        cum, peak, dd = 0.0, 0.0, 0.0
        for p in profit:
            cum += p
            peak = max(peak, cum)
            dd = max(dd, peak - cum)
        return {"n": n, "wins": sum(1 for x in rs if x["result"] == 1),
                "hit_rate": round(sum(1 for x in rs if x["result"] == 1) / n, 4),
                "avg_odds": round(sum(x["odds"] for x in rs) / n, 3),
                "profit_units": round(sum(profit), 2), "roi": round(sum(profit) / n, 4),
                "max_drawdown_units": round(dd, 2),
                "avg_ev": round(sum(x["ev"] or 0 for x in rs) / n, 4)}
    settled = [x for x in rows if x["result"] in (0, 1) and x.get("odds")]
    settled.sort(key=lambda x: x["kickoff"])
    res = {"all": agg(settled), "by_market": {}, "by_league": {}}
    for m in MARKET_SELECTIONS:
        res["by_market"][m] = agg([x for x in settled if x["market"] == m])
    for lg in sorted({x["league"] for x in settled}):
        res["by_league"][lg] = agg([x for x in settled if x["league"] == lg])
    cum, curve = 0.0, []
    for x in settled:
        cum += (x["odds"] - 1) if x["result"] == 1 else -1.0
        curve.append([x["kickoff"].strftime("%Y-%m-%d") if hasattr(x["kickoff"], "strftime") else str(x["kickoff"])[:10], round(cum, 2)])
    res["curve"] = curve[:: max(1, len(curve) // 300)] + (curve[-1:] if curve else [])
    return res

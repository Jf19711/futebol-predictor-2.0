"""Modelo conjunto para jogos entre equipas de campeonatos diferentes (taças, provas europeias, seleções).

    log(λ) = μ + vantagem_casa (0 em campo neutro) + ataque[equipa] + ataque[grupo] + defesa[adversário] + defesa[grupo adv.]

"grupo" é o campeonato habitual da equipa (ou a confederação, nas seleções): é ele que põe os campeonatos na
mesma escala, com base nos jogos europeus e das taças. Penalização ridge + decaimento temporal + Dixon-Coles.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from math import exp

import numpy as np

from .model import _fit_rho


@dataclass
class PoolModel:
    mu: float
    home_adv: float
    attack: dict
    defence: dict
    games: dict
    rho: float

    def knows(self, t: str, min_games: int) -> bool:
        return self.games.get(t, 0) >= min_games

    def lambdas(self, home: str, away: str, neutral: bool = False) -> tuple[float, float]:
        h = 0.0 if neutral else self.home_adv
        return (exp(self.mu + h + self.attack[home] + self.defence[away]),
                exp(self.mu + self.attack[away] + self.defence[home]))


def team_groups(rows: list[dict], group_comps) -> dict:
    """Campeonato mais recente de cada equipa; sem campeonato conhecido -> grupo da competição onde aparece."""
    last, seen = {}, defaultdict(Counter)
    for r in rows:
        for t in (r["h"], r["a"]):
            if r["comp"] in group_comps:
                if t not in last or r["date"] >= last[t][0]:
                    last[t] = (r["date"], r["comp"])
            else:
                seen[t]["?" + r["comp"].split(".")[0]] += 1
    g = {t: c.most_common(1)[0][0] for t, c in seen.items()}
    g.update({t: v[1] for t, v in last.items()})
    return g


def fit_pool(rows: list[dict], ref: datetime, group_comps, half_life: float = 240.0, max_age: int = 1095,
             k_team: float = 6.0, k_group: float = 1.0, iterations: int = 12) -> PoolModel | None:
    """rows: dicts com date, comp, h, a, hg, ag (90 minutos), neutral; só usa jogos anteriores a `ref`."""
    rows = [r for r in rows if r["date"] < ref and (ref - r["date"]).days <= max_age and r["hg"] is not None]
    if len(rows) < 100:
        return None
    grp = team_groups(rows, group_comps)
    teams = sorted(grp)
    groups = sorted(set(grp.values()))
    ti = {t: i for i, t in enumerate(teams)}
    gi = {g: i for i, g in enumerate(groups)}
    T, G = len(teams), len(groups)
    tg = np.array([gi[grp[t]] for t in teams])
    H = np.array([ti[r["h"]] for r in rows])
    A = np.array([ti[r["a"]] for r in rows])
    hg = np.array([r["hg"] for r in rows], float)
    ag = np.array([r["ag"] for r in rows], float)
    home = np.array([0.0 if r.get("neutral") else 1.0 for r in rows])
    w = 0.5 ** (np.array([(ref - r["date"]).days for r in rows]) / half_life)
    n = len(rows)
    P = 2 + 2 * T + 2 * G
    # colunas não nulas de cada observação: μ, casa, ataque equipa, ataque grupo, defesa equipa, defesa grupo
    s, o = np.concatenate([H, A]), np.concatenate([A, H])
    cols = np.stack([np.zeros(2 * n, int), np.ones(2 * n, int), 2 + s, 2 + 2 * T + tg[s], 2 + T + o, 2 + 2 * T + G + tg[o]])
    vals = np.ones((6, 2 * n))
    vals[1] = np.concatenate([home, np.zeros(n)])
    y, W = np.concatenate([hg, ag]), np.concatenate([w, w])
    pen = np.concatenate([[1e-6, 1e-6], np.full(2 * T, k_team), np.full(2 * G, k_group)])
    b = np.zeros(P)
    b[0] = np.log(max((W * y).sum() / W.sum(), 0.1))
    for _ in range(iterations):
        m = np.exp(np.clip((b[cols] * vals).sum(0), -5, 3))
        g = -pen * b
        g[0] = g[1] = 0.0
        res = W * (y - m)
        hess = np.zeros(P * P)
        for i in range(6):
            g += np.bincount(cols[i], res * vals[i], P)
            for j in range(6):
                hess += np.bincount(cols[i] * P + cols[j], W * m * vals[i] * vals[j], P * P)
        step = np.linalg.solve(hess.reshape(P, P) + np.diag(pen), g)
        b += np.clip(step, -1, 1)
        if np.abs(step).max() < 1e-4:
            break
    att = b[2:2 + T] + b[2 + 2 * T:2 + 2 * T + G][tg]
    dfn = b[2 + T:2 + 2 * T] + b[2 + 2 * T + G:][tg]
    lh = np.exp(b[0] + b[1] * home + att[H] + dfn[A])
    la = np.exp(b[0] + att[A] + dfn[H])
    cnt = Counter(H.tolist() + A.tolist())
    return PoolModel(float(b[0]), float(b[1]), {t: float(att[i]) for t, i in ti.items()},
                     {t: float(dfn[i]) for t, i in ti.items()}, {t: cnt[i] for t, i in ti.items()},
                     _fit_rho(hg, ag, lh, la, w))

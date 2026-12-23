"""Modelo de golos: Poisson por liga com decaimento temporal e correção Dixon-Coles.

    log(λ_casa) = μ + vantagem_casa + ataque[casa] + defesa[fora]
    log(λ_fora) = μ + ataque[fora] + defesa[casa]
"""
from dataclasses import dataclass, field
from datetime import datetime
from math import exp, lgamma, log

import numpy as np

@dataclass
class LeagueModel:
    league: str
    mu: float
    home_adv: float
    attack: dict = field(default_factory=dict)
    defence: dict = field(default_factory=dict)
    rho: float = -0.08
    n_matches: int = 0
    fitted_at: str = ""

    def lambdas(self, home: str, away: str) -> tuple[float, float, bool]:
        """Golos esperados (casa, fora). known=False se alguma equipa for desconhecida."""
        known = home in self.attack and away in self.attack
        # equipas desconhecidas (ex: promovidas) são tratadas como abaixo da média
        ah, dh = self.attack.get(home, -0.15), self.defence.get(home, 0.15)
        aa, da = self.attack.get(away, -0.15), self.defence.get(away, 0.15)
        lh = exp(self.mu + self.home_adv + ah + da)
        la = exp(self.mu + aa + dh)
        return lh, la, known

    def to_dict(self):
        return self.__dict__.copy()


def fit_league(matches, league: str, ref_date: datetime, half_life_days: float = 240.0,
               prior_weight: float = 4.0, iterations: int = 40) -> LeagueModel | None:
    """matches: iterável de objetos/dicts com date, home, away, fthg, ftag (apenas jogos antes de ref_date)."""
    rows = []
    for m in matches:
        g = m if isinstance(m, dict) else m.__dict__
        if g["date"] >= ref_date or g["fthg"] is None or g["ftag"] is None:
            continue
        age = (ref_date - g["date"]).days
        if age > 3 * 365:
            continue
        rows.append((g["home"], g["away"], g["fthg"], g["ftag"], 0.5 ** (age / half_life_days)))
    if len(rows) < 30:
        return None
    teams = sorted({r[0] for r in rows} | {r[1] for r in rows})
    idx = {t: i for i, t in enumerate(teams)}
    H = np.array([idx[r[0]] for r in rows])
    A = np.array([idx[r[1]] for r in rows])
    hg = np.array([r[2] for r in rows], dtype=float)
    ag = np.array([r[3] for r in rows], dtype=float)
    w = np.array([r[4] for r in rows])
    n = len(teams)
    att = np.zeros(n)
    dfn = np.zeros(n)
    avg = (np.sum(w * hg) + np.sum(w * ag)) / (2 * np.sum(w))
    mu = log(max(avg, 0.1))
    ha = log(max(np.sum(w * hg) / max(np.sum(w * ag), 1e-6), 0.5))
    k = prior_weight
    for _ in range(iterations):
        # ataque
        rate_h = np.exp(mu + ha + dfn[A])  # sem o ataque da equipa da casa
        rate_a = np.exp(mu + dfn[H])
        num = np.bincount(H, w * hg, n) + np.bincount(A, w * ag, n) + k * avg
        den = np.bincount(H, w * rate_h, n) + np.bincount(A, w * rate_a, n) + k * avg
        att = np.log(num / den)
        # defesa
        rate_h = np.exp(mu + ha + att[H])
        rate_a = np.exp(mu + att[A])
        num = np.bincount(A, w * hg, n) + np.bincount(H, w * ag, n) + k * avg
        den = np.bincount(A, w * rate_h, n) + np.bincount(H, w * rate_a, n) + k * avg
        dfn = np.log(num / den)
        # centrar
        att -= att.mean()
        dfn -= dfn.mean()
        # μ e vantagem casa
        lh = np.exp(ha + att[H] + dfn[A])
        la = np.exp(att[A] + dfn[H])
        mu = log((np.sum(w * hg) + np.sum(w * ag)) / (np.sum(w * lh) + np.sum(w * la)))
        ha = log(np.sum(w * hg) / np.sum(w * np.exp(mu + att[H] + dfn[A])))
    rho = _fit_rho(hg, ag, np.exp(mu + ha + att[H] + dfn[A]), np.exp(mu + att[A] + dfn[H]), w)
    return LeagueModel(league=league, mu=float(mu), home_adv=float(ha),
                       attack={t: float(att[i]) for t, i in idx.items()},
                       defence={t: float(dfn[i]) for t, i in idx.items()},
                       rho=rho, n_matches=len(rows), fitted_at=ref_date.isoformat())


def _tau(x, y, lh, la, rho):
    t = np.ones_like(lh)
    t = np.where((x == 0) & (y == 0), 1 - lh * la * rho, t)
    t = np.where((x == 0) & (y == 1), 1 + lh * rho, t)
    t = np.where((x == 1) & (y == 0), 1 + la * rho, t)
    t = np.where((x == 1) & (y == 1), 1 - rho, t)
    return np.clip(t, 1e-6, None)


def _fit_rho(hg, ag, lh, la, w) -> float:
    best, best_ll = 0.0, -np.inf
    for rho in np.arange(-0.20, 0.051, 0.01):
        ll = np.sum(w * np.log(_tau(hg, ag, lh, la, rho)))
        if ll > best_ll:
            best, best_ll = float(rho), ll
    return round(best, 3)


def combo_prob(lh: float, la: float, rho: float, fav: str, max_goals: int = 12) -> float:
    """P(favorito ganha ou empata E ambas as equipas marcam), com correção Dixon-Coles."""
    x, y = np.meshgrid(np.arange(max_goals + 1), np.arange(max_goals + 1), indexing="ij")
    lf = np.array([lgamma(i + 1) for i in range(max_goals + 1)])
    m = np.exp(x * log(lh) - lh - lf[x] + y * log(la) - la - lf[y])
    m = m * _tau(x, y, np.full(x.shape, lh), np.full(x.shape, la), rho)
    ok = (x >= 1) & (y >= 1) & ((x >= y) if fav == "H" else (y >= x))
    return float(m[ok].sum() / m.sum())


# ------------------------------------------------------------------ estratégia golos por equipa
TEAM_LINES = (0.5, 1.5, 2.5)


def team_goal_cdf(lam: float, k: int) -> float:
    """P(golos da equipa <= k) com Poisson(λ)."""
    return sum(exp(i * log(max(lam, 1e-9)) - lam - lgamma(i + 1)) for i in range(k + 1))


def team_goal_bet(lam: float, margin: float = 0.1, p_min: float = 0.45, p_max: float = 0.95) -> dict | None:
    """Linha de golos da equipa (0.5/1.5/2.5) MAIS PRÓXIMA dos golos esperados:
    golos esperados acima da linha -> Mais; abaixo -> Menos.
    Se a linha mais próxima estiver a menos de `margin`, não há aposta.

    Ex.: 0.71 -> Mais 0.5 ; 0.84 -> Mais 0.5 ; 1.29 -> Menos 1.5 ; 1.61 -> Mais 1.5.
    """
    line = min(TEAM_LINES, key=lambda l: abs(lam - l))
    dist = lam - line
    if abs(dist) < margin:
        return None
    side = "O" if dist > 0 else "U"
    p_under = team_goal_cdf(lam, int(line))
    p = 1 - p_under if side == "O" else p_under
    if not (p_min <= p <= p_max):
        return None
    return {"line": line, "side": side, "p": round(p, 4), "fair_odds": round(1 / p, 3),
            "margin": round(abs(dist), 3)}

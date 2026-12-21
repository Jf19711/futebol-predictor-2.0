"""Motor estatístico: Poisson bivariado independente com correção Dixon-Coles e decaimento temporal.

Para cada liga estima-se:
    log(λ_casa) = μ + vantagem_casa + ataque[casa] + defesa[fora]
    log(λ_fora) = μ + ataque[fora] + defesa[casa]
com pesos exponenciais (jogos recentes valem mais) e "shrinkage" para a média
(equipas com poucos jogos ficam perto da média da liga).
"""
from dataclasses import dataclass, field
from datetime import datetime
from math import exp, log

import numpy as np

MAX_GOALS = 10
VERSION = "poisson-dc-1"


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


def _pois(lmb: float) -> np.ndarray:
    k = np.arange(MAX_GOALS + 1)
    from math import lgamma
    lg = np.array([lgamma(i + 1) for i in k])
    return np.exp(k * log(max(lmb, 1e-9)) - lmb - lg)


def score_matrix(lh: float, la: float, rho: float = 0.0) -> np.ndarray:
    m = np.outer(_pois(lh), _pois(la))
    if rho:
        m[0, 0] *= 1 - lh * la * rho
        m[0, 1] *= 1 + lh * rho
        m[1, 0] *= 1 + la * rho
        m[1, 1] *= 1 - rho
    m = np.clip(m, 0, None)
    return m / m.sum()


def market_probs(m: np.ndarray) -> dict:
    """Probabilidades por mercado a partir da matriz de resultados."""
    i, j = np.indices(m.shape)
    tot = i + j
    p = {
        ("1X2", "H"): float(m[i > j].sum()),
        ("1X2", "D"): float(m[i == j].sum()),
        ("1X2", "A"): float(m[i < j].sum()),
        ("OU25", "O"): float(m[tot > 2.5].sum()),
        ("OU25", "U"): float(m[tot < 2.5].sum()),
        ("BTTS", "Y"): float(m[(i > 0) & (j > 0)].sum()),
    }
    p[("BTTS", "N")] = 1 - p[("BTTS", "Y")]
    return p


def top_scores(m: np.ndarray, n: int = 5) -> list:
    flat = [(float(m[a, b]), f"{a}-{b}") for a in range(m.shape[0]) for b in range(m.shape[1])]
    flat.sort(reverse=True)
    return [{"score": s, "p": round(p, 4)} for p, s in flat[:n]]


# Odds -> probabilidades implícitas sem margem (normalização proporcional)
ODDS_KEYS = {("1X2", "H"): "H", ("1X2", "D"): "D", ("1X2", "A"): "A",
             ("OU25", "O"): "O25", ("OU25", "U"): "U25", ("BTTS", "Y"): "BTTS_Y", ("BTTS", "N"): "BTTS_N"}
MARKET_SELECTIONS = {"1X2": ["H", "D", "A"], "OU25": ["O", "U"], "BTTS": ["Y", "N"]}

# Mercados de totais de cantos e cartões (amarelos): código -> (estatística, linha)
CORNER_LINES = (8.5, 9.5, 10.5)
CARD_LINES = (3.5, 4.5, 5.5)
TOTAL_MARKETS = {}
for _l in CORNER_LINES:
    TOTAL_MARKETS[f"CRN{str(_l).replace('.', '')}"] = ("corners", _l)
for _l in CARD_LINES:
    TOTAL_MARKETS[f"CRD{str(_l).replace('.', '')}"] = ("cards", _l)
for _m, (_stat, _l) in TOTAL_MARKETS.items():
    MARKET_SELECTIONS[_m] = ["O", "U"]
    _p = "CRN" if _stat == "corners" else "CRD"
    ODDS_KEYS[(_m, "O")] = f"{_p}_O{_l}"
    ODDS_KEYS[(_m, "U")] = f"{_p}_U{_l}"


def implied_probs(odds: dict) -> dict:
    out = {}
    for market, sels in MARKET_SELECTIONS.items():
        vals = [odds.get(ODDS_KEYS[(market, s)]) for s in sels]
        if all(v and v > 1 for v in vals):
            inv = [1 / v for v in vals]
            tot = sum(inv)
            for s, x in zip(sels, inv):
                out[(market, s)] = x / tot
            out[(market, "_overround")] = tot - 1
    return out


def kelly_fraction(p: float, odds: float) -> float:
    b = odds - 1
    if b <= 0:
        return 0.0
    return max(0.0, (b * p - (1 - p)) / b)


# ------------------------------------------------------------------ cantos / cartões
STAT_FIELDS = {"corners": ("hc", "ac"), "cards": ("hy", "ay")}


@dataclass
class CountModel:
    """Taxas de cantos/cartões por equipa (mesma estrutura do modelo de golos) + sobredispersão."""
    stat: str
    base: LeagueModel
    phi: float  # variância / média do total (1 = Poisson)

    def expected(self, home: str, away: str) -> tuple[float, float, bool]:
        return self.base.lambdas(home, away)


def fit_counts(matches, league: str, ref_date: datetime, stat: str) -> CountModel | None:
    hk, ak = STAT_FIELDS[stat]
    rows = []
    for m in matches:
        g = m if isinstance(m, dict) else m.__dict__
        if g.get(hk) is None or g.get(ak) is None:
            continue
        rows.append(dict(date=g["date"], home=g["home"], away=g["away"], fthg=g[hk], ftag=g[ak]))
    base = fit_league(rows, league, ref_date, prior_weight=6.0)
    if base is None:
        return None
    # sobredispersão do total: média de (obs - esperado)^2 / esperado nos jogos recentes
    recent = [r for r in rows if r["date"] < ref_date][-600:]
    num = den = 0.0
    for r in recent:
        lh, la, _ = base.lambdas(r["home"], r["away"])
        lam = lh + la
        num += (r["fthg"] + r["ftag"] - lam) ** 2
        den += lam
    phi = max(1.0, min(num / den, 3.0)) if den else 1.0
    return CountModel(stat=stat, base=base, phi=round(phi, 3))


def total_over_prob(lam: float, phi: float, line: float) -> float:
    """P(total > linha) com Poisson (phi=1) ou Binomial Negativa (phi>1)."""
    from math import lgamma
    k_max = int(line)
    if phi <= 1.0001:
        cdf = sum(exp(k * log(lam) - lam - lgamma(k + 1)) for k in range(k_max + 1))
    else:
        r = lam / (phi - 1)
        p = r / (r + lam)
        cdf = sum(exp(lgamma(k + r) - lgamma(r) - lgamma(k + 1) + r * log(p) + k * log(1 - p))
                  for k in range(k_max + 1))
    return float(min(max(1 - cdf, 0.0), 1.0))


def total_market_probs(models: dict, home: str, away: str) -> tuple[dict, dict]:
    """models: {"corners": CountModel|None, "cards": CountModel|None}."""
    probs, info = {}, {}
    for code, (stat, line) in TOTAL_MARKETS.items():
        cm = models.get(stat)
        if cm is None:
            continue
        lh, la, _ = cm.expected(home, away)
        po = total_over_prob(lh + la, cm.phi, line)
        probs[(code, "O")] = po
        probs[(code, "U")] = 1 - po
        info[stat] = {"home": round(lh, 2), "away": round(la, 2), "total": round(lh + la, 2), "phi": cm.phi}
    return probs, info


# ------------------------------------------------------------------ estratégia golos por equipa
TEAM_LINES = (0.5, 1.5, 2.5)


def team_goal_cdf(lam: float, k: int) -> float:
    """P(golos da equipa <= k) com Poisson(λ)."""
    from math import lgamma
    return sum(exp(i * log(max(lam, 1e-9)) - lam - lgamma(i + 1)) for i in range(k + 1))


def team_goal_bet(lam: float, margin: float = 0.2, p_min: float = 0.55, p_max: float = 0.88) -> dict | None:
    """Escolhe a linha de golos da equipa (0.5/1.5/2.5) mais próxima dos golos esperados
    que fique a pelo menos `margin` de distância: acima -> Mais, abaixo -> Menos.

    Ex.: λ=0.84 -> Mais 0.5 ; λ=1.29 -> Menos 1.5 ; λ=2.1 -> Menos 2.5.
    Em empate de distância escolhe a de maior probabilidade. Descarta probabilidades
    abaixo de p_min (pouco fiável) ou acima de p_max (odd demasiado baixa).
    """
    cands = []
    for line in TEAM_LINES:
        dist = lam - line
        if abs(dist) < margin:
            continue
        side = "O" if dist > 0 else "U"
        p_under = team_goal_cdf(lam, int(line))
        p = 1 - p_under if side == "O" else p_under
        cands.append((abs(dist), -p, line, side, p))
    cands = [c for c in cands if p_min <= c[4] <= p_max]
    if not cands:
        return None
    _, _, line, side, p = min(cands)
    return {"line": line, "side": side, "p": round(p, 4), "fair_odds": round(1 / p, 3),
            "margin": round(abs(lam - line), 3)}

"""Competições extra (2.as divisões, taças, provas europeias e seleções) com dados da ESPN.

As equipas são identificadas pelo id da ESPN, igual em todas as competições. Histórico dos meses fechados
guardado em cache/espn.json.gz; só os meses recentes são pedidos em cada atualização.
"""
import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

from .pool import fit_pool
from .sources import ESPN_BASE, _get, event_row

CACHE = Path(__file__).resolve().parent.parent / "cache" / "espn.json.gz"

# competições com apostas: slug da ESPN -> nome a mostrar
CLUB_BETS = {
    "esp.2": "Espanha 2", "ita.2": "Itália 2", "ger.2": "Alemanha 2", "fra.2": "França 2",
    "por.taca.portugal": "Taça de Portugal", "eng.fa": "Taça de Inglaterra", "eng.league_cup": "Taça da Liga inglesa",
    "eng.charity": "Supertaça inglesa", "esp.copa_del_rey": "Taça do Rei", "esp.super_cup": "Supertaça de Espanha",
    "ita.coppa_italia": "Taça de Itália", "ita.super_cup": "Supertaça de Itália", "ger.dfb_pokal": "Taça da Alemanha",
    "ger.super_cup": "Supertaça alemã", "fra.coupe_de_france": "Taça de França", "fra.super_cup": "Supertaça de França",
    "ned.cup": "Taça dos Países Baixos", "ned.supercup": "Supertaça dos Países Baixos",
    "sco.tennents": "Taça da Escócia", "sco.cis": "Taça da Liga escocesa",
    "uefa.champions": "Liga dos Campeões", "uefa.europa": "Liga Europa", "uefa.europa.conf": "Liga Conferência",
    "uefa.champions_qual": "Liga dos Campeões (qualif.)", "uefa.europa_qual": "Liga Europa (qualif.)",
    "uefa.europa.conf_qual": "Liga Conferência (qualif.)", "uefa.super_cup": "Supertaça Europeia",
}
NATION_BETS = {
    "uefa.nations": "Liga das Nações", "uefa.euro": "Europeu", "uefa.euroq": "Europeu (qualif.)",
    "fifa.world": "Mundial", "fifa.worldq.uefa": "Mundial (qualif. Europa)",
    "fifa.worldq.conmebol": "Mundial (qualif. América do Sul)", "fifa.worldq.concacaf": "Mundial (qualif. CONCACAF)",
    "fifa.worldq.afc": "Mundial (qualif. Ásia)", "fifa.worldq.caf": "Mundial (qualif. África)",
    "fifa.worldq.ofc": "Mundial (qualif. Oceânia)", "fifa.friendly": "Seleções (particular)",
    "conmebol.america": "Copa América", "concacaf.gold": "Gold Cup", "concacaf.nations.league": "Liga das Nações CONCACAF",
    "caf.nations": "Taça das Nações Africanas", "caf.nations_qual": "Taça das Nações Africanas (qualif.)",
    "afc.asian.cup": "Taça Asiática",
}
NAMES = {**CLUB_BETS, **NATION_BETS}

# campeonatos usados só para medir a força das equipas
CLUB_LEAGUES = {f"{c}" for c in (
    "por.1 eng.1 eng.2 eng.3 eng.4 esp.1 esp.2 ita.1 ita.2 ger.1 ger.2 fra.1 fra.2 ned.1 ned.2 bel.1 tur.1 sco.1 sco.2 "
    "gre.1 aut.1 den.1 nor.1 swe.1 sui.1 cyp.1 isr.1 rou.1 rus.1 irl.1").split()}
NATION_GROUPS = {"uefa.nations", "fifa.worldq.uefa", "fifa.worldq.conmebol", "fifa.worldq.concacaf", "fifa.worldq.afc",
                 "fifa.worldq.caf", "fifa.worldq.ofc", "concacaf.nations.league", "caf.nations_qual"}

# parâmetros afinados em 2025/26 e confirmados em junho-dezembro de 2026
CLUB_FIT = dict(k_team=10.0, k_group=1.0, half_life=400.0)
NATION_FIT = dict(k_team=2.0, k_group=1.0, half_life=900.0)
MIN_GAMES = {"club": 10, "nation": 8}
FIRST_MONTH = (2024, 7)


def _month(d: date) -> str:
    return f"{d.year}{d.month:02d}"


def _shift(m: str, k: int) -> str:
    i = int(m[:4]) * 12 + int(m[4:]) - 1 + k
    return f"{i // 12}{i % 12 + 1:02d}"


def fetch_month(job) -> tuple[str, str, list | None]:
    comp, month = job
    r = _get(f"{ESPN_BASE}/{comp}/scoreboard", dates=month, limit=500)
    try:
        events = r.json().get("events") or []
    except (AttributeError, ValueError):
        return comp, month, None
    return comp, month, [x for x in (event_row(e) for e in events) if x]


def load_rows(today: date, fetch=fetch_month, cache: Path = CACHE, log=print) -> list[dict]:
    """Todos os jogos conhecidos (passados e futuros próximos). Atualiza a cache quando fecha um mês."""
    comps = sorted(CLUB_LEAGUES | set(NAMES) | {"ger.playoff.relegation"})
    store = json.loads(gzip.decompress(cache.read_bytes())) if cache.exists() else {}
    cur = _month(today)
    live = {_shift(cur, -1), cur, _month(today + timedelta(days=3))}
    oldest = max(f"{FIRST_MONTH[0]}{FIRST_MONTH[1]:02d}", _shift(cur, -36))
    closed, m = [], oldest
    while m < _shift(cur, -1):
        closed.append(m)
        m = _shift(m, 1)
    missing = [(c, m) for c in comps for m in closed if f"{c}|{m}" not in store]
    rows, failed = [], 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for c, m, got in ex.map(fetch, missing):
            if got is None:
                failed += 1
            else:
                store[f"{c}|{m}"] = [x for x in got if x["hg"] is not None]
        for c, m, got in ex.map(fetch, [(c, m) for c in comps for m in sorted(live)]):
            if got is None:
                failed += 1
            else:
                rows += [dict(x, comp=c) for x in got]
    old = [k for k in store if k.split("|")[1] < oldest]
    for k in old:
        del store[k]
    if len(missing) or old:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(gzip.compress(json.dumps(store, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode(), mtime=0))
    rows += [dict(x, comp=k.split("|")[0]) for k, v in store.items() for x in v]
    seen, out = set(), []
    for r in rows:
        if r["id"] not in seen:
            seen.add(r["id"])
            out.append(dict(r, date=datetime.fromisoformat(r["date"])))
    log(f"Competições extra: {len(out)} jogos, {len(missing)} meses novos em cache, {failed} pedidos falhados")
    return out


class Extra:
    """Jogos das competições extra e respetivo modelo."""

    def __init__(self, rows: list[dict]):
        self.rows = rows
        self._models = {}
        self.games = [dict(id=r["id"], league=r["comp"], kickoff=r["date"], home=r["h"], away=r["a"], home_name=r["hn"],
                           away_name=r["an"], finished=r["done"], started=r["started"], hg=r["hg"], ag=r["ag"],
                           neutral=r["neutral"], extra_time=r["et"]) for r in rows if r["comp"] in NAMES]

    def predict(self, g: dict, ref: datetime) -> tuple[float, float, float] | None:
        kind = "nation" if g["league"] in NATION_BETS else "club"
        key = (kind, ref)
        if key not in self._models:
            nation = kind == "nation"
            rows = [r for r in self.rows if (r["comp"] in NATION_BETS) == nation and r["hg"] is not None]
            self._models[key] = fit_pool(rows, ref, NATION_GROUPS if nation else CLUB_LEAGUES,
                                         **(NATION_FIT if nation else CLUB_FIT))
        m = self._models[key]
        if m is None or not (m.knows(g["home"], MIN_GAMES[kind]) and m.knows(g["away"], MIN_GAMES[kind])):
            return None
        lh, la = m.lambdas(g["home"], g["away"], g["neutral"])
        return lh, la, m.rho


def load_extra(today: date, log=print) -> Extra:
    return Extra(load_rows(today, log=log))

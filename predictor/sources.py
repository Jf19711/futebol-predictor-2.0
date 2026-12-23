"""Fontes de dados grátis e sem chave.

- football-data.co.uk: resultados das épocas (para treinar o modelo).
- ESPN: jogos dos próximos dias e resultados recentes.
"""
import csv
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import httpx

from .teams import match_team

HEADERS = {"User-Agent": "futebol-predictor/2.0"}
FD_BASE = "https://www.football-data.co.uk"
ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"

LEAGUES = {
    "P1": ("Portugal", "por.1"), "E0": ("Inglaterra", "eng.1"), "E1": ("Inglaterra 2", "eng.2"),
    "SP1": ("Espanha", "esp.1"), "I1": ("Itália", "ita.1"), "D1": ("Alemanha", "ger.1"),
    "F1": ("França", "fra.1"), "N1": ("Países Baixos", "ned.1"), "B1": ("Bélgica", "bel.1"),
    "T1": ("Turquia", "tur.1"), "SC0": ("Escócia", "sco.1"),
}


def season_codes(d: date, n: int = 2) -> list[str]:
    start = d.year if d.month >= 7 else d.year - 1
    return [f"{(start - i) % 100:02d}{(start - i + 1) % 100:02d}" for i in range(n)]


def _get(url, **params):
    for _ in range(3):
        try:
            r = httpx.get(url, params=params or None, headers=HEADERS, timeout=30, follow_redirects=True)
            if r.status_code == 200:
                return r
        except httpx.HTTPError:
            pass
    return None


def results_history(league: str, today: date) -> list[dict]:
    """Jogos terminados da época atual e da anterior (football-data.co.uk)."""
    out = []
    for code in season_codes(today):
        r = _get(f"{FD_BASE}/mmz4281/{code}/{league}.csv")
        if r is None:
            continue
        text = r.content.decode("utf-8-sig", errors="replace")
        for row in csv.DictReader(io.StringIO(text)):
            try:
                d = datetime.strptime(row["Date"].strip(), "%d/%m/%Y")
            except (KeyError, ValueError):
                try:
                    d = datetime.strptime(row["Date"].strip(), "%d/%m/%y")
                except (KeyError, ValueError):
                    continue
            try:
                out.append(dict(date=d, home=row["HomeTeam"].strip(), away=row["AwayTeam"].strip(),
                                fthg=int(row["FTHG"]), ftag=int(row["FTAG"])))
            except (KeyError, ValueError, TypeError):
                continue
    return out


def regulation_goals(comp: dict, home: dict, away: dict, status: str) -> tuple[int | None, int | None]:
    """Golos aos 90 minutos (é o que conta nas apostas). Com prolongamento, conta só os golos até ao minuto 90
    (com descontos); se a lista de golos não bater certo com o resultado, devolve None e a aposta é anulada."""
    try:
        h, a = int(home.get("score")), int(away.get("score"))
    except (TypeError, ValueError):
        return None, None
    if status in ("STATUS_FULL_TIME", "STATUS_FINAL"):
        return h, a
    if status not in ("STATUS_FINAL_AET", "STATUS_FINAL_PEN"):
        return None, None
    hid, aid = str(home["team"].get("id")), str(away["team"].get("id"))
    goals = [(str((d.get("team") or {}).get("id")), (d.get("clock") or {}).get("value"))
             for d in comp.get("details") or [] if d.get("scoringPlay") and not d.get("shootout")]
    if any(t is None for _, t in goals) or [sum(x == i for x, _ in goals) for i in (hid, aid)] != [h, a]:
        return None, None
    return sum(x == hid and t <= 5400 for x, t in goals), sum(x == aid and t <= 5400 for x, t in goals)


def event_row(e: dict) -> dict | None:
    """Jogo da ESPN em formato compacto, com as equipas identificadas pelo id."""
    try:
        comp = e["competitions"][0]
        t = {c["homeAway"]: c for c in comp["competitors"]}
        h, a = t["home"], t["away"]
        ko = datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
        ids = str(h["team"]["id"]), str(a["team"]["id"])
        names = h["team"]["displayName"], a["team"]["displayName"]
    except (KeyError, IndexError, ValueError):
        return None
    st = (comp.get("status") or e.get("status") or {}).get("type", {})
    name = st.get("name", "")
    if "POSTPONED" in name or "CANCELED" in name:
        return None
    done = bool(st.get("completed"))
    hg, ag = regulation_goals(comp, h, a, name) if done else (None, None)
    return dict(id=str(e.get("id")), date=ko.isoformat(), h=ids[0], a=ids[1], hn=names[0], an=names[1], hg=hg, ag=ag,
                neutral=bool(comp.get("neutralSite")), done=done, started=name not in ("STATUS_SCHEDULED", ""),
                et=name in ("STATUS_FINAL_AET", "STATUS_FINAL_PEN"))


def parse_espn(data: dict, league: str, teams: list[str]) -> list[dict]:
    out = []
    for e in data.get("events", []) or []:
        try:
            comp = e["competitions"][0]
            t = {c["homeAway"]: c for c in comp["competitors"]}
            hs, as_ = t["home"]["team"]["displayName"], t["away"]["team"]["displayName"]
            ko = datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
        except (KeyError, IndexError, ValueError):
            continue
        st = (comp.get("status") or e.get("status") or {}).get("type", {})
        name = st.get("name", "")
        if "POSTPONED" in name or "CANCELED" in name:
            continue
        done = bool(st.get("completed"))
        hg, ag = regulation_goals(comp, t["home"], t["away"], name) if done else (None, None)
        out.append(dict(id=str(e.get("id")), league=league, kickoff=ko,
                        home=match_team(hs, teams) or hs, away=match_team(as_, teams) or as_,
                        home_name=hs, away_name=as_, finished=done, started=name not in ("STATUS_SCHEDULED", ""),
                        hg=hg, ag=ag, extra_time=name in ("STATUS_FINAL_AET", "STATUS_FINAL_PEN")))
    return out


def espn_games(leagues_teams: dict, dates: list[date]) -> list[dict]:
    jobs = [(lg, d) for lg in leagues_teams for d in dates]

    def get(job):
        lg, d = job
        r = _get(f"{ESPN_BASE}/{LEAGUES[lg][1]}/scoreboard", dates=d.strftime("%Y%m%d"))
        try:
            return lg, (r.json() if r is not None else None)
        except ValueError:
            return lg, None

    out, seen = [], set()
    with ThreadPoolExecutor(max_workers=8) as ex:
        for lg, data in ex.map(get, jobs):
            if not data:
                continue
            for g in parse_espn(data, lg, leagues_teams[lg]):
                if g["id"] not in seen:
                    seen.add(g["id"])
                    out.append(g)
    return out

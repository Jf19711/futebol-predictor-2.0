"""Recolha de dados.

- Histórico de resultados e odds: football-data.co.uk (gratuito, sem chave).
- Jogos futuros e odds: API-Football (com chave) ou, em alternativa, fixtures.csv do football-data.co.uk.
"""
import csv
import io
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select

from . import config
from .db import Fixture, Match
from .model import CARD_LINES, CORNER_LINES
from .teams import match_team

log = logging.getLogger("predictor.data")
UK = ZoneInfo("Europe/London")
HEADERS = {"User-Agent": "football-predictor/1.0"}


def season_code(d: date) -> str:
    start = d.year if d.month >= 7 else d.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def season_start_year(d: date) -> int:
    return d.year if d.month >= 7 else d.year - 1


def previous_seasons(d: date, n: int) -> list[str]:
    start = season_start_year(d)
    return [f"{(start - i) % 100:02d}{(start - i + 1) % 100:02d}" for i in range(n)]


def _f(row, *keys):
    for k in keys:
        v = row.get(k)
        if v not in (None, ""):
            try:
                x = float(v)
                if x > 1.0:
                    return x
            except ValueError:
                pass
    return None


def _i(row, key):
    v = row.get(key)
    try:
        return int(float(v)) if v not in (None, "") else None
    except ValueError:
        return None


def _parse_date(s: str, t: str | None = None) -> datetime | None:
    s = (s or "").strip()
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            d = datetime.strptime(s, fmt)
            break
        except ValueError:
            d = None
    if d is None:
        return None
    if t:
        try:
            hh, mm = t.strip().split(":")[:2]
            d = d.replace(hour=int(hh), minute=int(mm))
        except ValueError:
            pass
    return d


def parse_results_csv(text: str, league: str, season: str) -> list[dict]:
    rows = []
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    for r in reader:
        if not r.get("HomeTeam") or r.get("FTHG") in (None, ""):
            continue
        d = _parse_date(r.get("Date", ""))
        if d is None:
            continue
        rows.append(dict(
            league=league, season=season, date=d,
            home=r["HomeTeam"].strip(), away=r["AwayTeam"].strip(),
            fthg=_i(r, "FTHG"), ftag=_i(r, "FTAG"),
            hc=_i(r, "HC"), ac=_i(r, "AC"), hy=_i(r, "HY"), ay=_i(r, "AY"),
            hr=_i(r, "HR"), ar=_i(r, "AR"),
            odds_h=_f(r, "AvgH", "BbAvH", "B365H", "PSH"),
            odds_d=_f(r, "AvgD", "BbAvD", "B365D", "PSD"),
            odds_a=_f(r, "AvgA", "BbAvA", "B365A", "PSA"),
            odds_o25=_f(r, "Avg>2.5", "BbAv>2.5", "B365>2.5", "P>2.5"),
            odds_u25=_f(r, "Avg<2.5", "BbAv<2.5", "B365<2.5", "P<2.5"),
        ))
    return rows


def fetch_text(url: str) -> str | None:
    try:
        r = httpx.get(url, headers=HEADERS, timeout=30, follow_redirects=True)
        if r.status_code == 200 and r.text.strip():
            return r.content.decode("utf-8-sig", errors="replace")
        log.warning("GET %s -> %s", url, r.status_code)
    except httpx.HTTPError as e:
        log.warning("GET %s falhou: %s", url, e)
    return None


def upsert_matches(session, rows: list[dict]) -> int:
    if not rows:
        return 0
    league = rows[0]["league"]
    existing = {
        (m.date.date(), m.home, m.away): m
        for m in session.scalars(select(Match).where(Match.league == league, Match.season == rows[0]["season"]))
    }
    new = 0
    for r in rows:
        k = (r["date"].date(), r["home"], r["away"])
        m = existing.get(k)
        if m is None:
            session.add(Match(**r))
            new += 1
        else:
            for f in ("fthg", "ftag", "odds_h", "odds_d", "odds_a", "odds_o25", "odds_u25"):
                setattr(m, f, r[f])
    return new


def update_history(session, leagues, today: date, seasons_back: int = 1, logf=print) -> int:
    """Descarrega a época atual (e anteriores, se pedido) de cada liga."""
    total = 0
    for code in previous_seasons(today, seasons_back + 1):
        for lg in leagues:
            url = f"{config.DATA_BASE_URL}/mmz4281/{code}/{lg}.csv"
            text = fetch_text(url)
            if not text:
                continue
            rows = parse_results_csv(text, lg, code)
            n = upsert_matches(session, rows)
            total += n
            logf(f"Histórico {lg} {code}: {len(rows)} jogos ({n} novos)")
        session.commit()
    return total


def league_teams(session, league: str) -> list[str]:
    rows = session.execute(
        select(Match.home).where(Match.league == league).order_by(Match.date.desc()).limit(800)
    ).scalars().all()
    return sorted(set(rows))


def fixture_key(league: str, kickoff: datetime, home: str, away: str) -> str:
    return f"{league}|{kickoff:%Y-%m-%d}|{home}|{away}"


# ---------------------------------------------------------------- fixtures.csv
def fixtures_from_csv(session, leagues, today: date, days: int, logf=print) -> list[dict]:
    text = fetch_text(f"{config.DATA_BASE_URL}/fixtures.csv")
    if not text:
        logf("fixtures.csv indisponível")
        return []
    out = []
    end = today + timedelta(days=days)
    for r in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        lg = (r.get("Div") or "").strip()
        if lg not in leagues:
            continue
        d = _parse_date(r.get("Date", ""), r.get("Time"))
        if d is None or not (today <= d.date() <= end):
            continue
        ko = d.replace(tzinfo=UK).astimezone(timezone.utc).replace(tzinfo=None)
        odds = {
            "H": _f(r, "AvgH", "B365H", "PSH"), "D": _f(r, "AvgD", "B365D", "PSD"),
            "A": _f(r, "AvgA", "B365A", "PSA"),
            "O25": _f(r, "Avg>2.5", "B365>2.5", "P>2.5"), "U25": _f(r, "Avg<2.5", "B365<2.5", "P<2.5"),
            "maxH": _f(r, "MaxH"), "maxD": _f(r, "MaxD"), "maxA": _f(r, "MaxA"),
        }
        out.append(dict(league=lg, kickoff=ko, home=r["HomeTeam"].strip(), away=r["AwayTeam"].strip(),
                        home_src=r["HomeTeam"].strip(), away_src=r["AwayTeam"].strip(),
                        source="football-data", api_id=None, status="NS",
                        odds={k: v for k, v in odds.items() if v}))
    logf(f"fixtures.csv: {len(out)} jogos nos próximos {days} dias")
    return out


# ---------------------------------------------------------------- API-Football
class ApiFootball:
    def __init__(self, key: str, max_calls: int, logf=print):
        self.key = key
        self.max_calls = max_calls
        self.calls = 0
        self.logf = logf
        self.remaining = None

    def get(self, path: str, params: dict) -> dict | None:
        if self.calls >= self.max_calls:
            self.logf("API-Football: limite de pedidos por execução atingido")
            return None
        self.calls += 1
        try:
            r = httpx.get(f"{config.API_FOOTBALL_BASE}{path}", params=params,
                          headers={"x-apisports-key": self.key, **HEADERS}, timeout=30)
        except httpx.HTTPError as e:
            self.logf(f"API-Football erro de rede: {e}")
            return None
        self.remaining = r.headers.get("x-ratelimit-requests-remaining", self.remaining)
        if r.status_code != 200:
            self.logf(f"API-Football {path} -> HTTP {r.status_code}")
            return None
        data = r.json()
        errs = data.get("errors")
        if errs:
            self.logf(f"API-Football {path} {params}: {errs}")
            return None
        return data


FINISHED = {"FT", "AET", "PEN"}


def fixtures_from_api(session, leagues, today: date, days: int, logf=print) -> tuple[list[dict], ApiFootball | None]:
    if not config.API_FOOTBALL_KEY:
        return [], None
    api = ApiFootball(config.API_FOOTBALL_KEY, config.API_FOOTBALL_MAX_CALLS, logf)
    id_to_code = {config.API_FOOTBALL_LEAGUE_IDS[c]: c for c in leagues if c in config.API_FOOTBALL_LEAGUE_IDS}
    teams_cache = {lg: league_teams(session, lg) for lg in leagues}
    out = []
    # ontem (para resultados) + hoje + próximos dias: 1 pedido por dia (todas as ligas)
    for offset in range(-1, days + 1):
        d = today + timedelta(days=offset)
        data = api.get("/fixtures", {"date": d.isoformat(), "timezone": "UTC"})
        if not data:
            continue
        for item in data.get("response", []):
            lid = item["league"]["id"]
            if lid not in id_to_code:
                continue
            lg = id_to_code[lid]
            fx = item["fixture"]
            ko = datetime.fromisoformat(fx["date"].replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
            hs, as_ = item["teams"]["home"]["name"], item["teams"]["away"]["name"]
            home = match_team(hs, teams_cache[lg]) or hs
            away = match_team(as_, teams_cache[lg]) or as_
            status = fx["status"]["short"]
            goals = item.get("goals") or {}
            out.append(dict(league=lg, kickoff=ko, home=home, away=away, home_src=hs, away_src=as_,
                            source="api-football", api_id=fx["id"], status=status,
                            fthg=goals.get("home") if status in FINISHED else None,
                            ftag=goals.get("away") if status in FINISHED else None,
                            odds={}, season=item["league"]["season"]))
    logf(f"API-Football: {len(out)} jogos encontrados ({api.calls} pedidos)")
    # odds: 1 pedido por (liga, dia) com jogos por começar
    by_ld = {}
    for f in out:
        if f["status"] == "NS" and f["kickoff"].date() >= today:
            by_ld.setdefault((f["league"], f["kickoff"].date(), f["season"]), []).append(f)
    by_id = {f["api_id"]: f for f in out}
    for (lg, d, season), _ in sorted(by_ld.items(), key=lambda x: x[0][1]):
        page = 1
        while True:
            data = api.get("/odds", {"league": config.API_FOOTBALL_LEAGUE_IDS[lg], "season": season,
                                     "date": d.isoformat(), "page": page})
            if not data:
                break
            for item in data.get("response", []):
                f = by_id.get(item["fixture"]["id"])
                if f:
                    f["odds"] = average_odds(item.get("bookmakers", []))
            paging = data.get("paging") or {}
            if paging.get("current", 1) >= paging.get("total", 1):
                break
            page += 1
    for f in out:
        f.pop("season", None)
    return out, api


def _total_key(prefix: str, val: str, lines) -> str | None:
    parts = val.split()
    if len(parts) != 2 or parts[0] not in ("Over", "Under"):
        return None
    try:
        line = float(parts[1])
    except ValueError:
        return None
    if line not in lines:
        return None
    return f"{prefix}_{parts[0][0]}{line}"


def average_odds(bookmakers: list) -> dict:
    """Média e máximo das odds entre casas para 1X2, Over/Under 2.5 e Ambas Marcam."""
    acc: dict[str, list[float]] = {}
    for bm in bookmakers:
        for bet in bm.get("bets", []):
            name = (bet.get("name") or "").lower()
            for v in bet.get("values", []):
                val = str(v.get("value"))
                try:
                    odd = float(v.get("odd"))
                except (TypeError, ValueError):
                    continue
                key = None
                if name == "match winner":
                    key = {"Home": "H", "Draw": "D", "Away": "A"}.get(val)
                elif name == "goals over/under":
                    key = {"Over 2.5": "O25", "Under 2.5": "U25"}.get(val)
                elif name == "both teams score":
                    key = {"Yes": "BTTS_Y", "No": "BTTS_N"}.get(val)
                elif name in ("corners over under", "corners over/under", "total corners"):
                    key = _total_key("CRN", val, CORNER_LINES)
                elif name in ("cards over/under", "cards over under", "total cards", "yellow cards over/under"):
                    key = _total_key("CRD", val, CARD_LINES)
                if key:
                    acc.setdefault(key, []).append(odd)
    res = {}
    for k, vals in acc.items():
        res[k] = round(sum(vals) / len(vals), 3)
        res["max" + k] = max(vals)
    return res


def upsert_fixtures(session, rows: list[dict]) -> int:
    n = 0
    for r in rows:
        key = fixture_key(r["league"], r["kickoff"], r["home"], r["away"])
        f = session.scalar(select(Fixture).where(Fixture.key == key))
        if f is None:
            f = Fixture(key=key)
            session.add(f)
            n += 1
        for k, v in r.items():
            if k == "odds":
                if v:  # não apagar odds já conhecidas
                    f.odds = v
            elif v is not None or k not in ("fthg", "ftag"):
                setattr(f, k, v)
    session.commit()
    return n

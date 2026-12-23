"""Atualização automática: apostas das equipas mais fracas, histórico e banca.

Estado guardado em docs/data/bets.json (no GitHub, por isso nunca se perde).
"""
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .competitions import NAMES
from .model import combo_prob, fit_league, team_goal_bet
from .sources import LEAGUES, espn_games, results_history

BANK_START_DATE = "2026-12-21"   # início da banca
BANK_START = 100.0                # € iniciais
STAKES = [("", 5.0), ("2026-12-22", 10.0), ("2026-12-23", 5.0)]  # € por aposta simples, a partir de cada data
ODDS_FACTOR = 0.93                # odd estimada da casa = odd justa × 0.93 (margem típica)
MAX_PER_DAY = 10                  # só as apostas com maior probabilidade de cada dia
SHOW_HOUR = 18                    # as apostas de cada dia aparecem na app às 18h da véspera (hora de Portugal)
DAYS_AHEAD = 2                    # hoje + 2 dias


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def underdog_bet(lh: float, la: float) -> dict | None:
    """Aposta na equipa menos favorita: mais de 0.5 golos, com 0.80 a 1.30 golos esperados."""
    team, lam = ("H", lh) if lh < la else ("A", la)
    b = team_goal_bet(lam)
    if not b:
        return None
    return dict(b, team=team, lam=round(lam, 3))


def bet_won(side: str, line: float, goals: int) -> int:
    return int((goals > line) == (side == "O"))


def combo_bet(lh: float, la: float, rho: float, underdog: str) -> dict:
    """Apostas II: favorito ganha ou empata + ambas marcam (1X no caso da casa, X2 no caso de fora)."""
    fav = "A" if underdog == "H" else "H"
    p = combo_prob(lh, la, rho, fav)
    fair = round(1 / p, 3)
    return {"fav": fav, "p": round(p, 4), "fair_odds": fair,
            "odds": round(max(1.01, fair * ODDS_FACTOR), 2), "result": None}


def combo_won(fav: str, hg: int, ag: int) -> int:
    return int(hg >= 1 and ag >= 1 and (hg >= ag if fav == "H" else ag >= hg))


def local_day(kickoff_iso: str) -> date:
    return datetime.fromisoformat(kickoff_iso).replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Europe/Lisbon")).date()


def limit_per_day(bets: dict, before: set, now: datetime):
    """Deixa no máximo MAX_PER_DAY apostas por dia (hora de Portugal), as de maior probabilidade.
    Depois das 18h da véspera (hora a que aparecem na app), as já escolhidas têm prioridade, para a lista não mudar.
    Jogos já começados ou terminados nunca são retirados e ocupam lugar."""
    days = {}
    for k, b in bets.items():
        days.setdefault(local_day(b["kickoff"]), []).append(k)
    for d, keys in days.items():
        free = [k for k in keys if bets[k].get("result") is None and datetime.fromisoformat(bets[k]["kickoff"]) > now]
        slots = max(0, MAX_PER_DAY - (len(keys) - len(free)))
        shown = datetime.combine(d - timedelta(days=1), time(SHOW_HOUR), ZoneInfo("Europe/Lisbon"))
        locked = before if now.replace(tzinfo=timezone.utc) >= shown else set()
        free.sort(key=lambda k: (k not in locked, -bets[k]["p"], bets[k]["kickoff"], k))
        for k in free[slots:]:
            del bets[k]


def load(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text())
    return {"bets": {}}


def update(state: dict, today: date | None = None, log=print, history_fn=results_history, games_fn=espn_games, extra_fn=None) -> dict:
    now = utcnow()
    today = today or now.date()
    bets = state.setdefault("bets", {})
    before = set(bets)
    start = date.fromisoformat(BANK_START_DATE)

    # 1) histórico de resultados para treinar o modelo
    hist = {lg: history_fn(lg, today) for lg in LEAGUES}
    teams = {lg: sorted({m["home"] for m in v} | {m["away"] for m in v}) for lg, v in hist.items()}
    log("Histórico: " + ", ".join(f"{lg} {len(v)}" for lg, v in hist.items()))

    # 2) jogos: dias com apostas por resolver + desde o início da banca (1.ª vez) + hoje..hoje+2
    pending_days = {date.fromisoformat(b["kickoff"][:10]) for b in bets.values() if b.get("result") is None}
    # apostas anteriores à criação do separador Apostas II: ir buscar o jogo para as completar
    pending_days |= {date.fromisoformat(b["kickoff"][:10]) for b in bets.values()
                     if "combo" not in b and b.get("result") != -1}
    first = not bets
    days = set(pending_days) | {today + timedelta(days=i) for i in range(-1, DAYS_AHEAD + 1)}
    if first:
        days |= {start + timedelta(days=i) for i in range((today - start).days + 1)}
    games = games_fn(teams, sorted(d for d in days if d >= start))
    log(f"Jogos ESPN: {len(games)}")

    # 3) 2.as divisões, taças, provas europeias e seleções (uma falha aqui não afeta os campeonatos)
    extra = None
    if extra_fn:
        try:
            extra = extra_fn(today, log=log)
            games = games + [g for g in extra.games if g["kickoff"].date() >= start]
        except Exception as e:  # noqa: BLE001
            log(f"Competições extra indisponíveis: {e!r}")

    models = {}

    def model_for(lg, ref):
        k = (lg, ref.date() if isinstance(ref, datetime) else ref)
        if k not in models:
            models[k] = fit_league(hist[lg], lg, datetime.combine(k[1], datetime.min.time()) if not isinstance(ref, datetime) else ref)
        return models[k]

    def predict(g, ref):
        """(golos casa, golos fora, rho) ou None se faltarem dados de alguma equipa."""
        if g["league"] not in LEAGUES:
            return extra.predict(g, ref if isinstance(ref, datetime) else datetime.combine(ref, datetime.min.time()))
        lm = model_for(g["league"], ref)
        if not lm or g["home"] not in lm.attack or g["away"] not in lm.attack:
            return None
        lh, la, _ = lm.lambdas(g["home"], g["away"])
        return lh, la, lm.rho

    for g in games:
        key = g["id"]
        b = bets.get(key)
        ko = g["kickoff"]
        if g["finished"]:
            if b is None and first and ko.date() >= start:
                # reconstruir apostas passadas (modelo só com jogos anteriores a esse dia)
                pr = predict(g, ko.date())
                nb = underdog_bet(*pr[:2]) if pr else None
                if nb:
                    b = bets[key] = _new_bet(g, nb)
                    b["combo"] = combo_bet(*pr, nb["team"])
            if b is not None and b.get("result") is None and g["hg"] is not None:
                goals = g["hg"] if b["team"] == "H" else g["ag"]
                b["goals"], b["score"] = goals, f"{g['hg']}-{g['ag']}"
                b["result"] = bet_won(b["side"], b["line"], goals)
                if g.get("extra_time"):
                    b["extra_time"] = True
            if b is not None and "combo" not in b and b.get("result") != -1:
                # calculada depois do jogo, mas com o modelo só com jogos anteriores a esse dia
                pr = predict(g, ko.date())
                if pr:
                    b["combo"] = dict(combo_bet(*pr, b["team"]), retro=True)
            if b is not None and "combo" in b and b["combo"]["result"] is None and g["hg"] is not None:
                b["combo"]["result"] = combo_won(b["combo"]["fav"], g["hg"], g["ag"])
            continue
        if g["started"] or ko <= now:
            continue  # aposta congelada a partir do início do jogo
        if ko.date() > today + timedelta(days=DAYS_AHEAD):
            continue
        pr = predict(g, now)
        if not pr:
            continue
        nb = underdog_bet(*pr[:2])
        if nb:
            bets[key] = _new_bet(g, nb)
            bets[key]["combo"] = combo_bet(*pr, nb["team"])
        elif key in bets and bets[key].get("result") is None:
            del bets[key]
    limit_per_day(bets, before, now)
    # jogos adiados há mais de 7 dias: anular
    for b in bets.values():
        if b.get("result") is None and datetime.fromisoformat(b["kickoff"]) < now - timedelta(days=7):
            b["result"] = -1
            if "combo" in b:
                b["combo"]["result"] = -1
    state["updated_at"] = now.isoformat() + "Z"
    state["bank"] = bank(bets)
    return state


def _new_bet(g: dict, nb: dict) -> dict:
    team_name = g["home_name"] if nb["team"] == "H" else g["away_name"]
    return {"id": g["id"], "league": g["league"], "country": LEAGUES[g["league"]][0] if g["league"] in LEAGUES else NAMES[g["league"]],
            "kickoff": g["kickoff"].isoformat(), "home": g["home_name"], "away": g["away_name"],
            "team": nb["team"], "team_name": team_name, "line": nb["line"], "side": nb["side"],
            "lam": nb["lam"], "p": nb["p"], "fair_odds": nb["fair_odds"],
            "odds": round(max(1.01, nb["fair_odds"] * ODDS_FACTOR), 2),
            "stake": stake_for(g["kickoff"].isoformat()), "result": None, "goals": None, "score": None}


def stake_for(kickoff_iso: str) -> float:
    return [v for d, v in STAKES if d <= kickoff_iso[:10]][-1]


def bank(bets: dict) -> dict:
    settled = sorted((b for b in bets.values() if b.get("result") in (0, 1)), key=lambda b: b["kickoff"])
    bal, curve, wins = BANK_START, [], 0
    for b in settled:
        st = b.get("stake") or stake_for(b["kickoff"])
        profit = st * (b["odds"] - 1) if b["result"] == 1 else -st
        wins += b["result"]
        bal += profit
        curve.append({"date": b["kickoff"][:10], "balance": round(bal, 2)})
    n = len(settled)
    return {"start": BANK_START, "start_date": BANK_START_DATE, "stake": STAKES[-1][1], "odds_factor": ODDS_FACTOR,
            "balance": round(bal, 2), "profit": round(bal - BANK_START, 2), "bets": n, "wins": wins,
            "hit_rate": round(wins / n, 4) if n else None, "curve": curve}


def save(state: dict, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True))

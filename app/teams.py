"""Correspondência de nomes de equipas entre fontes (API-Football <-> football-data.co.uk)."""
import difflib
import re
import unicodedata

# nome normalizado da API -> nome football-data.co.uk
ALIASES = {
    "sporting cp": "Sp Lisbon", "sporting": "Sp Lisbon", "sporting lisbon": "Sp Lisbon",
    "braga": "Sp Braga", "sc braga": "Sp Braga", "vitoria guimaraes": "Guimaraes",
    "vitoria sc": "Guimaraes", "pacos ferreira": "Pacos Ferreira", "famalicao": "Famalicao",
    "estrela": "Estrela", "estrela amadora": "Estrela", "gil vicente": "Gil Vicente",
    "casa pia": "Casa Pia", "rio ave": "Rio Ave", "moreirense": "Moreirense",
    "manchester united": "Man United", "manchester city": "Man City",
    "wolverhampton wanderers": "Wolves", "wolves": "Wolves", "nottingham forest": "Nott'm Forest",
    "newcastle": "Newcastle", "newcastle united": "Newcastle", "tottenham": "Tottenham",
    "tottenham hotspur": "Tottenham", "brighton": "Brighton", "west ham": "West Ham",
    "leicester": "Leicester", "sheffield utd": "Sheffield United", "sheffield united": "Sheffield United",
    "sheffield wednesday": "Sheffield Weds", "queens park rangers": "QPR", "west brom": "West Brom",
    "atletico madrid": "Ath Madrid", "athletic club": "Ath Bilbao", "athletic bilbao": "Ath Bilbao",
    "real betis": "Betis", "celta vigo": "Celta", "rayo vallecano": "Vallecano",
    "real sociedad": "Sociedad", "espanyol": "Espanol", "deportivo alaves": "Alaves", "alaves": "Alaves",
    "bayern munchen": "Bayern Munich", "bayern munich": "Bayern Munich", "borussia dortmund": "Dortmund",
    "bayer leverkusen": "Leverkusen", "borussia monchengladbach": "M'gladbach",
    "eintracht frankfurt": "Ein Frankfurt", "1899 hoffenheim": "Hoffenheim", "vfb stuttgart": "Stuttgart",
    "vfl wolfsburg": "Wolfsburg", "1 fc koln": "FC Koln", "fc koln": "FC Koln", "mainz 05": "Mainz",
    "fsv mainz 05": "Mainz", "union berlin": "Union Berlin", "fc st pauli": "St Pauli",
    "werder bremen": "Werder Bremen", "rb leipzig": "RB Leipzig", "fc augsburg": "Augsburg",
    "sc freiburg": "Freiburg", "1 fc heidenheim": "Heidenheim", "hamburger sv": "Hamburg",
    "paris saint germain": "Paris SG", "psg": "Paris SG", "saint etienne": "St Etienne",
    "olympique marseille": "Marseille", "olympique lyonnais": "Lyon", "stade rennais": "Rennes",
    "inter": "Inter", "inter milan": "Inter", "ac milan": "Milan", "as roma": "Roma",
    "hellas verona": "Verona", "psv eindhoven": "PSV Eindhoven", "az alkmaar": "AZ Alkmaar",
    "fc twente": "Twente", "feyenoord": "Feyenoord", "ajax": "Ajax", "fc utrecht": "Utrecht",
    "go ahead eagles": "Go Ahead Eagles", "nec nijmegen": "Nijmegen", "sparta rotterdam": "Sparta Rotterdam",
    "club brugge kv": "Club Brugge", "club brugge": "Club Brugge", "royal antwerp": "Antwerp",
    "union st gilloise": "St. Gilloise", "kaa gent": "Gent", "rsc anderlecht": "Anderlecht",
    "galatasaray": "Galatasaray", "fenerbahce": "Fenerbahce", "besiktas": "Besiktas",
    "celtic": "Celtic", "rangers": "Rangers", "hearts": "Hearts", "hibernian": "Hibernian",
    "olympiakos piraeus": "Olympiakos", "olympiacos": "Olympiakos", "paok": "PAOK",
    "aek athens": "AEK", "panathinaikos": "Panathinaikos",
    # nomes usados pela ESPN
    "deportivo": "La Coruna", "deportivo la coruna": "La Coruna", "fc cologne": "FC Koln", "cologne": "FC Koln",
    "oh leuven": "Oud-Heverlee Leuven", "racing genk": "Genk", "krc genk": "Genk", "kvc westerlo": "Westerlo",
    "istanbul basaksehir": "Buyuksehyr", "basaksehir": "Buyuksehyr", "caykur rizespor": "Rizespor",
    "erzurum bb": "Erzurumspor", "amed sfk": "Amedspor", "corum fk": "Corum", "goztepe": "Goztep",
    "heart of midlothian": "Hearts", "brighton hove albion": "Brighton", "afc bournemouth": "Bournemouth",
    "real oviedo": "Oviedo", "racing santander": "Santander", "fc porto": "Porto", "sl benfica": "Benfica",
}

_STOP = {"fc", "cf", "sc", "ac", "afc", "sl", "sad", "club", "cd", "ud", "sd", "rc", "ss", "us",
         "as", "calcio", "sv", "vfl", "tsg", "bv", "ssc", "kv", "kaa", "rsc", "fk", "sk", "jk", "the", "de"}


def normalize(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _core(name: str) -> str:
    return " ".join(t for t in normalize(name).split() if t not in _STOP)


def match_team(name: str, candidates) -> str | None:
    """Devolve o nome canónico mais provável entre `candidates`, ou None."""
    candidates = list(candidates)
    if not candidates:
        return None
    if name in candidates:
        return name
    n = normalize(name)
    alias = ALIASES.get(n) or ALIASES.get(_core(name))
    if alias and alias in candidates:
        return alias
    norm_map = {normalize(c): c for c in candidates}
    if n in norm_map:
        return norm_map[n]
    core_map = {_core(c): c for c in candidates}
    core = _core(name)
    if core in core_map:
        return core_map[core]
    # contenção de tokens (ex: "Arouca" vs "FC Arouca")
    for c_core, c in core_map.items():
        if core and c_core and (core in c_core or c_core in core):
            return c
    best = difflib.get_close_matches(core, list(core_map), n=1, cutoff=0.72)
    return core_map[best[0]] if best else None

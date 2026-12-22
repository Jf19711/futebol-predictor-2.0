"""Configuração lida de variáveis de ambiente."""
import os

# Ligas do football-data.co.uk (código -> nome)
ALL_LEAGUES = {
    "P1": "Portugal - Liga Portugal",
    "E0": "Inglaterra - Premier League",
    "E1": "Inglaterra - Championship",
    "SP1": "Espanha - La Liga",
    "SP2": "Espanha - Segunda",
    "I1": "Itália - Serie A",
    "I2": "Itália - Serie B",
    "D1": "Alemanha - Bundesliga",
    "D2": "Alemanha - 2. Bundesliga",
    "F1": "França - Ligue 1",
    "F2": "França - Ligue 2",
    "N1": "Países Baixos - Eredivisie",
    "B1": "Bélgica - Pro League",
    "T1": "Turquia - Süper Lig",
    "SC0": "Escócia - Premiership",
    "G1": "Grécia - Super League",
}

DEFAULT_LEAGUES = "P1,E0,E1,SP1,I1,D1,F1,N1,B1,T1,SC0"

DATABASE_URL = os.getenv("DATABASE_URL", "").strip() or "sqlite:///./predictor.db"
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len("postgres://"):]
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len("postgresql://"):]

LEAGUES = [c.strip() for c in os.getenv("LEAGUES", DEFAULT_LEAGUES).split(",") if c.strip() in ALL_LEAGUES]
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
DATA_BASE_URL = os.getenv("DATA_BASE_URL", "https://www.football-data.co.uk")
# Margem mínima (valor esperado) para considerar uma oportunidade
MIN_EDGE = float(os.getenv("MIN_EDGE", "0.05"))
# Probabilidade mínima para um "palpite forte" quando não há odds
MIN_PROB_STRONG = float(os.getenv("MIN_PROB_STRONG", "0.70"))
# Corre a análise automaticamente ao arrancar se a última tiver mais de X horas
AUTO_RUN_HOURS = float(os.getenv("AUTO_RUN_HOURS", "20"))
TIMEZONE = os.getenv("TZ_DISPLAY", "Europe/Lisbon")

# --- API-Football (api-sports.io) ---
API_FOOTBALL_KEY = os.getenv("API_FOOTBALL_KEY", "").strip()
API_FOOTBALL_BASE = os.getenv("API_FOOTBALL_BASE", "https://v3.football.api-sports.io")
# Máximo de pedidos por execução (plano grátis = 100/dia)
API_FOOTBALL_MAX_CALLS = int(os.getenv("API_FOOTBALL_MAX_CALLS", "40"))
# Código football-data.co.uk -> id da liga no API-Football
API_FOOTBALL_LEAGUE_IDS = {
    "P1": 94, "E0": 39, "E1": 40, "SP1": 140, "SP2": 141, "I1": 135, "I2": 136,
    "D1": 78, "D2": 79, "F1": 61, "F2": 62, "N1": 88, "B1": 144, "T1": 203,
    "SC0": 179, "G1": 197,
}
DAYS_AHEAD = int(os.getenv("DAYS_AHEAD", "7"))
DAYS_BACK = int(os.getenv("DAYS_BACK", "14"))  # resultados recentes (reconstruir histórico)

# --- Estratégia "golos esperados por equipa" (separador Apostas) ---
STRAT_MARGIN = float(os.getenv("STRAT_MARGIN", "0.1"))   # distância mínima entre golos esperados e a linha
STRAT_P_MIN = float(os.getenv("STRAT_P_MIN", "0.45"))
STRAT_P_MAX = float(os.getenv("STRAT_P_MAX", "0.95"))
# Só a equipa menos favorita de cada jogo (a que tem menos golos esperados)
STRAT_UNDERDOG_ONLY = os.getenv("STRAT_UNDERDOG_ONLY", "1") == "1"

# --- ESPN (gratuito, sem chave): jogos futuros e resultados recentes ---
ESPN_BASE = os.getenv("ESPN_BASE", "https://site.api.espn.com/apis/site/v2/sports/soccer")
ESPN_LEAGUES = {
    "P1": "por.1", "E0": "eng.1", "E1": "eng.2", "SP1": "esp.1", "SP2": "esp.2", "I1": "ita.1", "I2": "ita.2",
    "D1": "ger.1", "D2": "ger.2", "F1": "fra.1", "F2": "fra.2", "N1": "ned.1", "B1": "bel.1", "T1": "tur.1",
    "SC0": "sco.1", "G1": "gre.1",
}

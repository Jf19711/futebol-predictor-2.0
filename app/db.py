"""Modelos da base de dados (SQLAlchemy). Funciona com SQLite ou PostgreSQL."""
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, Column, DateTime, Float, Integer, String, Text,
                        UniqueConstraint, create_engine, select)
from sqlalchemy.orm import declarative_base, sessionmaker

from . import config

connect_args = {"check_same_thread": False, "timeout": 30} if config.DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(config.DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
Base = declarative_base()


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Match(Base):
    """Jogo histórico já disputado (fonte: football-data.co.uk)."""
    __tablename__ = "matches"
    id = Column(Integer, primary_key=True)
    league = Column(String(8), index=True)
    season = Column(String(8), index=True)
    date = Column(DateTime, index=True)
    home = Column(String(64))
    away = Column(String(64))
    fthg = Column(Integer)
    ftag = Column(Integer)
    hc = Column(Integer, nullable=True)   # cantos
    ac = Column(Integer, nullable=True)
    hy = Column(Integer, nullable=True)   # amarelos
    ay = Column(Integer, nullable=True)
    hr = Column(Integer, nullable=True)   # vermelhos
    ar = Column(Integer, nullable=True)
    odds_h = Column(Float, nullable=True)
    odds_d = Column(Float, nullable=True)
    odds_a = Column(Float, nullable=True)
    odds_o25 = Column(Float, nullable=True)
    odds_u25 = Column(Float, nullable=True)
    __table_args__ = (UniqueConstraint("league", "date", "home", "away", name="uq_match"),)


class Fixture(Base):
    """Jogo futuro (ou recente) a analisar."""
    __tablename__ = "fixtures"
    id = Column(Integer, primary_key=True)
    key = Column(String(160), unique=True, index=True)
    league = Column(String(8), index=True)
    kickoff = Column(DateTime, index=True)  # UTC
    home = Column(String(64))   # nome canónico (football-data.co.uk)
    away = Column(String(64))
    home_src = Column(String(96))  # nome na fonte original
    away_src = Column(String(96))
    source = Column(String(24))
    api_id = Column(Integer, nullable=True)
    status = Column(String(16), default="NS")
    fthg = Column(Integer, nullable=True)
    ftag = Column(Integer, nullable=True)
    odds = Column(JSON, default=dict)  # {"H":..,"D":..,"A":..,"O25":..,"U25":..,"BTTS_Y":..,"BTTS_N":..}
    model = Column(JSON, default=dict)  # lambdas, etc.
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class Prediction(Base):
    """Prognóstico gerado pela app para um mercado/seleção de um jogo."""
    __tablename__ = "predictions"
    id = Column(Integer, primary_key=True)
    fixture_key = Column(String(160), index=True)
    league = Column(String(8), index=True)
    kickoff = Column(DateTime, index=True)
    home = Column(String(64))
    away = Column(String(64))
    market = Column(String(8))      # 1X2 | OU25 | BTTS
    selection = Column(String(8))   # H D A | O U | Y N
    p_model = Column(Float)
    p_market = Column(Float, nullable=True)
    p_final = Column(Float)
    fair_odds = Column(Float)
    odds = Column(Float, nullable=True)
    ev = Column(Float, nullable=True)
    is_pick = Column(Boolean, default=False, index=True)
    stake = Column(Float, default=0.0)  # fração de Kelly sugerida (0-1 da banca)
    result = Column(Integer, nullable=True)  # 1 ganhou, 0 perdeu, None por resolver
    settled_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow)
    model_version = Column(String(16), default="poisson-1")
    source = Column(String(12), default="live")  # live | backtest
    __table_args__ = (UniqueConstraint("fixture_key", "market", "selection", "source", name="uq_pred"),)


class StrategyBet(Base):
    """Aposta da estratégia "golos esperados por equipa" (separador Apostas)."""
    __tablename__ = "strategy_bets"
    id = Column(Integer, primary_key=True)
    fixture_key = Column(String(160), index=True)
    league = Column(String(8), index=True)
    kickoff = Column(DateTime, index=True)
    home = Column(String(64))
    away = Column(String(64))
    team = Column(String(1))        # H (casa) | A (fora)
    line = Column(Float)            # 0.5 | 1.5 | 2.5
    side = Column(String(1))        # O (mais) | U (menos)
    lam = Column(Float)             # golos esperados da equipa
    p = Column(Float)
    fair_odds = Column(Float)
    underdog = Column(Boolean, default=False)
    result = Column(Integer, nullable=True)  # 1 ganhou, 0 perdeu, -1 anulada
    goals = Column(Integer, nullable=True)
    settled_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("fixture_key", "team", name="uq_strat"),)


class Run(Base):
    __tablename__ = "runs"
    id = Column(Integer, primary_key=True)
    kind = Column(String(16), default="daily")
    started_at = Column(DateTime, default=utcnow)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String(16), default="running")
    log = Column(Text, default="")


class KV(Base):
    """Estado persistente (aprendizagem, último backtest, etc.)."""
    __tablename__ = "kv"
    key = Column(String(64), primary_key=True)
    value = Column(JSON)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


def init_db():
    Base.metadata.create_all(engine)


def kv_get(session, key, default=None):
    row = session.get(KV, key)
    return row.value if row else default


def kv_set(session, key, value):
    row = session.get(KV, key)
    if row:
        row.value = value
    else:
        session.add(KV(key=key, value=value))

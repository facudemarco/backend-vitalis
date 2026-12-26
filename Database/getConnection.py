import socket

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from dotenv import load_dotenv
import os
from sqlalchemy.ext.declarative import declarative_base

load_dotenv()

DATABASE_URL = (
    f"mysql+pymysql://{os.getenv('USER')}:{os.getenv('PASSWORD')}"
    f"@{os.getenv('HOST')}:{os.getenv('PORT')}/{os.getenv('DATABASE')}"
)

engine = create_engine(
    DATABASE_URL,
    # El servidor remoto cierra conexiones tras 20 s inactivas y reconectar
    # cuesta varios viajes de red. Se amplía solo para estas sesiones y se
    # reciclan antes de ese límite. El máximo total sigue siendo 15.
    connect_args={"init_command": "SET SESSION wait_timeout = 1800"},
    pool_size=10,
    max_overflow=5,
    pool_timeout=30,
    pool_recycle=1500,
    pool_use_lifo=True,
    pool_pre_ping=True
)


@event.listens_for(engine, "connect")
def _keep_idle_connection_alive(dbapi_connection, _record):
    """Detecta en ~2 min un corte de red silencioso mientras está inactiva."""
    sock = getattr(dbapi_connection, "_sock", None)
    if isinstance(sock, socket.socket) and hasattr(socket, "TCP_KEEPIDLE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 60)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 15)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 4)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def getConnection():

    try:
        db = SessionLocal()
        return db
    except Exception as e:
        print(f"Error connecting to database: {e}")
        return None

def getConnectionForLogin():
    try:
        db = SessionLocal()
        return db
    except Exception as e:
        print(f"Error connecting to database: {e}")
        return None

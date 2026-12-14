"""
Connexion SQL Server via pyodbc (lecture seule) pour BestPrice.
Lit la configuration depuis ../bdd2.txt et gère un repli automatique sur localhost
si le serveur distant indiqué dans bdd2.txt n'est pas joignable.
"""
from __future__ import annotations

import json
import re
import socket
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pyodbc

from paths import app_data_dir, find_bdd2

_DRIVER = "ODBC Driver 17 for SQL Server"
_FALLBACK_SERVERS = (r"localhost\SQLEXPRESS", r"localhost\SQLXPERT2019")

_lock = threading.Lock()
_local = threading.local()
_active_cfg: dict[str, Any] | None = None
_resolved_server: str | None = None
_is_fallback: bool = False


def load_bdd2_config(path: Path | None = None) -> dict[str, Any]:
    """Parse le fichier bdd2.txt et retourne {server, database, username, password}."""
    target = path or find_bdd2()
    cfg = {
        "server": r"localhost\SQLEXPRESS",
        "database": "XPERTPHARM5_7091_BOURENANE_RE",
        "username": "sa",
        "password": "",
    }
    if target is None or not target.exists():
        return cfg

    text = target.read_text(encoding="utf-8", errors="ignore")
    mapping = {
        "SQL_SERVER": "server",
        "SQL_DB": "database",
        "SQL_USER": "username",
        "SQL_PASSWORD": "password",
    }
    for key, dest in mapping.items():
        m = re.search(rf'{key}\s*=\s*"([^"]*)"', text)
        if m:
            cfg[dest] = m.group(1).strip()
    return cfg


def get_active_config() -> dict[str, Any]:
    """Retourne une copie de la configuration active (avec serveur résolu le cas échéant)."""
    with _lock:
        if _active_cfg is None:
            cfg = load_bdd2_config()
        else:
            cfg = dict(_active_cfg)
        return {
            **cfg,
            "resolved_server": _resolved_server or cfg["server"],
            "is_fallback": _is_fallback,
        }


def _cache_path() -> Path:
    return app_data_dir() / "conn_cache.json"


def _cache_key(cfg: dict[str, Any]) -> str:
    host = socket.gethostname().lower()
    return f"{host}|{cfg.get('server', '').lower()}|{cfg.get('database', '').lower()}"


def _read_cached_server(cfg: dict[str, Any]) -> str | None:
    try:
        if not _cache_path().exists():
            return None
        data = json.loads(_cache_path().read_text(encoding="utf-8"))
        entry = data.get(_cache_key(cfg))
        if isinstance(entry, dict):
            return entry.get("resolved_server") or None
    except Exception:
        return None
    return None


def _write_cached_server(cfg: dict[str, Any], resolved_server: str) -> None:
    try:
        data = {}
        if _cache_path().exists():
            try:
                data = json.loads(_cache_path().read_text(encoding="utf-8"))
            except Exception:
                data = {}
        data[_cache_key(cfg)] = {"resolved_server": resolved_server}
        _cache_path().write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def _clear_cache() -> None:
    try:
        if _cache_path().exists():
            _cache_path().unlink()
    except Exception:
        pass


def set_active_config(cfg: dict[str, Any]) -> None:
    """Met à jour la configuration active et réinitialise la résolution/connexion."""
    global _active_cfg, _resolved_server, _is_fallback
    with _lock:
        _active_cfg = {
            "server": cfg.get("server", "").strip(),
            "database": cfg.get("database", "").strip(),
            "username": cfg.get("username", "").strip(),
            "password": cfg.get("password", ""),
        }
        _resolved_server = None
        _is_fallback = False
    _clear_cache()
    reset_connection()


def _build_conn_string(server: str, database: str, username: str, password: str) -> str:
    return (
        f"DRIVER={{{_DRIVER}}};"
        f"SERVER={server};"
        f"DATABASE={database};"
        f"UID={username};"
        f"PWD={password};"
        "TrustServerCertificate=yes;"
    )


def _open_readonly(server: str, cfg: dict[str, Any], timeout: int = 5) -> pyodbc.Connection:
    conn_str = _build_conn_string(server, cfg["database"], cfg["username"], cfg["password"])
    conn = pyodbc.connect(conn_str, autocommit=True, timeout=timeout)
    cur = conn.cursor()
    cur.execute("SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED")
    cur.close()
    return conn


def _connect_with_fallback(cfg: dict[str, Any]) -> tuple[pyodbc.Connection, str, bool]:
    """Tente le serveur caché (s'il existe), puis le serveur configuré et les instances locales."""
    primary = cfg["server"]
    cached = _read_cached_server(cfg)

    candidates: list[str] = []
    for srv in (cached, primary, *_FALLBACK_SERVERS):
        if srv and srv.lower() not in {c.lower() for c in candidates}:
            candidates.append(srv)

    last_err: Exception | None = None
    for srv in candidates:
        try:
            is_primary = srv.lower() == primary.lower()
            timeout = 3 if (is_primary and cached is None) else 5
            conn = _open_readonly(srv, cfg, timeout=timeout)
            _write_cached_server(cfg, srv)
            return conn, srv, (not is_primary)
        except pyodbc.Error as exc:
            last_err = exc
    raise RuntimeError(
        f"Impossible de se connecter à SQL Server ({', '.join(candidates)}) : {last_err}"
    )


def get_connection() -> pyodbc.Connection:
    """Retourne une connexion thread-local prête en lecture seule."""
    global _active_cfg, _resolved_server, _is_fallback
    conn = getattr(_local, "conn", None)
    if conn is not None:
        return conn

    with _lock:
        if _active_cfg is None:
            _active_cfg = load_bdd2_config()
        cfg = dict(_active_cfg)
        known_server = _resolved_server

    if known_server:
        try:
            conn = _open_readonly(known_server, cfg, timeout=8)
            _local.conn = conn
            return conn
        except pyodbc.Error:
            pass

    conn, resolved, fallback = _connect_with_fallback(cfg)
    with _lock:
        _resolved_server = resolved
        _is_fallback = fallback
    _local.conn = conn
    return conn


def reset_connection() -> None:
    """Ferme la connexion du thread courant."""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
    _local.conn = None


def test_connection(server: str, database: str, username: str, password: str) -> tuple[bool, str]:
    """Teste une connexion explicite sans repli automatique."""
    try:
        conn_str = _build_conn_string(server.strip(), database.strip(), username.strip(), password)
        conn = pyodbc.connect(conn_str, timeout=5)
        cur = conn.cursor()
        cur.execute("SELECT @@SERVERNAME, DB_NAME()")
        row = cur.fetchone()
        cur.close()
        conn.close()
        info = f"{row[0]} / {row[1]}" if row else f"{server} / {database}"
        return True, f"Connexion réussie ({info})."
    except pyodbc.Error as exc:
        return False, str(exc)


def _coerce_params(params: list[Any] | tuple[Any, ...]) -> list[Any]:
    result = []
    for p in params:
        if isinstance(p, datetime):
            result.append(p)
        elif isinstance(p, date):
            result.append(datetime(p.year, p.month, p.day))
        elif isinstance(p, str) and len(p) == 10 and p[4] == "-" and p[7] == "-":
            try:
                result.append(datetime.strptime(p, "%Y-%m-%d"))
            except ValueError:
                result.append(p)
        else:
            result.append(p)
    return result


def execute_query(sql: str, params: list[Any] | tuple[Any, ...] | None = None) -> list[dict[str, Any]]:
    """Exécute une requête SELECT et retourne une liste de dictionnaires."""
    for attempt in range(2):
        try:
            conn = get_connection()
            cur = conn.cursor()
            if params:
                cur.execute(sql, _coerce_params(params))
            else:
                cur.execute(sql)
            cols = [col[0] for col in cur.description]
            rows = [dict(zip(cols, row)) for row in cur.fetchall()]
            cur.close()
            return rows
        except Exception as exc:
            reset_connection()
            if attempt == 1:
                raise RuntimeError(f"Erreur SQL : {exc}") from exc
    return []


def execute_prepared(
    prep_sql: str,
    prep_params: list[Any] | tuple[Any, ...] | None,
    sql: str,
    params: list[Any] | tuple[Any, ...] | None = None,
) -> list[dict[str, Any]]:
    """
    Exécute `prep_sql` (ex. SELECT ... INTO #temp) puis `sql` dans UN SEUL lot SQL : une table
    temporaire créée par une requête paramétrée n'existe que dans la portée de ce lot.
    Retourne les lignes du dernier SELECT.
    """
    full_sql = prep_sql.rstrip().rstrip(";") + ";\n" + sql
    all_params = list(prep_params or []) + list(params or [])
    for attempt in range(2):
        try:
            conn = get_connection()
            cur = conn.cursor()
            if all_params:
                cur.execute(full_sql, _coerce_params(all_params))
            else:
                cur.execute(full_sql)
            while cur.description is None and cur.nextset():
                pass
            cols = [col[0] for col in cur.description]
            rows = [dict(zip(cols, row)) for row in cur.fetchall()]
            cur.close()
            return rows
        except Exception as exc:
            reset_connection()
            if attempt == 1:
                raise RuntimeError(f"Erreur SQL : {exc}") from exc
    return []

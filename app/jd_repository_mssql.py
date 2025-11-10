# app/jd_repository_mssql.py
from __future__ import annotations
import os
from dataclasses import dataclass
from typing import List, Optional
from pathlib import Path

import pyodbc
from dotenv import load_dotenv

# Load .env defensively (works whether uvicorn set CWD to project root or /app)
load_dotenv()  # current directory
ROOT_ENV = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(ROOT_ENV, override=True)

@dataclass
class JDRow:
    id: int
    title: str
    text: str

def _required(name: str) -> str:
    val = os.getenv(name)
    if not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val

def _cnxn():
    driver = os.getenv("MSSQL_DRIVER", "{ODBC Driver 18 for SQL Server}")
    server = _required("MSSQL_SERVER")
    db     = _required("MSSQL_DB")
    user   = _required("MSSQL_USER")
    pwd    = _required("MSSQL_PASSWORD")

    conn_str = (
        f"DRIVER={driver};SERVER={server};DATABASE={db};"
        f"UID={user};PWD={pwd};Encrypt=yes;TrustServerCertificate=yes;"
    )
    return pyodbc.connect(conn_str, timeout=10)

def _cols():
    table     = os.getenv("JD_TABLE", "Jobs")
    id_col    = os.getenv("JD_ID_COL", "job_id")
    title_col = os.getenv("JD_TITLE_COL", "title")
    text_col  = os.getenv("JD_TEXT_COL", "description")
    return table, id_col, title_col, text_col

def fetch_jds(limit: int = 20, offset: int = 0, search: Optional[str] = None) -> List[JDRow]:
    table, id_col, title_col, text_col = _cols()
    like = f"%{search}%" if search else None
    sql = f"""
    SELECT {id_col} AS id, {title_col} AS title, {text_col} AS text
    FROM {table}
    {"WHERE "+title_col+" LIKE ? OR "+text_col+" LIKE ?" if like else ""}
    ORDER BY {id_col} DESC
    OFFSET ? ROWS FETCH NEXT ? ROWS ONLY;
    """
    params = ([like, like] if like else []) + [offset, limit]
    with _cnxn() as cn:
        cur = cn.cursor()
        cur.execute(sql, params)
        return [JDRow(int(r.id), str(r.title or ""), str(r.text or "")) for r in cur.fetchall()]

def fetch_jd_by_id(jd_id: int) -> Optional[JDRow]:
    table, id_col, title_col, text_col = _cols()
    sql = f"SELECT {id_col} AS id, {title_col} AS title, {text_col} AS text FROM {table} WHERE {id_col} = ?;"
    with _cnxn() as cn:
        cur = cn.cursor()
        cur.execute(sql, (jd_id,))
        r = cur.fetchone()
        return None if not r else JDRow(int(r.id), str(r.title or ""), str(r.text or ""))

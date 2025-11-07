
"""
jd_repository_mssql.py
Lightweight MSSQL repository for fetching Job Descriptions (JDs).

Environment variables (put these in .env or your deployment settings):
- MSSQL_SERVER="ghtiouthinid.eastus.cloudapp.azure.com,14896"
- MSSQL_DB="Recruitment_Platform"
- MSSQL_USER="dev-portal-admin"
- MSSQL_PASSWORD="$Pam*rep@25"

Optional (override defaults):
- JD_TABLE="JobDescriptions"                # your table name
- JD_ID_COL="id"                            # integer PK
- JD_TITLE_COL="title"                      # title column
- JD_TEXT_COL="text"                        # long text/description column
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Optional

import pyodbc


@dataclass
class JDRow:
    id: int
    title: str
    text: str


def _cnxn():
    server = os.getenv("MSSQL_SERVER", "ghtiouthinid.eastus.cloudapp.azure.com,14896")
    db = os.getenv("MSSQL_DB", "Recruitment_Platform")
    user = os.getenv("MSSQL_USER", "dev-portal-admin")
    pwd = os.getenv("MSSQL_PASSWORD", "$Pam*rep@25")

    # Typical ODBC Driver name for Windows/Linux. Adjust if needed.
    driver = os.getenv("MSSQL_DRIVER", "{ODBC Driver 17 for SQL Server}")
    conn_str = (
        f"DRIVER={driver};SERVER={server};DATABASE={db};UID={user};PWD={pwd};Encrypt=no;TrustServerCertificate=yes;"
    )
    return pyodbc.connect(conn_str, timeout=10)


def _cols():
    table = os.getenv("JD_TABLE", "JobDescriptions")
    id_col = os.getenv("JD_ID_COL", "id")
    title_col = os.getenv("JD_TITLE_COL", "title")
    text_col = os.getenv("JD_TEXT_COL", "text")
    return table, id_col, title_col, text_col


def fetch_jds(limit: int = 20, offset: int = 0, search: Optional[str] = None) -> List[JDRow]:
    """
    Returns a list of JDRow. For search, uses a simple LIKE on title/text.
    """
    table, id_col, title_col, text_col = _cols()
    like = None
    if search:
        like = f"%{search}%"
    sql = f"""
    SELECT {id_col} AS id, {title_col} AS title, {text_col} AS text
    FROM {table}
    {"WHERE "+title_col+" LIKE ? OR "+text_col+" LIKE ?" if like else ""}
    ORDER BY {id_col} DESC
    OFFSET ? ROWS FETCH NEXT ? ROWS ONLY;
    """
    params = []
    if like:
        params.extend([like, like])
    params.extend([offset, limit])

    with _cnxn() as cn:
        cur = cn.cursor()
        cur.execute(sql, params)
        rows = []
        for r in cur.fetchall():
            rows.append(JDRow(int(r.id), str(r.title or ""), str(r.text or "")))
        return rows


def fetch_jd_by_id(jd_id: int) -> Optional[JDRow]:
    table, id_col, title_col, text_col = _cols()
    sql = f"SELECT {id_col} AS id, {title_col} AS title, {text_col} AS text FROM {table} WHERE {id_col} = ?;"
    with _cnxn() as cn:
        cur = cn.cursor()
        cur.execute(sql, (jd_id,))
        r = cur.fetchone()
        if not r:
            return None
        return JDRow(int(r.id), str(r.title or ""), str(r.text or ""))

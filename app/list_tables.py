# app/list_tables.py
import os
import pyodbc
from dotenv import load_dotenv

# Load .env from project root
load_dotenv()

driver = os.getenv("MSSQL_DRIVER") or "{ODBC Driver 18 for SQL Server}"
server = os.getenv("MSSQL_SERVER")
db     = os.getenv("MSSQL_DB")
user   = os.getenv("MSSQL_USER")
pwd    = os.getenv("MSSQL_PASSWORD")

cs = (
    f"DRIVER={driver};"
    f"SERVER={server};"
    f"DATABASE={db};"
    f"UID={user};"
    f"PWD={pwd};"
    f"Encrypt=yes;TrustServerCertificate=yes;"
)

print("\nConnecting with:")
print(cs)

with pyodbc.connect(cs, timeout=10) as cn:
    cur = cn.cursor()

    print("\n=== ALL TABLES ===")
    tables = [row.TABLE_NAME for row in cur.execute(
        "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE='BASE TABLE' ORDER BY 1"
    )]
    for t in tables:
        print(" -", t)

    print("\n=== COLUMN DETAILS PER TABLE ===")
    for t in tables:
        print(f"\n--- {t} ---")
        for row in cur.execute("""
            SELECT COLUMN_NAME, DATA_TYPE
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME = ?
            ORDER BY ORDINAL_POSITION
        """, t):
            print(f"   {row.COLUMN_NAME} ({row.DATA_TYPE})")

    print("\n=== LIKELY JD TABLE COLUMNS ===")
    sql = """
    SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE
    FROM INFORMATION_SCHEMA.COLUMNS
    WHERE COLUMN_NAME IN ('id','jd_id','JDID','JobID','title','job_title','text','description','details')
    ORDER BY TABLE_NAME, COLUMN_NAME
    """
    for row in cur.execute(sql):
        print(f" {row.TABLE_NAME}: {row.COLUMN_NAME} ({row.DATA_TYPE})")

# inspect_schema.py
import pyodbc

server = "ghtiouthinid.eastus.cloudapp.azure.com,14896"
database = "Recruitment_Platform"
username = "dev-portal-admin"
password = "$Pam*rep@25"
driver = "{ODBC Driver 18 for SQL Server}"

cn = pyodbc.connect(f"DRIVER={driver};SERVER={server};DATABASE={database};UID={username};PWD={password};TrustServerCertificate=yes")
cur = cn.cursor()

print("\nTop 30 tables:")
cur.execute("SELECT TOP 30 TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE='BASE TABLE' ORDER BY TABLE_NAME")
for (t,) in cur.fetchall():
    print("-", t)

print("\nColumns that look like JD text/title:")
cur.execute("""
SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE COLUMN_NAME LIKE '%title%' OR COLUMN_NAME LIKE '%desc%' OR COLUMN_NAME LIKE '%job%'
ORDER BY TABLE_NAME
""")
for row in cur.fetchall():
    print(f"- {row.TABLE_NAME} :: {row.COLUMN_NAME} ({row.DATA_TYPE})")

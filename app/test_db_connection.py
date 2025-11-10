import os, pyodbc

server = "ghtiouthinid.eastus.cloudapp.azure.com,14896"
database = "Recruitment_Platform"
username = "dev-portal-admin"
password = "$Pam*rep@25"
driver = "{ODBC Driver 18 for SQL Server}"

try:
    conn_str = f"DRIVER={driver};SERVER={server};DATABASE={database};UID={username};PWD={password};TrustServerCertificate=yes"
    conn = pyodbc.connect(conn_str, timeout=10)
    print("✅ Connected successfully!")

    cursor = conn.cursor()
    cursor.execute("SELECT TOP 1 * FROM INFORMATION_SCHEMA.TABLES")
    row = cursor.fetchone()
    print("First table:", row)
except Exception as e:
    print("❌ Connection failed:", e)

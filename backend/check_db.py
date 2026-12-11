import os
import sqlite3

print("File exists:", os.path.exists('test_integration.db'))
conn = sqlite3.connect('test_integration.db')
c = conn.cursor()
c.execute('SELECT name FROM sqlite_master WHERE type="table" ORDER BY name')
tables = c.fetchall()
for t in tables:
    print(t[0])
conn.close()
import sqlite3
conn = sqlite3.connect('test_integration.db')
c = conn.cursor()
c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
tables = c.fetchall()
print('Number of tables:', len(tables))
for t in tables:
    print(t[0])
conn.close()
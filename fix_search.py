# Test dulu sebelum update app
import sqlite3
conn = sqlite3.connect('ptsp_docs.db')

query = "gap jarak stator raw mill"

# Ekstrak frasa multi-kata dari query
import re
words = query.lower().split()
results = []
seen = set()

# 1. Coba frasa 3 kata
for i in range(len(words)-2):
    phrase = ' '.join(words[i:i+3])
    try:
        rows = conn.execute(
            'SELECT file_name, file_path, content FROM docs WHERE docs MATCH ? ORDER BY rank LIMIT 3',
            (f'"{phrase}"',)
        ).fetchall()
        for r in rows:
            if r[0] not in seen:
                seen.add(r[0])
                results.append(r)
                print(f'Frasa 3 kata "{phrase}": {r[0]}')
    except: pass

# 2. Coba frasa 2 kata
for i in range(len(words)-1):
    phrase = ' '.join(words[i:i+2])
    try:
        rows = conn.execute(
            'SELECT file_name, file_path, content FROM docs WHERE docs MATCH ? ORDER BY rank LIMIT 3',
            (f'"{phrase}"',)
        ).fetchall()
        for r in rows:
            if r[0] not in seen:
                seen.add(r[0])
                results.append(r)
                print(f'Frasa 2 kata "{phrase}": {r[0]}')
    except: pass

conn.close()
print(f'\nTotal hasil: {len(results)}')

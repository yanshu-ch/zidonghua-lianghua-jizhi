import sqlite3
from pathlib import Path

base = Path(__file__).resolve().parent
for name in ["数据/账号.db", "数据/用户/2.db"]:
    p = base / name
    print("==", p, p.exists())
    if not p.exists():
        continue
    con = sqlite3.connect(p)
    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        cols = [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')]
        print(" ", t, cols)
    con.close()

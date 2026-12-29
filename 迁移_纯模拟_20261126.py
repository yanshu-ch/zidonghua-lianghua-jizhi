"""一次性迁移：删除 demo 后门账号，把旧“兑换入”流水改成“模拟入金”，保留 dev 开发者号。

用法：
  python 迁移_纯模拟_20261126.py
幂等；重复运行只会看到 0 行变更。
"""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "数据"
ACC = DATA / "账号.db"
U1 = DATA / "用户" / "1.db"
U2 = DATA / "用户" / "2.db"
BACKUP = DATA / "_备份_20261126_纯模拟迁移"
STAMP = "20261126_0915"


def backup(p: Path) -> None:
    if not p.exists():
        return
    BACKUP.mkdir(parents=True, exist_ok=True)
    dst = BACKUP / f"{p.name}.{STAMP}.bak"
    if not dst.exists():
        shutil.copy2(p, dst)
        print(f"备份 {p.name} -> {dst}")


def main() -> None:
    for p in (ACC, U1, U2):
        backup(p)

    # 1) 账号库：删除 demo@local 及其会话/失败记录
    con = sqlite3.connect(ACC)
    con.execute("PRAGMA foreign_keys=ON")
    row = con.execute("SELECT id, email, plan, is_dev, disabled FROM users WHERE email='demo@local'").fetchone()
    if row:
        uid = row[0]
        con.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        con.execute("DELETE FROM login_fail WHERE email='demo@local'")
        con.execute("DELETE FROM users WHERE id=?", (uid,))
        con.commit()
        print(f"已删除 demo 用户 id={uid}")
    else:
        print("demo 用户不存在，跳过")

    # 2) 确保 dev 开发者号保留且为永久 Pro
    con.execute(
        "UPDATE users SET is_dev=1, plan='pro', plan_expire=NULL, disabled=0 WHERE email='dev@local'"
    )
    con.commit()
    dev = con.execute("SELECT id, email, plan, plan_expire, is_dev, disabled FROM users WHERE email='dev@local'").fetchone()
    print("dev 用户：", dev)
    users = con.execute("SELECT id, email, plan, is_dev, disabled FROM users ORDER BY id").fetchall()
    print("剩余用户：", users)
    con.close()

    # 3) 删除 demo 的 1.db（含 WAL/SHM）
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(U1) + suffix)
        if p.exists():
            p.unlink()
            print(f"删除 {p.name}")

    # 4) 2.db：旧“兑换入” -> “模拟入金” CNY 1:1
    con = sqlite3.connect(U2)
    before = con.execute("SELECT COUNT(*) FROM trade WHERE action='兑换入'").fetchone()[0]
    con.execute(
        """UPDATE trade SET action='模拟入金', currency='CNY', fx_rate=1.0,
               amount_ccy=amount_u, cny_value=amount_u
           WHERE action='兑换入'"""
    )
    con.commit()
    after = con.execute("SELECT COUNT(*) FROM trade WHERE action='兑换入'").fetchone()[0]
    print(f"兑换入 -> 模拟入金：{before} 行（剩余旧动作 {after} 行）")
    rows = con.execute(
        """SELECT action, COUNT(*), ROUND(SUM(amount_u),2), ROUND(SUM(amount_ccy),2)
           FROM trade GROUP BY action ORDER BY action"""
    ).fetchall()
    print("2.db 流水汇总：", rows)
    con.close()

    print("迁移完成。")


if __name__ == "__main__":
    main()

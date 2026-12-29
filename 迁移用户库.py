# -*- coding: utf-8 -*-
"""把旧版共享库 `数据/量化.db` 里的用户数据 (trade / paper_*) 迁移到各用户自己的库。

默认全部归到开发者账号（必须设置 JW_DEV_EMAIL）；迁完把旧表改名成 *_bak_migrated，保留备份。
"""
import os
import sqlite3
import sys

import 账号
import 用户库
import 历史库

DEV_EMAIL = (os.environ.get("JW_DEV_EMAIL") or "").strip()


def dev_user_id():
    if not DEV_EMAIL:
        raise SystemExit("请设置 JW_DEV_EMAIL=开发者账号邮箱后再迁移")
    conn = 账号.connect()
    try:
        row = conn.execute("SELECT id FROM users WHERE email=?", (DEV_EMAIL,)).fetchone()
        if not row:
            raise SystemExit(f"找不到账号：{DEV_EMAIL}")
        return int(row["id"])
    finally:
        conn.close()


def table_cols(conn, table):
    return [c[1] for c in conn.execute(f"PRAGMA table_info({table})").fetchall()]


def copy_table(src, dst, table):
    if not src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                       (table,)).fetchone():
        return 0
    cols = table_cols(src, table)
    if not cols:
        return 0
    rows = src.execute(f"SELECT * FROM {table}").fetchall()
    n = 0
    for r in rows:
        dst.execute(
            f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
            [r[c] for c in cols],
        )
        n += 1
    return n


def main():
    uid = dev_user_id()
    src = sqlite3.connect(历史库.DB_PATH)
    src.row_factory = sqlite3.Row
    dst = 用户库.connect(uid)
    counts = {}
    for t in ("trade", "paper_account", "paper_trade", "paper_equity"):
        counts[t] = copy_table(src, dst, t)
    dst.commit()
    dst.close()

    moved = []
    for t in ("trade", "paper_account", "paper_trade", "paper_equity"):
        if src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                       (t,)).fetchone():
            try:
                src.execute(f"ALTER TABLE {t} RENAME TO {t}_bak_migrated")
                moved.append(t)
            except sqlite3.Error as e:
                print("改名失败", t, e)
    src.commit()
    src.close()

    print(f"迁到用户 {uid}（{DEV_EMAIL}）：{counts}")
    print(f"旧表改名：{moved}")
    print("新库：", 用户库.db_path(uid))
    return 0


if __name__ == "__main__":
    sys.exit(main())

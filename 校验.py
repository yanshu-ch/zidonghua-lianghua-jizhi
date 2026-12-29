# -*- coding: utf-8 -*-
"""历史库自检：5 项检查 + 15 次模拟每日跑批。"""
import os
import sys
import json
import sqlite3
import datetime
import subprocess

import pandas as pd

from 历史库 import (BASE, DATA, DB_PATH, connect, init_db, compute_snapshots,
                    query_kline, query_snapshot, latest_snapshot, stats,
                    set_meta, get_meta)

PY = sys.executable
SCRATCH = os.path.join(DATA, "校验_模拟.db")
CFG = json.load(open(os.path.join(BASE, "配置.json"), "r", encoding="utf-8"))
POOL = CFG["股票池"]

fails = []


def ok(name, cond, detail=""):
    print(f"  [{'OK ' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        fails.append(name)


def main_db():
    return connect(DB_PATH)


# ---------------------------------------------------------------- 检查 1：结构
def check_schema():
    print("\n[1/5] 表结构")
    conn = main_db()
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    ok("4 张表齐全", {"instrument", "kline", "snapshot", "meta"} <= names,
       ",".join(sorted(names)))
    pk = {r[1] for r in conn.execute("PRAGMA table_info(kline)") if r[5]}
    ok("kline 主键 = (symbol,date)", pk == {"symbol", "date"}, str(sorted(pk)))
    pk2 = {r[1] for r in conn.execute("PRAGMA table_info(snapshot)") if r[5]}
    ok("snapshot 主键 = (symbol,date)", pk2 == {"symbol", "date"}, str(sorted(pk2)))
    idx = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    ok("日期/标的索引齐全",
       {"idx_kline_date", "idx_kline_symbol", "idx_snap_date", "idx_snap_symbol"} <= idx)
    ok("schema_version = 1", get_meta(conn, "schema_version") == "1",
       str(get_meta(conn, "schema_version")))
    conn.close()


# ---------------------------------------------------------------- 检查 2：幂等
def digest(conn):
    k = conn.execute("SELECT symbol, COUNT(*), ROUND(SUM(close), 6), MAX(date) "
                     "FROM kline GROUP BY symbol ORDER BY symbol").fetchall()
    s = conn.execute("SELECT symbol, COUNT(*), ROUND(SUM(close), 6), MAX(date) "
                     "FROM snapshot GROUP BY symbol ORDER BY symbol").fetchall()
    return [tuple(r) for r in k] + [tuple(r) for r in s]


def check_idempotent():
    print("\n[2/5] 幂等（再跑 2 遍入库）")
    conn = main_db()
    before = digest(conn)
    conn.close()
    for i in range(2):
        r = subprocess.run([PY, os.path.join(BASE, "入库.py")],
                           capture_output=True, text=True, encoding="utf-8",
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        ok(f"第 {i + 1} 遍入库退出码 0", r.returncode == 0, (r.stderr or "")[-200:])
        conn = main_db()
        after = digest(conn)
        conn.close()
        ok(f"第 {i + 1} 遍后数据完全不变（行数/收盘合计/最晚日期）", before == after)


# ---------------------------------------------------------------- 检查 3：完整性
def check_integrity():
    print("\n[3/5] 数据完整性")
    conn = main_db()
    q = lambda s: conn.execute(s).fetchone()[0]
    ok("kline 无重复 (symbol,date)", q(
        "SELECT COUNT(*) FROM (SELECT symbol,date,COUNT(*) c FROM kline GROUP BY 1,2 HAVING c>1)") == 0)
    ok("snapshot 无重复", q(
        "SELECT COUNT(*) FROM (SELECT symbol,date,COUNT(*) c FROM snapshot GROUP BY 1,2 HAVING c>1)") == 0)
    ok("无空日期/空收盘", q("SELECT COUNT(*) FROM kline WHERE date IS NULL OR close IS NULL") == 0)
    ok("收盘价全部 > 0", q("SELECT COUNT(*) FROM kline WHERE close <= 0") == 0)
    bad_dates = q("SELECT COUNT(*) FROM kline WHERE date NOT GLOB "
                  "'[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'")
    ok("日期格式 YYYY-MM-DD", bad_dates == 0, f"坏日期 {bad_dates} 行")
    ok("趋势字段只有 0/1", q("SELECT COUNT(*) FROM snapshot WHERE trend NOT IN (0,1)") == 0)
    mismatch = q("""SELECT COUNT(*) FROM snapshot s JOIN kline k
                    ON s.symbol=k.symbol AND s.date=k.date
                    WHERE ABS(s.close - k.close) > 1e-9""")
    ok("快照收盘与 K 线一致", mismatch == 0, f"不一致 {mismatch} 行")
    only_k = q("""SELECT COUNT(*) FROM kline k WHERE NOT EXISTS
                  (SELECT 1 FROM snapshot s WHERE s.symbol=k.symbol AND s.date=k.date)""")
    only_s = q("""SELECT COUNT(*) FROM snapshot s WHERE NOT EXISTS
                  (SELECT 1 FROM kline k WHERE k.symbol=s.symbol AND k.date=s.date)""")
    ok("K 线与快照日期集合一致", only_k == 0 and only_s == 0, f"仅K {only_k} / 仅快照 {only_s}")
    conn.close()


# ---------------------------------------------------------------- 检查 4：行数对账
def check_counts():
    print("\n[4/5] 行数对账（CSV vs 库）")
    conn = main_db()
    for it in POOL:
        code = it["代码"]
        n_csv = len(pd.read_csv(os.path.join(DATA, f"{code}.csv")))
        n_k = conn.execute("SELECT COUNT(*) FROM kline WHERE symbol=?", (code,)).fetchone()[0]
        n_s = conn.execute("SELECT COUNT(*) FROM snapshot WHERE symbol=?", (code,)).fetchone()[0]
        ok(f"{code} 行数 K线={n_k} 快照={n_s}", n_k == n_csv and n_s == n_csv, f"CSV={n_csv}")
    conn.close()


# ---------------------------------------------------------------- 检查 5：统一查询接口
def check_query():
    print("\n[5/5] 统一查询接口（按日期区间）")
    k = query_kline(["510300", "NVDA"], start="2026-11-01", end="2026-11-30")
    ok("区间 K 线非空且每只都有", set(k["symbol"]) == {"510300", "NVDA"}, f"{len(k)} 行")
    ok("区间 K 线日期都在范围内", k["date"].min().date() >= datetime.date(2026, 11, 1)
       and k["date"].max().date() <= datetime.date(2026, 11, 30))
    s = query_snapshot(["510300", "510500", "159915", "513100", "NVDA"],
                       start="2026-11-01", end="2026-11-30")
    ok("区间快照 5 只齐全", s["symbol"].nunique() == 5, f"{len(s)} 行")
    ok("快照含 7 个涨幅字段", all(c in s.columns for c in
       ["chg_1d", "chg_1w", "chg_1m", "chg_3m", "chg_6m", "chg_1y", "chg_ytd"]))
    ok("空区间返回空表", len(query_kline(["510300"], start="1990-01-01", end="1990-12-31")) == 0)
    ok("latest_snapshot 每只一条最新", len(latest_snapshot()) == 5)


# ---------------------------------------------------------------- 15 次模拟跑批
def check_15_runs():
    print("\n[模拟] 15 次“每日收盘快照”跑批（写入独立校验库）")
    if os.path.exists(SCRATCH):
        os.remove(SCRATCH)
    for suf in ("-wal", "-shm"):
        if os.path.exists(SCRATCH + suf):
            os.remove(SCRATCH + suf)

    conn = main_db()
    dates = [r[0] for r in conn.execute(
        "SELECT date FROM kline WHERE symbol='510300' ORDER BY date DESC LIMIT 15").fetchall()]
    dates = sorted(dates)
    conn.close()

    conn = connect(SCRATCH)
    init_db(conn)
    main = main_db()
    expect = 0
    for k, d in enumerate(dates, 1):
        for it in POOL:
            df = pd.read_csv(os.path.join(DATA, f"{it['代码']}.csv"))
            df["date"] = pd.to_datetime(df["date"])
            df = df[df["date"] <= pd.Timestamp(d)]
            rows = [r for r in compute_snapshots(it, df, CFG) if r[4] == d]
            if rows:
                conn.executemany(
                    "INSERT OR REPLACE INTO snapshot (symbol,name,market,asset_type,date,close,"
                    "chg_1d,chg_1w,chg_1m,chg_3m,chg_6m,chg_1y,chg_ytd,ma20,ma60,mom60,trend) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        conn.commit()
        # 当天应有的行数 = 主库里该交易日有数据的标的数（NVDA 的最后一个交易日可能不同）
        day_n = main.execute("SELECT COUNT(*) FROM snapshot WHERE date=?", (d,)).fetchone()[0]
        expect += day_n
        got = conn.execute("SELECT COUNT(*) FROM snapshot WHERE date=?", (d,)).fetchone()[0]
        assert got == day_n, f"{d} 快照数 {got} != 期望 {day_n}"
        total = conn.execute("SELECT COUNT(*) FROM snapshot").fetchone()[0]
        assert total == expect, f"累计 {total} != 期望 {expect}"

    # 与主库逐行对照
    diff = 0
    n = 0
    for r in conn.execute("SELECT * FROM snapshot").fetchall():
        m = main.execute("SELECT * FROM snapshot WHERE symbol=? AND date=?",
                         (r["symbol"], r["date"])).fetchone()
        n += 1
        if m is None or any((m[c] != r[c]) for c in ["close", "chg_1w", "chg_1m",
                                                     "ma20", "ma60", "mom60", "trend"]):
            diff += 1
    main.close()
    ok(f"15 次跑批累计 {expect} 行、无重复且与主库一致", diff == 0, f"比对 {n} 行，差异 {diff} 行")
    print(f"  模拟日期：{dates[0]} → {dates[-1]}，每次 {len(POOL)} 只，共 {expect} 行")
    conn.close()


def main():
    print(f"数据库：{DB_PATH}")
    print(f"大小：{os.path.getsize(DB_PATH) / 1024:.0f} KB")
    check_schema()
    check_idempotent()
    check_integrity()
    check_counts()
    check_query()
    check_15_runs()
    print(f"\n=== 结果：{len(fails)} 项失败 ===")
    if fails:
        print("失败项：" + "；".join(fails))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

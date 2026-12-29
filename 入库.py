# -*- coding: utf-8 -*-
"""入库脚本：把 数据/*.csv 的历史 K 线与每日收盘快照写入 SQLite（可重复执行，幂等）。

用法：
  python 入库.py            # 全量回填（INSERT OR REPLACE，跑多少遍结果都一样）
  python 入库.py --db 数据\\测试.db
"""
import os
import sys
import json
import datetime
import argparse

import pandas as pd

from 历史库 import (BASE, DATA, connect, init_db, upsert_instrument,
                    upsert_klines, upsert_snapshots, compute_snapshots,
                    set_meta, stats, SCHEMA_VERSION, rebuild_snapshots)


def load_cfg():
    with open(os.path.join(BASE, "配置.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def load_csv(path):
    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    for c in ("open", "high", "low", "close", "volume"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def kline_rows(it, df):
    rows = []
    for r in df.itertuples(index=False):
        rows.append((
            it["代码"], it["名称"], it["市场"], it.get("类型", "ETF"),
            r.date.strftime("%Y-%m-%d"),
            float(r.open), float(r.high), float(r.low), float(r.close),
            float(r.volume) if r.volume == r.volume else None,
        ))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=None, help="自定义数据库路径")
    args = ap.parse_args()

    cfg = load_cfg()
    conn = connect(args.db)
    init_db(conn)

    t0 = datetime.datetime.now()
    total_k = total_s = 0
    for it in cfg["股票池"]:
        path = os.path.join(DATA, f"{it['代码']}.csv")
        if not os.path.exists(path):
            print(f"  [跳过] {it['代码']} 无 CSV")
            continue
        df = load_csv(path)
        upsert_instrument(conn, it,
                          df["date"].min().strftime("%Y-%m-%d"),
                          df["date"].max().strftime("%Y-%m-%d"))
        rows = kline_rows(it, df)
        upsert_klines(conn, rows)
        snaps = compute_snapshots(it, df, cfg)
        upsert_snapshots(conn, snaps)
        conn.commit()
        total_k += len(rows)
        total_s += len(snaps)
        print(f"  [入库] {it['代码']} {it['名称']}: K线 {len(rows)} 行, "
              f"快照 {len(snaps)} 行, {df['date'].min().date()} ~ {df['date'].max().date()}")

    rebuilt = rebuild_snapshots(conn=conn)
    print(f"  [重算] 按数据库最新 K 线重算快照：{sum(rebuilt.values())} 行")

    set_meta(conn, "schema_version", SCHEMA_VERSION)
    set_meta(conn, "last_ingest", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    set_meta(conn, "ingest_seconds", f"{(datetime.datetime.now() - t0).total_seconds():.2f}")
    conn.commit()

    print("\n=== 库内统计 ===")
    for r in stats(conn):
        print(f"  {r['symbol']:<8} {r['name']:<10} K线 {r['rows_k']:>5} 行  "
              f"快照 {r['rows_s']:>5} 行  {r['first_date']} ~ {r['last_date']}")
    conn.close()
    print(f"\n完成：K线 {total_k} 行，快照 {total_s} 行")


if __name__ == "__main__":
    sys.exit(main())

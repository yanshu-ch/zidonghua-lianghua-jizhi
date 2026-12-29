# -*- coding: utf-8 -*-
"""按用户隔离的数据层：交易账本 + 纸面跟踪，每人一个 SQLite 文件。

行情数据（instrument / kline / snapshot / fx_rate）仍共享 `数据/量化.db`；
用户自己的东西（trade 交易流水、paper_* 纸面跟踪）落到 `数据/用户/<用户id>.db`。

用法：
    import 用户库
    用户库.set_user(3)      # 服务端每个请求设置一次（线程内生效）
    conn = 用户库.connect() # 自动连到 数据/用户/3.db
    python 用户库.py list   # 列出所有用户库
"""
import os
import sqlite3
import sys
import threading

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "数据")
UDIR = os.path.join(DATA, "用户")

# 没有登录上下文时（CLI / 定时任务）默认落到哪个用户：优先环境变量 JW_UID，
# 否则用第一个开发者账号（dev@local），最后才退回 1。
_CONFIGURED_DEFAULT = None

_ctx = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS trade (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  ts          TEXT NOT NULL,
  trade_date  TEXT NOT NULL,
  action      TEXT NOT NULL,
  symbol      TEXT,
  ref_date    TEXT,
  currency    TEXT NOT NULL,
  fx_rate     REAL NOT NULL,
  amount_u    REAL NOT NULL,
  amount_ccy  REAL NOT NULL,
  cny_value   REAL,
  price       REAL,
  qty         REAL,
  chg_1d      REAL,
  chg_1w      REAL,
  chg_1m      REAL,
  mom60       REAL,
  trend       INTEGER,
  fx_time     TEXT,
  note        TEXT
);
CREATE INDEX IF NOT EXISTS idx_trade_date   ON trade(trade_date);
CREATE INDEX IF NOT EXISTS idx_trade_symbol ON trade(symbol, ref_date);

CREATE TABLE IF NOT EXISTS paper_account (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT UNIQUE,
  start_date  TEXT NOT NULL,
  start_u     REAL NOT NULL,
  cash_u      REAL NOT NULL,
  rebal       INTEGER DEFAULT 20,
  status      TEXT DEFAULT 'active',
  created_at  TEXT
);
CREATE TABLE IF NOT EXISTS paper_trade (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id  INTEGER NOT NULL,
  date        TEXT NOT NULL,
  symbol      TEXT NOT NULL,
  name        TEXT,
  action      TEXT NOT NULL,
  price       REAL,
  qty         REAL,
  u_amount    REAL,
  fee         REAL,
  note        TEXT
);
CREATE TABLE IF NOT EXISTS paper_equity (
  account_id  INTEGER NOT NULL,
  date        TEXT NOT NULL,
  total_u     REAL,
  cash_u      REAL,
  pos_u       REAL,
  benchmark_u REAL,
  PRIMARY KEY(account_id, date)
);

CREATE TABLE IF NOT EXISTS learn_progress (
  lesson_id   TEXT PRIMARY KEY,
  status      TEXT NOT NULL DEFAULT 'in_progress',
  score       REAL,
  updated_at  TEXT
);
"""


def set_user(uid):
    """设置当前线程的用户 id；传 None 表示清除。"""
    _ctx.uid = int(uid) if uid else None


def default_user():
    global _CONFIGURED_DEFAULT
    env = os.environ.get("JW_UID")
    if env:
        return int(env)
    if _CONFIGURED_DEFAULT:
        return _CONFIGURED_DEFAULT
    raise RuntimeError("未指定用户：Web 请求必须登录；CLI 请设置 JW_UID 或先调用 set_user(uid)")


def current():
    uid = getattr(_ctx, "uid", None)
    return int(uid) if uid else default_user()


def db_path(uid=None):
    uid = int(uid or current())
    os.makedirs(UDIR, exist_ok=True)
    return os.path.join(UDIR, f"{uid}.db")


def init_db(conn):
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def connect(uid=None):
    conn = sqlite3.connect(db_path(uid), timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=OFF")
    except sqlite3.Error:
        pass
    return init_db(conn)


def users_with_db():
    if not os.path.isdir(UDIR):
        return []
    out = []
    for fn in sorted(os.listdir(UDIR)):
        if fn.endswith(".db"):
            p = os.path.join(UDIR, fn)
            out.append((int(fn[:-3]), os.path.getsize(p)))
    return out


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "list":
        for uid, size in users_with_db():
            print(f"用户 {uid:<4} {size/1024:.1f} KB  {db_path(uid)}")
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "init":
        for raw in sys.argv[2:]:
            conn = connect(int(raw))
            conn.close()
            print("已建库：", db_path(int(raw)))
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""量化历史库：SQLite 建表 / 入库 / 统一查询接口（按 symbol + date 存）。

表：
  instrument  每个标的一行（代码/名称/市场/类型/数据范围）
  kline       历史 K 线，主键 (symbol, date)
  snapshot    每日收盘快照（多周期涨跌/均线/动量/趋势），主键 (symbol, date)
  meta        键值元数据（schema_version、last_ingest 等）

所有标的（ETF / A股 / NVDA）统一走本模块的 query_kline / query_snapshot。
"""
import os
import json
import sqlite3
import datetime
import bisect

import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "数据")
DB_PATH = os.path.join(DATA, "量化.db")
SCHEMA_VERSION = "1"

DDL = """
CREATE TABLE IF NOT EXISTS instrument (
  symbol      TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  market      TEXT NOT NULL,
  asset_type  TEXT NOT NULL DEFAULT 'ETF',
  source      TEXT,
  first_date  TEXT,
  last_date   TEXT,
  updated_at  TEXT
);

CREATE TABLE IF NOT EXISTS kline (
  symbol      TEXT NOT NULL,
  name        TEXT,
  market      TEXT,
  asset_type  TEXT,
  date        TEXT NOT NULL,
  open        REAL,
  high        REAL,
  low         REAL,
  close       REAL,
  volume      REAL,
  adj         TEXT NOT NULL DEFAULT 'qfq',
  PRIMARY KEY (symbol, date)
);

CREATE TABLE IF NOT EXISTS snapshot (
  symbol      TEXT NOT NULL,
  name        TEXT,
  market      TEXT,
  asset_type  TEXT,
  date        TEXT NOT NULL,
  close       REAL,
  chg_1d      REAL,
  chg_1w      REAL,
  chg_1m      REAL,
  chg_3m      REAL,
  chg_6m      REAL,
  chg_1y      REAL,
  chg_ytd     REAL,
  ma20        REAL,
  ma60        REAL,
  mom60       REAL,
  trend       INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (symbol, date)
);

CREATE TABLE IF NOT EXISTS meta (
  key   TEXT PRIMARY KEY,
  value TEXT
);

CREATE TABLE IF NOT EXISTS fx_rate (
  date        TEXT NOT NULL,
  currency    TEXT NOT NULL,
  rate        REAL NOT NULL,
  source      TEXT,
  fetched_at  TEXT,
  PRIMARY KEY (date, currency)
);

CREATE TABLE IF NOT EXISTS trade (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  ts          TEXT NOT NULL,           -- 入账时间戳
  trade_date  TEXT NOT NULL,           -- 交易日
  action      TEXT NOT NULL,           -- 投资 / 取出 / 买入 / 卖出
  symbol      TEXT,                    -- 标的（现金类为空）
  ref_date    TEXT,                    -- 关联 K 线/快照的日期（外键）
  currency    TEXT NOT NULL,           -- 记账币种 CNY/USD/HKD
  fx_rate     REAL NOT NULL,           -- 入账时 1 单位该币 = ? u
  amount_u    REAL NOT NULL,           -- u 金额
  amount_ccy  REAL NOT NULL,           -- 折算后的币种金额
  cny_value   REAL,                    -- 折算人民币
  price       REAL,                    -- 标的成交价（原币）
  qty         REAL,                    -- 数量
  chg_1d      REAL,                    -- 当时快照：1 日涨跌
  chg_1w      REAL,                    -- 当时快照：本周涨跌
  chg_1m      REAL,                    -- 当时快照：本月涨跌
  mom60       REAL,                    -- 当时快照：60 日动量
  trend       INTEGER,                 -- 当时快照：趋势
  fx_time     TEXT,                    -- 汇率行情时间戳
  note        TEXT,
  FOREIGN KEY (symbol, ref_date) REFERENCES kline(symbol, date)
);

CREATE INDEX IF NOT EXISTS idx_trade_date   ON trade(trade_date);
CREATE INDEX IF NOT EXISTS idx_trade_symbol ON trade(symbol, ref_date);

CREATE INDEX IF NOT EXISTS idx_kline_date    ON kline(date);
CREATE INDEX IF NOT EXISTS idx_kline_symbol  ON kline(symbol, date);
CREATE INDEX IF NOT EXISTS idx_snap_date     ON snapshot(date);
CREATE INDEX IF NOT EXISTS idx_snap_symbol   ON snapshot(symbol, date);

-- 全市场每日快照（由 全市场.py 写入；与自选股池 instrument 解耦）
CREATE TABLE IF NOT EXISTS market_quote (
  symbol       TEXT NOT NULL,          -- 6 位代码，与 kline.symbol 同口径
  exch         TEXT,                   -- sh / sz / bj
  name         TEXT,
  market       TEXT NOT NULL DEFAULT 'A股',
  board        TEXT,                   -- 主板 / 创业板 / 科创板 / 北交所
  industry     TEXT,                   -- 行业（东财可用时补充）
  date         TEXT NOT NULL,          -- 交易日
  open         REAL,
  high         REAL,
  low          REAL,
  close        REAL,
  prev_close   REAL,
  chg          REAL,                   -- 涨跌额
  pct_chg      REAL,                   -- 涨跌幅 %
  amplitude    REAL,                   -- 振幅 %
  volume       REAL,                   -- 成交量（手）
  amount       REAL,                   -- 成交额（元）
  turnover     REAL,                   -- 换手率 %
  vol_ratio    REAL,                   -- 量比
  pe_ttm       REAL,
  pb           REAL,
  mktcap       REAL,                   -- 总市值（元）
  float_mktcap REAL,                   -- 流通市值（元）
  source       TEXT,
  fetched_at   TEXT,
  PRIMARY KEY (symbol, date)
);

-- 全市场每日温度（涨跌家数/涨跌停/成交额/中位数）
CREATE TABLE IF NOT EXISTS market_breadth (
  date        TEXT PRIMARY KEY,
  total       INTEGER,
  up          INTEGER,
  down        INTEGER,
  flat        INTEGER,
  limit_up    INTEGER,
  limit_down  INTEGER,
  amount      REAL,                    -- 全市场成交额（元）
  median_pct  REAL,                    -- 涨跌幅中位数 %
  pe_median   REAL,                    -- PE 中位数
  source      TEXT,
  updated_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_mq_date     ON market_quote(date);
CREATE INDEX IF NOT EXISTS idx_mq_date_pct ON market_quote(date, pct_chg);
CREATE INDEX IF NOT EXISTS idx_mq_date_amt ON market_quote(date, amount);
"""


def connect(db_path=None):
    path = db_path or DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(conn):
    conn.executescript(DDL)
    conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)",
                 (SCHEMA_VERSION,))
    conn.commit()


# ---------------------------------------------------------------- 写入
def upsert_instrument(conn, it, first_date, last_date, source="csv"):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """INSERT OR REPLACE INTO instrument
           (symbol, name, market, asset_type, source, first_date, last_date, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (it["代码"], it["名称"], it["市场"], it.get("类型", "ETF"),
         source, first_date, last_date, now))


KLINE_COLS = ["symbol", "name", "market", "asset_type", "date",
              "open", "high", "low", "close", "volume"]


def upsert_klines(conn, rows):
    """rows: 每行与 KLINE_COLS 等长。"""
    conn.executemany(
        f"INSERT OR REPLACE INTO kline ({','.join(KLINE_COLS)}) "
        f"VALUES ({','.join('?' * len(KLINE_COLS))})", rows)


SNAP_COLS = ["symbol", "name", "market", "asset_type", "date", "close",
             "chg_1d", "chg_1w", "chg_1m", "chg_3m", "chg_6m", "chg_1y",
             "chg_ytd", "ma20", "ma60", "mom60", "trend"]


def upsert_snapshots(conn, rows):
    conn.executemany(
        f"INSERT OR REPLACE INTO snapshot ({','.join(SNAP_COLS)}) "
        f"VALUES ({','.join('?' * len(SNAP_COLS))})", rows)


def set_meta(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (key, str(value)))


def get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


# ---------------------------------------------------------------- 快照计算
def _base_before(close, dates, cutoff):
    """cutoff（含）之前最后一个交易日的收盘价；没有返回 None。"""
    i = bisect.bisect_left(dates, cutoff)
    return close[i - 1] if i > 0 else None


def _base_prev_year(close, dates, year):
    """上一年最后一个交易日的收盘价。"""
    i = bisect.bisect_left(dates, datetime.date(year, 1, 1))
    return close[i - 1] if i > 0 else None


def compute_snapshots(it, df, cfg):
    """对一只标的的整段日线，逐日算收盘快照（无未来函数）。"""
    st = cfg["策略"]
    df = df.sort_values("date").reset_index(drop=True)
    df["date"] = pd.to_datetime(df["date"])
    close = df["close"].astype(float).tolist()
    dates = [d.date() for d in df["date"]]
    s = df["close"].astype(float)
    ma20 = s.rolling(st["均线短"]).mean().tolist()
    ma60 = s.rolling(st["均线长"]).mean().tolist()
    mom = (s / s.shift(st["动量窗口"]) - 1).tolist()
    out = []
    for i, d in enumerate(dates):
        px = close[i]
        week_cut = d - datetime.timedelta(days=d.weekday())        # 本周一
        month_cut = d.replace(day=1)                               # 本月 1 日
        base_w = _base_before(close, dates, week_cut)
        base_m = _base_before(close, dates, month_cut)
        base_y = _base_prev_year(close, dates, d.year)

        def ret(base, x=px):
            return None if not base else x / base - 1.0

        a20, a60 = ma20[i], ma60[i]
        m = mom[i]
        trend = 0
        if a20 == a20 and a60 == a60 and m == m and a20 > a60 and m > 0:
            trend = 1
        out.append((
            it["代码"], it["名称"], it["市场"], it.get("类型", "ETF"),
            d.isoformat(), px,
            (close[i] / close[i - 1] - 1.0) if i > 0 else None,
            ret(base_w), ret(base_m),
            ret(close[i - 63]) if i >= 63 else None,
            ret(close[i - 126]) if i >= 126 else None,
            ret(close[i - 250]) if i >= 250 else None,
            ret(base_y),
            None if a20 != a20 else a20,
            None if a60 != a60 else a60,
            None if m != m else m,
            trend,
        ))
    return out


# ---------------------------------------------------------------- 统一查询接口
def symbols(conn=None):
    own = conn is None
    conn = conn or connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM instrument ORDER BY symbol").fetchall()]
    finally:
        if own:
            conn.close()


def rebuild_snapshots(symbols=None, conn=None):
    """从数据库里最新的 K 线重算策略快照，避免依赖可能过期的 CSV。"""
    own = conn is None
    conn = conn or connect()
    try:
        with open(os.path.join(BASE, "配置.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        wanted = set(symbols or [])
        pool = [it for it in cfg["股票池"] if not wanted or it["代码"] in wanted]
        counts = {}
        conn.execute("BEGIN IMMEDIATE")
        try:
            for it in pool:
                code = it["代码"]
                rows = conn.execute(
                    "SELECT date, open, high, low, close, volume "
                    "FROM kline WHERE symbol=? ORDER BY date",
                    (code,),
                ).fetchall()
                if not rows:
                    counts[code] = 0
                    continue
                df = pd.DataFrame([dict(r) for r in rows])
                df["date"] = pd.to_datetime(df["date"])
                snaps = compute_snapshots(it, df, cfg)
                conn.execute("DELETE FROM snapshot WHERE symbol=?", (code,))
                upsert_snapshots(conn, snaps)
                counts[code] = len(snaps)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return counts
    finally:
        if own:
            conn.close()


def query_kline(symbols=None, start=None, end=None, conn=None):
    """统一 K 线查询：symbols 列表/None=全部，start/end 为 'YYYY-MM-DD'（含端点）。"""
    own = conn is None
    conn = conn or connect()
    sql = "SELECT symbol, name, market, asset_type, date, open, high, low, close, volume, adj FROM kline"
    where, args = [], []
    if symbols:
        where.append(f"symbol IN ({','.join('?' * len(symbols))})")
        args += list(symbols)
    if start:
        where.append("date >= ?")
        args.append(start)
    if end:
        where.append("date <= ?")
        args.append(end)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY symbol, date"
    try:
        df = pd.read_sql_query(sql, conn, params=args)
    finally:
        if own:
            conn.close()
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
    return df


def query_snapshot(symbols=None, start=None, end=None, conn=None):
    """统一快照查询：多周期涨跌 / 均线 / 动量 / 趋势。"""
    own = conn is None
    conn = conn or connect()
    sql = ("SELECT symbol, name, market, asset_type, date, close, chg_1d, chg_1w, chg_1m, "
           "chg_3m, chg_6m, chg_1y, chg_ytd, ma20, ma60, mom60, trend FROM snapshot")
    where, args = [], []
    if symbols:
        where.append(f"symbol IN ({','.join('?' * len(symbols))})")
        args += list(symbols)
    if start:
        where.append("date >= ?")
        args.append(start)
    if end:
        where.append("date <= ?")
        args.append(end)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY symbol, date"
    try:
        df = pd.read_sql_query(sql, conn, params=args)
    finally:
        if own:
            conn.close()
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
    return df


def latest_snapshot(conn=None):
    own = conn is None
    conn = conn or connect()
    try:
        sql = """SELECT s.* FROM snapshot s
                 JOIN (SELECT symbol, MAX(date) AS d FROM snapshot GROUP BY symbol) t
                   ON s.symbol = t.symbol AND s.date = t.d"""
        return [dict(r) for r in conn.execute(sql).fetchall()]
    finally:
        if own:
            conn.close()


def query_range(symbols=None, start=None, end=None, conn=None):
    """区间查询：K 线 + 每日快照合并成一张宽表（统一接口，含涨跌与均线）。"""
    own = conn is None
    conn = conn or connect()
    try:
        k = query_kline(symbols, start, end, conn)
        s = query_snapshot(symbols, start, end, conn)
    finally:
        if own:
            conn.close()
    if k.empty or s.empty:
        return k
    s = s.drop(columns=[c for c in ("name", "market", "asset_type") if c in s.columns])
    m = k.merge(s, on=["symbol", "date"], how="outer", suffixes=("", "_snap"))
    return m.sort_values(["symbol", "date"]).reset_index(drop=True)


def stats(conn=None):
    """库内计数：每个标的 K 线条数 / 快照条数 / 日期范围。"""
    own = conn is None
    conn = conn or connect()
    try:
        rows = conn.execute("""
            SELECT k.symbol, k.name,
                   COUNT(*)              AS rows_k,
                   MIN(k.date)           AS first_date,
                   MAX(k.date)           AS last_date,
                   (SELECT COUNT(*) FROM snapshot s WHERE s.symbol = k.symbol) AS rows_s
            FROM kline k GROUP BY k.symbol ORDER BY k.symbol""").fetchall()
        return [dict(r) for r in rows]
    finally:
        if own:
            conn.close()


# ---------------------------------------------------------------- 全市场快照
# 由 全市场.py 每日写入 market_quote / market_breadth；服务.py 后续可直接调这三个函数。
def latest_market_date(conn=None):
    """最近一个有全市场数据的交易日；库里没有则 None。"""
    own = conn is None
    conn = conn or connect()
    try:
        return conn.execute("SELECT MAX(date) FROM market_quote").fetchone()[0]
    finally:
        if own:
            conn.close()


def market_quotes(date=None, conn=None, board=None, min_amount=None, limit=None):
    """某交易日的全市场快照，默认最近一日；按成交额降序。

    min_amount 单位元；board 取 主板/创业板/科创板/北交所。
    """
    own = conn is None
    conn = conn or connect()
    try:
        d = date or latest_market_date(conn)
        if not d:
            return []
        sql = "SELECT * FROM market_quote WHERE date = ?"
        params = [d]
        if board:
            sql += " AND board = ?"
            params.append(board)
        if min_amount:
            sql += " AND amount >= ?"
            params.append(min_amount)
        sql += " ORDER BY COALESCE(amount, 0) DESC"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        if own:
            conn.close()


def market_breadth(days=60, date=None, conn=None):
    """市场温度历史（默认最近 60 个交易日，按日期升序）。"""
    own = conn is None
    conn = conn or connect()
    try:
        if date:
            row = conn.execute("SELECT * FROM market_breadth WHERE date = ?", (date,)).fetchone()
            return dict(row) if row else None
        rows = conn.execute(
            "SELECT * FROM market_breadth ORDER BY date DESC LIMIT ?", (int(days),)).fetchall()
        return [dict(r) for r in reversed(rows)]
    finally:
        if own:
            conn.close()


def market_boards(date=None, conn=None):
    """某个交易日按板块聚合：家数、涨跌家数、平均涨跌、成交额（默认最近一日）。"""
    own = conn is None
    conn = conn or connect()
    try:
        d = date or latest_market_date(conn)
        if not d:
            return []
        rows = conn.execute(
            "SELECT board, COUNT(*) AS total,"
            " SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS up,"
            " SUM(CASE WHEN pct_chg < 0 THEN 1 ELSE 0 END) AS down,"
            " SUM(CASE WHEN pct_chg = 0 THEN 1 ELSE 0 END) AS flat,"
            " AVG(pct_chg) AS avg_pct, SUM(COALESCE(amount, 0)) AS amount"
            " FROM market_quote WHERE date = ? AND COALESCE(board, '') <> ''"
            " GROUP BY board ORDER BY total DESC", (d,)).fetchall()
        out = []
        for r in rows:
            x = dict(r)
            x["avg_pct"] = round(x["avg_pct"] or 0.0, 2)
            x["amount"] = float(x["amount"] or 0.0)
            out.append(x)
        return out
    finally:
        if own:
            conn.close()


def market_leaders(kind="gain", limit=10, date=None, conn=None):
    """某日榜单。kind：gain 涨幅 / loss 跌幅 / amount 成交额 / turnover 换手 / jump 振幅。"""
    order = {
        "gain": "pct_chg DESC",
        "loss": "pct_chg ASC",
        "amount": "amount DESC",
        "turnover": "turnover DESC",
        "jump": "amplitude DESC",
    }.get((kind or "gain").lower(), "pct_chg DESC")
    own = conn is None
    conn = conn or connect()
    try:
        d = date or latest_market_date(conn)
        if not d:
            return []
        rows = conn.execute(
            "SELECT symbol, name, board, close, prev_close, pct_chg, amount, turnover,"
            " pe_ttm, pb, mktcap FROM market_quote WHERE date = ?"
            " AND pct_chg IS NOT NULL ORDER BY " + order + " LIMIT ?",
            (d, int(limit))).fetchall()
        return [dict(r) for r in rows]
    finally:
        if own:
            conn.close()

# -*- coding: utf-8 -*-
"""标的审核台（仅本机运行，不对外暴露）
用法：
  python 标的审核.py init            建表
  python 标的审核.py list            看待审/已批/失败
  python 标的审核.py approve 3       批准第 3 条
  python 标的审核.py reject 3 --note 已支持同类标的
  python 标的审核.py sync            抓取已批准的标的日线并入池
  python 标的审核.py add 600519 [名称]  直接入池（跳过申请，自己用）
"""
import datetime
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import sqlite3

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "数据", "量化.db")
CSV_DIR = os.path.join(BASE, "数据")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def conn():
    c = sqlite3.connect(DB, timeout=20)
    c.row_factory = sqlite3.Row
    return c


def ensure(c):
    c.execute("""CREATE TABLE IF NOT EXISTS symbol_request (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        symbol TEXT NOT NULL,
        name TEXT,
        market TEXT DEFAULT 'A股',
        asset_type TEXT DEFAULT '股票',
        reason TEXT,
        user_id INTEGER,
        user_email TEXT,
        status TEXT NOT NULL DEFAULT 'pending',
        note TEXT,
        created_at TEXT NOT NULL,
        decided_at TEXT,
        done_at TEXT
    )""")
    c.execute("CREATE INDEX IF NOT EXISTS idx_sr_status ON symbol_request(status)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_sr_symbol ON symbol_request(symbol)")
    c.commit()


def secid_of(symbol):
    """A 股代码 -> 东财 secid"""
    s = symbol.strip()
    if not (s.isdigit() and len(s) == 6):
        return None
    if s[0] in ("6", "5") or s.startswith("9"):
        return "1." + s
    return "0." + s


def sina_code(symbol):
    """A 股代码 -> 新浪代码（sh600519 / sz000001 / bj920092）"""
    s = symbol.strip()
    if not (s.isdigit() and len(s) == 6):
        return None
    if s[0] in ("6", "5", "9"):
        return "sh" + s
    if s[0] in ("0", "3", "1"):
        return "sz" + s
    if s[0] in ("4", "8"):
        return "bj" + s
    return "sh" + s


def market_of(symbol):
    s = symbol
    if s.startswith("688"):
        return "科创板"
    if s.startswith("30"):
        return "创业板"
    if s.startswith(("60", "601", "603", "605")):
        return "主板"
    if s.startswith(("00", "001", "002", "003")):
        return "主板"
    if s.startswith(("8", "4", "92")):
        return "北交所"
    if s.startswith(("51", "50", "56", "58", "15", "16")):
        return "ETF"
    return "A股"


def http_text(url, timeout=25, referer="https://finance.sina.com.cn/", encoding="utf-8"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": referer, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    try:
        return raw.decode(encoding)
    except UnicodeDecodeError:
        return raw.decode("gbk", "ignore")


def fetch_name(symbol):
    """从新浪实时行情取名称（GBK 编码）"""
    code = sina_code(symbol)
    if not code:
        return None
    try:
        txt = http_text("https://hq.sinajs.cn/list=" + code, encoding="gbk")
        m = txt.split('"')
        if len(m) > 1 and m[1]:
            return m[1].split(",")[0].strip() or None
    except Exception:
        pass
    return None


def fetch_kline(symbol):
    """新浪日线（前复权，最多约 1500 根）-> (name, [(date, open, high, low, close, volume), ...])"""
    code = sina_code(symbol)
    if not code:
        raise ValueError("只支持 6 位 A 股代码：%s" % symbol)
    url = ("https://quotes.sina.cn/cn/api/jsonp_v2.php/var/CN_MarketDataService.getKLineData?"
           "symbol=%s&scale=240&ma=no&datalen=1500" % code)
    txt = http_text(url)
    i, j = txt.find("["), txt.rfind("]")
    if i < 0 or j <= i:
        raise ValueError("接口无数据：%s（代码可能不存在或已退市）" % symbol)
    arr = json.loads(txt[i:j + 1])
    if not arr:
        raise ValueError("接口无数据：%s" % symbol)
    rows = []
    for it in arr:
        try:
            rows.append((it["day"], float(it["open"]), float(it["high"]),
                         float(it["low"]), float(it["close"]), float(it["volume"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not rows:
        raise ValueError("解析不出有效 K 线：%s" % symbol)
    name = fetch_name(symbol) or symbol
    return name, rows


def upsert(c, symbol, name, market, asset_type, rows):
    c.executemany(
        "INSERT INTO kline(symbol,name,market,asset_type,date,open,high,low,close,volume,adj) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,'qfq') "
        "ON CONFLICT(symbol,date) DO UPDATE SET open=excluded.open,high=excluded.high,"
        "low=excluded.low,close=excluded.close,volume=excluded.volume,name=excluded.name",
        [(symbol, name, "A股", asset_type, r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows])
    c.execute(
        "INSERT INTO instrument(symbol,name,market,asset_type,source,first_date,last_date,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?) "
        "ON CONFLICT(symbol) DO UPDATE SET name=excluded.name,market=excluded.market,"
        "asset_type=excluded.asset_type,source=excluded.source,first_date=excluded.first_date,"
        "last_date=excluded.last_date,updated_at=excluded.updated_at",
        (symbol, name, "A股", asset_type, "sina", rows[0][0], rows[-1][0], now()))
    # 同步一份 CSV（与现有文件同格式：date,open,close,high,low,volume）
    path = os.path.join(CSV_DIR, symbol + ".csv")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("date,open,close,high,low,volume\n")
        for dt, o, h, l, cl, v in rows:
            f.write("%s,%.4f,%.4f,%.4f,%.4f,%.0f\n" % (dt, o, cl, h, l, v))
    c.commit()
    return path


def do_sync(c):
    rows = c.execute("SELECT * FROM symbol_request WHERE status='approved' ORDER BY id").fetchall()
    if not rows:
        print("没有待同步的已批准申请。")
        return
    ok = fail = 0
    for r in rows:
        sym = r["symbol"]
        try:
            name, kl = fetch_kline(sym)
            at = "ETF" if market_of(sym) == "ETF" else "股票"
            path = upsert(c, sym, name, "A股", at, kl)
            c.execute("UPDATE symbol_request SET status='done', done_at=?, note=?, name=? WHERE id=?",
                      (now(), "入池 %d 条，%s ~ %s" % (len(kl), kl[0][0], kl[-1][0]), name, r["id"]))
            c.commit()
            ok += 1
            print("[OK]   %s %s  %d 条  %s ~ %s" % (sym, name, len(kl), kl[0][0], kl[-1][0]))
            time.sleep(0.8)
        except Exception as e:
            c.execute("UPDATE symbol_request SET status='failed', note=? WHERE id=?", (str(e)[:200], r["id"]))
            c.commit()
            fail += 1
            print("[FAIL] %s  %s" % (sym, e))
    print("完成：成功 %d，失败 %d" % (ok, fail))


def cmd_init():
    c = conn()
    try:
        ensure(c)
        print("表 symbol_request 就绪")
    finally:
        c.close()


def cmd_list():
    c = conn()
    try:
        ensure(c)
        for st in ("pending", "approved", "failed", "done", "rejected"):
            rows = c.execute("SELECT * FROM symbol_request WHERE status=? ORDER BY id DESC LIMIT 20", (st,)).fetchall()
            if not rows:
                continue
            print("\n== %s (%d) ==" % (st, len(rows)))
            for r in rows:
                print("  #%-3d %-8s %-10s %s  %s" % (r["id"], r["symbol"], r["name"] or "",
                      (r["user_email"] or "")[:22], (r["reason"] or "")[:40]))
    finally:
        c.close()


def cmd_set(rid, status, note=None):
    c = conn()
    try:
        ensure(c)
        r = c.execute("SELECT * FROM symbol_request WHERE id=?", (rid,)).fetchone()
        if not r:
            print("没有 #%s" % rid)
            return
        c.execute("UPDATE symbol_request SET status=?, decided_at=?, note=COALESCE(?,note) WHERE id=?",
                  (status, now(), note, rid))
        c.commit()
        print("#%s %s -> %s" % (rid, r["symbol"], status))
    finally:
        c.close()


def cmd_add(symbol, name=None):
    c = conn()
    try:
        ensure(c)
        nm, kl = fetch_kline(symbol)
        at = "ETF" if market_of(symbol) == "ETF" else "股票"
        upsert(c, symbol, name or nm, "A股", at, kl)
        print("已入池：%s %s  %d 条  %s ~ %s" % (symbol, name or nm, len(kl), kl[0][0], kl[-1][0]))
    finally:
        c.close()


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return
    cmd = args[0]
    if cmd == "init":
        cmd_init()
    elif cmd == "list":
        cmd_list()
    elif cmd == "approve":
        cmd_set(int(args[1]), "approved")
    elif cmd == "reject":
        note = None
        if "--note" in args:
            note = args[args.index("--note") + 1]
        cmd_set(int(args[1]), "rejected", note)
    elif cmd == "sync":
        c = conn()
        try:
            ensure(c)
            do_sync(c)
        finally:
            c.close()
    elif cmd == "add":
        cmd_add(args[1], args[2] if len(args) > 2 else None)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()

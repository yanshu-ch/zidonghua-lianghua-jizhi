# -*- coding: utf-8 -*-
"""全市场 A 股每日快照 → 数据\\量化.db（market_quote）→ 日报。

用途
    每天收盘后抓一次全市场（沪深京 A 股，约 5900 只）的收盘行情，落库 + 导出
    CSV/Markdown，供代码与回测（本目录的 服务.py / 网页版）后续做筛选与看板。

用法（解释器用 DSH 自带 python，见 每日信号.ps1）
    python 全市场.py                          抓取 → 入库 → 导出 → 打印日报
    python 全市场.py --no-fetch               不联网，用库里已有数据出日报
    python 全市场.py --date 2026-11-27        指定日期（读库出日报）
    python 全市场.py --from-raw 2026-11-27    从 raw/*.json.gz 重新入库并出日报
    python 全市场.py --check                  数据体检（行数/覆盖/完整性）
    筛选参数（作用于日报「筛选结果」一节）
      --top 20 --min-amount 5 --min-turnover 3 --board 创业板 --exclude-st

数据源（均免费、无 key）
    1) 新浪 Market_Center.getHQNodeData   主源。每页 100 条 × 约 59 页，
       含 开高低收/昨收/成交量额/换手率/PE/PB/总市值/流通市值。
    2) 东财 push2 clist                   可选补充 industry(行业)/vol_ratio(量比)，
       不可用（限流/被拒）时自动跳过，不影响主流程。
    3) 腾讯 qt.gtimg.cn                   取交易日；主源整体失败时兜底
       （兜底需要库里有上一交易日的代码表）。

约定
    * symbol = 6 位代码（与 kline/snapshot 表一致），exch = sh/sz/bj。
    * volume 单位「手」（对齐 kline.volume），amount 单位「元」，市值单位「元」。
    * 交易日取自腾讯 sh000001 行情时间戳，不依赖节假日日历。
    * 只写 market_quote / market_breadth 两张表，不动 instrument/kline/snapshot。
"""
import argparse
import csv
import datetime as dt
import gzip
import json
import os
import shutil
import statistics
import sys
import time
import unicodedata
import urllib.parse
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import 历史库 as H

BASE = H.BASE
DATA = H.DATA
DB_PATH = H.DB_PATH
RAW_DIR = os.path.join(DATA, "全市场", "raw")
OUT_DIR = os.path.join(BASE, "输出", "全市场")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
SINA_HEADERS = {"User-Agent": UA, "Referer": "https://finance.sina.com.cn/"}
EM_HEADERS = {"User-Agent": UA, "Accept": "application/json",
              "Referer": "https://quote.eastmoney.com/"}
TX_HEADERS = {"User-Agent": UA}

SINA_LIST = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             "Market_Center.getHQNodeData")
EM_CLIST = "https://push2.eastmoney.com/api/qt/clist/get"
EM_FS = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048"
EM_FIELDS = "f2,f3,f5,f6,f7,f8,f9,f10,f12,f13,f14,f20,f21,f23,f100"

COLS = ["symbol", "exch", "name", "market", "board", "industry", "date",
        "open", "high", "low", "close", "prev_close", "chg", "pct_chg",
        "amplitude", "volume", "amount", "turnover", "vol_ratio",
        "pe_ttm", "pb", "mktcap", "float_mktcap", "source", "fetched_at"]

CSV_HEADERS = ["代码", "交易所", "名称", "板块", "行业", "日期", "开盘", "最高", "最低",
               "收盘", "昨收", "涨跌额", "涨跌幅%", "振幅%", "成交量(手)",
               "成交额(元)", "换手率%", "量比", "市盈率", "市净率",
               "总市值(元)", "流通市值(元)", "数据源", "抓取时间"]

SINA_PAGE = 100
TX_BATCH = 60
MIN_FULL_ROWS = 5000

SOURCE_CN = {"sina": "新浪财经", "eastmoney": "东方财富", "tencent": "腾讯财经"}


def src_cn(s):
    return SOURCE_CN.get(s or "", s or "-")


# ------------------------------------------------------------------ 小工具
def log(msg=""):
    print(msg, flush=True)


def now_str():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _f(v):
    """把接口里的 "-"、""、None 一律转成 None，其余转 float。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if s in ("", "-", "--", "null", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _r(v, n=4):
    return None if v is None else round(v, n)


def _dw(s):
    """显示宽度（中文按 2 算），控制台对齐用。"""
    w = 0
    for ch in str(s):
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w


def _pad(s, width, align="left"):
    s = str(s)
    gap = width - _dw(s)
    if gap <= 0:
        return s
    return s + " " * gap if align == "left" else " " * gap + s


def _table(headers, rows):
    cells = [[str(h) for h in headers]] + [[str(c) for c in r] for r in rows]
    widths = [max(_dw(row[i]) for row in cells) for i in range(len(headers))]
    out = []
    for ri, row in enumerate(cells):
        parts = [_pad(c, widths[i], "left" if i <= 1 else "right")
                 for i, c in enumerate(row)]
        out.append("  ".join(parts).rstrip())
        if ri == 0:
            out.append("  ".join("-" * w for w in widths))
    return "\n".join(out)


def _md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


def _yi(v):
    """元 → 亿元，保留 2 位；None → '-'。"""
    return "-" if v is None else f"{v / 1e8:.2f}"


def _http(url, headers, timeout=25, retries=3, what=""):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001 - 网络异常种类多，统一重试
            last = e
            if i + 1 < retries:
                time.sleep(1.0 + 1.2 * i)
    raise RuntimeError(f"{what or '请求'}失败：{type(last).__name__}: {last}")


def board_of(code):
    if code.startswith("688") or code.startswith("689"):
        return "科创板"
    if code.startswith("60"):
        return "主板"
    if code.startswith("00"):
        return "主板"
    if code.startswith("30"):
        return "创业板"
    if code.startswith(("8", "4", "92")):
        return "北交所"
    return "其他"


def exch_of(code):
    if code.startswith(("60", "68", "90")):
        return "sh"
    if code.startswith(("00", "30", "20")):
        return "sz"
    if code.startswith(("8", "4", "92")):
        return "bj"
    return "sh"


def limit_threshold(board, name):
    """涨跌停幅度阈值（百分数，含四舍五入余量）。"""
    n = (name or "").upper()
    if "ST" in n or "退" in n:
        return 4.9
    if board in ("创业板", "科创板"):
        return 19.9
    if board == "北交所":
        return 29.9
    return 9.9


# ------------------------------------------------------------------ 交易日
def fetch_trade_date():
    """腾讯 sh000001 行情时间戳 → 交易日；失败回退最近工作日。"""
    try:
        raw = _http("https://qt.gtimg.cn/q=sh000001", TX_HEADERS, retries=2, what="腾讯指数")
        txt = raw.decode("gbk", "replace")
        body = txt.split('"')[1] if '"' in txt else ""
        f = body.split("~")
        if len(f) > 30 and len(f[30]) >= 8 and f[30][:8].isdigit():
            d = f[30][:8]
            return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    except Exception:  # noqa: BLE001
        pass
    d = dt.date.today()
    if dt.datetime.now().hour < 9:
        d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d.isoformat()


# ------------------------------------------------------------------ 抓取
def fetch_sina_all(date, fetched):
    """新浪分页抓全市场。返回 rows 列表；中途失败抛异常。"""
    rows, seen, page = [], set(), 1
    t0 = time.time()
    while page <= 120:
        url = SINA_LIST + "?" + urllib.parse.urlencode({
            "page": page, "num": SINA_PAGE, "sort": "symbol", "asc": 1,
            "node": "hs_a", "symbol": "", "_s_r_a": "page"})
        raw = _http(url, SINA_HEADERS, what=f"新浪第{page}页")
        txt = raw.decode("utf-8", "replace").strip()
        if txt in ("", "null", "[]"):
            break
        data = json.loads(txt)
        if not data:
            break
        for it in data:
            row = _norm_sina(it, date, fetched)
            if row and row["symbol"] not in seen:
                seen.add(row["symbol"])
                rows.append(row)
        if page % 10 == 0:
            log(f"  新浪 {page:>2} 页 / 累计 {len(rows)} 只 …")
        if len(data) < SINA_PAGE:
            break
        page += 1
        time.sleep(0.25)
    log(f"  新浪完成：{len(rows)} 只，{page} 页，{time.time() - t0:.1f}s")
    return rows


def _norm_sina(it, date, fetched):
    code = str(it.get("code") or "").strip()
    if len(code) != 6 or not code.isdigit():
        return None
    name = str(it.get("name") or "").strip()
    close = _f(it.get("trade"))
    prev = _f(it.get("settlement"))
    if not name or close is None or close <= 0:
        return None  # 停牌 / 空行
    op, high, low = _f(it.get("open")), _f(it.get("high")), _f(it.get("low"))
    pct, chg = _f(it.get("changepercent")), _f(it.get("pricechange"))
    if pct is None and chg is not None and prev:
        pct = chg / prev * 100.0
    if chg is None and pct is not None and prev:
        chg = prev * pct / 100.0
    amp = (high - low) / prev * 100.0 if (high is not None and low is not None and prev) else None
    vol, amt = _f(it.get("volume")), _f(it.get("amount"))
    mc, nmc = _f(it.get("mktcap")), _f(it.get("nmc"))
    sym = str(it.get("symbol") or "").strip().lower()
    return {
        "symbol": code,
        "exch": sym[:2] if sym[:2] in ("sh", "sz", "bj") else exch_of(code),
        "name": name, "market": "A股", "board": board_of(code),
        "industry": None, "date": date,
        "open": _r(op), "high": _r(high), "low": _r(low), "close": _r(close),
        "prev_close": _r(prev), "chg": _r(chg), "pct_chg": _r(pct), "amplitude": _r(amp),
        "volume": _r(vol / 100.0, 2) if vol is not None else None,
        "amount": _r(amt, 2),
        "turnover": _r(_f(it.get("turnoverratio"))),
        "vol_ratio": None,
        "pe_ttm": _r(_f(it.get("per"))), "pb": _r(_f(it.get("pb"))),
        "mktcap": _r(mc * 1e4, 2) if mc is not None else None,
        "float_mktcap": _r(nmc * 1e4, 2) if nmc is not None else None,
        "source": "sina", "fetched_at": fetched,
    }


def fetch_em_enrich():
    """东财 clist 分页，补 industry / vol_ratio。整体失败时抛异常，由调用方降级。"""
    info, page = {}, 1
    total = None
    while page <= 90:
        url = EM_CLIST + "?" + urllib.parse.urlencode({
            "pn": page, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2,
            "fid": "f3", "fs": EM_FS, "fields": EM_FIELDS})
        raw = _http(url, EM_HEADERS, retries=2, timeout=15, what=f"东财第{page}页")
        d = json.loads(raw.decode("utf-8"))
        data = d.get("data") or {}
        diff = data.get("diff") or []
        if total is None:
            total = data.get("total")
        if not diff:
            break
        for it in diff:
            code = str(it.get("f12") or "").strip()
            if len(code) != 6:
                continue
            info[code] = {
                "industry": (it.get("f100") or None),
                "vol_ratio": _f(it.get("f10")),
                "amplitude": _f(it.get("f7")),
            }
        if len(diff) < 100:
            break
        page += 1
        time.sleep(0.45)
    return info


def fetch_tx_all(universe, date, fetched):
    """腾讯批量兜底：universe = [(symbol, exch), …]。行情字段少一些（无行业/量比）。"""
    rows = []
    t0 = time.time()
    for i in range(0, len(universe), TX_BATCH):
        batch = universe[i:i + TX_BATCH]
        q = ",".join(f"{x[1]}{x[0]}" for x in batch)
        raw = _http("https://qt.gtimg.cn/q=" + q, TX_HEADERS, what=f"腾讯第{i // TX_BATCH + 1}批")
        txt = raw.decode("gbk", "replace")
        for line in txt.split(";"):
            line = line.strip()
            if not line or "=" not in line:
                continue
            body = line.split("=", 1)[1].strip().strip('"')
            f = body.split("~")
            if len(f) < 47:
                continue
            row = _norm_tx(f, date, fetched)
            if row:
                rows.append(row)
        time.sleep(0.12)
    log(f"  腾讯兜底完成：{len(rows)} 只，{time.time() - t0:.1f}s")
    return rows


def _norm_tx(f, date, fetched):
    code = f[2].strip()
    name = f[1].strip()
    close, prev = _f(f[3]), _f(f[4])
    if len(code) != 6 or not name or close is None or close <= 0:
        return None
    vol = _f(f[36])          # 手
    amt = _f(f[37])          # 万元
    nmc = _f(f[44])          # 亿元
    mc = _f(f[45])           # 亿元
    return {
        "symbol": code, "exch": exch_of(code), "name": name, "market": "A股",
        "board": board_of(code), "industry": None, "date": date,
        "open": _r(_f(f[5])), "high": _r(_f(f[33])), "low": _r(_f(f[34])),
        "close": _r(close), "prev_close": _r(prev),
        "chg": _r(_f(f[31])), "pct_chg": _r(_f(f[32])),
        "amplitude": _r(_f(f[43])),
        "volume": _r(vol, 2), "amount": _r(amt * 1e4, 2) if amt is not None else None,
        "turnover": _r(_f(f[38])), "vol_ratio": None,
        "pe_ttm": _r(_f(f[39])), "pb": _r(_f(f[46])),
        "mktcap": _r(mc * 1e8, 2) if mc is not None else None,
        "float_mktcap": _r(nmc * 1e8, 2) if nmc is not None else None,
        "source": "tencent", "fetched_at": fetched,
    }


def universe_from_db(conn):
    rows = conn.execute(
        "SELECT symbol, exch FROM market_quote "
        "WHERE date = (SELECT MAX(date) FROM market_quote) ORDER BY symbol").fetchall()
    return [(r["symbol"], r["exch"] or exch_of(r["symbol"])) for r in rows]


def fetch_rows(conn, source="auto", enrich=True):
    fetched = now_str()
    date = fetch_trade_date()
    log(f"交易日：{date}    抓取时间：{fetched}")

    rows = []
    if source in ("auto", "sina"):
        try:
            rows = fetch_sina_all(date, fetched)
        except Exception as e:  # noqa: BLE001
            log(f"  ! 新浪失败：{e}")
            if source == "sina":
                raise
    if len(rows) < MIN_FULL_ROWS and source == "auto":
        log("  新浪覆盖不足，改用东财分页 …")
        try:
            alt = []
            for page in range(1, 120):
                url = EM_CLIST + "?" + urllib.parse.urlencode({
                    "pn": page, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                    "fid": "f3", "fs": EM_FS, "fields": EM_FIELDS})
                raw = _http(url, EM_HEADERS, retries=3, what=f"东财第{page}页")
                data = (json.loads(raw.decode("utf-8")).get("data") or {})
                diff = data.get("diff") or []
                if not diff:
                    break
                for it in diff:
                    row = _norm_em(it, date, fetched)
                    if row:
                        alt.append(row)
                if len(diff) < 100:
                    break
                time.sleep(0.5)
            if len(alt) > len(rows):
                rows = alt
        except Exception as e:  # noqa: BLE001
            log(f"  ! 东财失败：{e}")
    if not rows:
        log("  主源均不可用，尝试腾讯兜底（需库里有上一交易日代码表）…")
        uni = universe_from_db(conn)
        if not uni:
            raise RuntimeError("无可用数据源，且库里没有代码表可兜底")
        rows = fetch_tx_all(uni, date, fetched)
    if len(rows) < MIN_FULL_ROWS:
        raise RuntimeError("全市场数据不完整：仅 %d 只，最低要求 %d 只，拒绝写入"
                           % (len(rows), MIN_FULL_ROWS))

    if enrich and rows:
        src = rows[0]["source"]
        if src != "sina":
            log("  非新浪数据，跳过东财行业补充")
        else:
            log("  尝试东财补充行业/量比 …")
            try:
                info = fetch_em_enrich()
                hit = 0
                for r in rows:
                    it = info.get(r["symbol"])
                    if not it:
                        continue
                    hit += 1
                    if it.get("industry"):
                        r["industry"] = it["industry"]
                    if r.get("vol_ratio") is None:
                        r["vol_ratio"] = _r(it.get("vol_ratio"))
                    if r.get("amplitude") is None:
                        r["amplitude"] = _r(it.get("amplitude"))
                log(f"  东财补充命中 {hit} 只（行业/量比）")
            except Exception as e:  # noqa: BLE001
                log(f"  ! 东财补充不可用，跳过：{type(e).__name__}: {str(e)[:90]}")
    return rows, date


def _norm_em(it, date, fetched):
    code = str(it.get("f12") or "").strip()
    name = str(it.get("f14") or "").strip()
    close, prev = _f(it.get("f2")), _f(it.get("f18"))
    if len(code) != 6 or not name or close is None or close <= 0:
        return None
    vol = _f(it.get("f5"))
    return {
        "symbol": code, "exch": exch_of(code), "name": name, "market": "A股",
        "board": board_of(code), "industry": (it.get("f100") or None), "date": date,
        "open": _r(_f(it.get("f17"))), "high": _r(_f(it.get("f15"))),
        "low": _r(_f(it.get("f16"))), "close": _r(close), "prev_close": _r(prev),
        "chg": _r(_f(it.get("f4"))), "pct_chg": _r(_f(it.get("f3"))),
        "amplitude": _r(_f(it.get("f7"))),
        "volume": _r(vol, 2), "amount": _r(_f(it.get("f6")), 2),
        "turnover": _r(_f(it.get("f8"))), "vol_ratio": _r(_f(it.get("f10"))),
        "pe_ttm": _r(_f(it.get("f9"))), "pb": _r(_f(it.get("f23"))),
        "mktcap": _r(_f(it.get("f20")), 2), "float_mktcap": _r(_f(it.get("f21")), 2),
        "source": "eastmoney", "fetched_at": fetched,
    }


# ------------------------------------------------------------------ 统计
def compute_breadth(rows, date):
    traded = [r for r in rows if r.get("close")]
    pcts = [r["pct_chg"] for r in traded if r.get("pct_chg") is not None]
    up = sum(1 for p in pcts if p > 0)
    down = sum(1 for p in pcts if p < 0)
    flat = len(pcts) - up - down
    lim_up = lim_down = 0
    for r in traded:
        p = r.get("pct_chg")
        if p is None:
            continue
        th = limit_threshold(r.get("board"), r.get("name"))
        if p >= th:
            lim_up += 1
        elif p <= -th:
            lim_down += 1
    pes = [r["pe_ttm"] for r in traded
           if r.get("pe_ttm") and 0 < r["pe_ttm"] < 500]
    return {
        "date": date, "total": len(rows),
        "up": up, "down": down, "flat": flat,
        "limit_up": lim_up, "limit_down": lim_down,
        "amount": sum(r["amount"] for r in traded if r.get("amount")),
        "median_pct": round(statistics.median(pcts), 2) if pcts else None,
        "pe_median": round(statistics.median(pes), 2) if pes else None,
        "source": rows[0]["source"] if rows else None,
        "updated_at": now_str(),
    }


# ------------------------------------------------------------------ 存储
def store_rows(conn, rows):
    if not rows:
        return 0
    dates = {r.get("date") for r in rows}
    if len(dates) != 1:
        raise ValueError("同一批行情必须属于同一个交易日")
    ph = ",".join("?" * len(COLS))
    sql = f"INSERT OR REPLACE INTO market_quote ({','.join(COLS)}) VALUES ({ph})"
    data = [tuple(r.get(c) for c in COLS) for r in rows]
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM market_quote WHERE date=?", (next(iter(dates)),))
        conn.executemany(sql, data)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return len(data)


def store_breadth(conn, b):
    conn.execute(
        "INSERT OR REPLACE INTO market_breadth "
        "(date,total,up,down,flat,limit_up,limit_down,amount,median_pct,pe_median,"
        "source,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (b["date"], b["total"], b["up"], b["down"], b["flat"], b["limit_up"],
         b["limit_down"], b["amount"], b["median_pct"], b["pe_median"],
         b["source"], b["updated_at"]))
    conn.commit()


def save_raw(rows, date):
    os.makedirs(RAW_DIR, exist_ok=True)
    path = os.path.join(RAW_DIR, f"{date}.json.gz")
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    return path


def load_raw(date):
    path = os.path.join(RAW_DIR, f"{date}.json.gz")
    if not os.path.exists(path):
        raise FileNotFoundError(f"没有原始留档：{path}")
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def load_from_db(conn, date=None):
    if date:
        rows = conn.execute("SELECT * FROM market_quote WHERE date=? ORDER BY symbol",
                            (date,)).fetchall()
        if not rows:
            raise SystemExit(f"库里没有 {date} 的全市场数据")
    else:
        date = conn.execute("SELECT MAX(date) FROM market_quote").fetchone()[0]
        if not date:
            raise SystemExit("market_quote 还是空的，先跑一次抓取（去掉 --no-fetch）")
        rows = conn.execute("SELECT * FROM market_quote WHERE date=? ORDER BY symbol",
                            (date,)).fetchall()
    return [dict(r) for r in rows], date


# ------------------------------------------------------------------ 导出
def export_csv(rows, date):
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"快照_{date}.csv")
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADERS)
        for r in sorted(rows, key=lambda x: x["symbol"]):
            w.writerow([r.get("symbol"), r.get("exch"), r.get("name"), r.get("board"),
                        r.get("industry") or "", r.get("date"), r.get("open"),
                        r.get("high"), r.get("low"), r.get("close"),
                        r.get("prev_close"), r.get("chg"), r.get("pct_chg"),
                        r.get("amplitude"), r.get("volume"), r.get("amount"),
                        r.get("turnover"), r.get("vol_ratio"), r.get("pe_ttm"),
                        r.get("pb"), r.get("mktcap"), r.get("float_mktcap"),
                        r.get("source"), r.get("fetched_at")])
    latest = os.path.join(OUT_DIR, "最新快照.csv")
    shutil.copyfile(path, latest)  # 二进制拷贝，保证 BOM 与换行不变
    return path, latest


def _top(rows, key, n, reverse=True):
    vals = [r for r in rows if r.get(key) is not None]
    return sorted(vals, key=lambda r: r[key], reverse=reverse)[:n]


def _pick(rows, args):
    out = rows
    if args.board:
        out = [r for r in out if r.get("board") == args.board]
    if args.exclude_st:
        out = [r for r in out
               if "ST" not in (r.get("name") or "").upper()
               and "退" not in (r.get("name") or "")]
    if args.min_amount is not None:
        out = [r for r in out if (r.get("amount") or 0) >= args.min_amount * 1e8]
    if args.min_turnover is not None:
        out = [r for r in out if (r.get("turnover") or 0) >= args.min_turnover]
    return out


def _list_rows(rows, n, key="pct_chg", reverse=True):
    picked = _top(rows, key, n, reverse=reverse)
    out = []
    for r in picked:
        out.append([r.get("symbol"), r.get("name"),
                    f"{r.get('close'):.2f}" if r.get("close") else "-",
                    f"{r.get('pct_chg'):+.2f}" if r.get("pct_chg") is not None else "-",
                    _yi(r.get("amount")),
                    f"{r.get('turnover'):.2f}" if r.get("turnover") is not None else "-",
                    r.get("board") or "-"])
    return out


LIST_HEADERS = ["代码", "名称", "收盘", "涨跌幅%", "成交额(亿)", "换手%", "板块"]


def build_report(rows, b, args, meta):
    n = args.top
    gain = _list_rows(rows, n, "pct_chg", True)
    lose = _list_rows(rows, n, "pct_chg", False)
    amt = _list_rows(rows, n, "amount", True)

    body = [
        f"# A股全市场日报 · {b['date']}", "",
        f"- 数据源：{src_cn(b['source'])}"
        f"{'（行业/量比由东财补充）' if any(r.get('industry') for r in rows) else ''}",
        f"- 覆盖：{b['total']} 只有成交（沪 2318 + 深 2905 + 北 357，全 A 口径）",
        f"- 生成：{meta.get('generated', now_str())}",
        f"- 耗时：{meta.get('elapsed', '-')} 秒",
        "", "## 市场温度", "",
        _md_table(["指标", "数值"], [
            ["上涨家数", b["up"]], ["下跌家数", b["down"]], ["平盘家数", b["flat"]],
            ["涨停(≥幅度上限)", b["limit_up"]], ["跌停(≤幅度下限)", b["limit_down"]],
            ["涨跌中位数", f"{b['median_pct']:+.2f}%" if b["median_pct"] is not None else "-"],
            ["两市成交额", f"{b['amount'] / 1e8:.0f} 亿元"],
            ["PE 中位数", b["pe_median"] if b["pe_median"] is not None else "-"],
        ]),
        "", f"## 涨幅榜 TOP {n}", "",
        _md_table(LIST_HEADERS, gain),
        "", f"## 跌幅榜 TOP {n}", "",
        _md_table(LIST_HEADERS, lose),
        "", f"## 成交额榜 TOP {n}", "",
        _md_table(LIST_HEADERS, amt), "",
    ]

    flt = _pick(rows, args)
    if len(flt) != len(rows):
        body += [f"## 筛选结果（{len(flt)} 只）", "",
                 f"条件：成交额≥{args.min_amount}亿 "
                 f"换手≥{args.min_turnover}% 板块={args.board} "
                 f"剔除ST={args.exclude_st}".strip(), "",
                 _md_table(LIST_HEADERS, _list_rows(flt, n)), ""]
    return "\n".join(body)


def print_report(rows, b, args, meta):
    n = args.top
    med = f"{b['median_pct']:+.2f}%" if b["median_pct"] is not None else "-"
    log("")
    log(f"A股全市场快照 · {b['date']}"
        f"    覆盖 {b['total']} 只    源 {src_cn(b['source'])}")
    log(f"上涨 {b['up']}  下跌 {b['down']}  平盘 {b['flat']}   "
        f"涨停 {b['limit_up']}  跌停 {b['limit_down']}   "
        f"成交额 {b['amount'] / 1e8:.0f} 亿   中位数 {med}")
    for title, key, rev in (("涨幅榜", "pct_chg", True),
                            ("跌幅榜", "pct_chg", False),
                            ("成交额榜", "amount", True)):
        log("")
        log(f"【{title} TOP {n}】")
        log(_table(LIST_HEADERS, _list_rows(rows, n, key, rev)))
    flt = _pick(rows, args)
    if len(flt) != len(rows):
        log("")
        log(f"【筛选结果 {len(flt)} 只】")
        log(_table(LIST_HEADERS, _list_rows(flt, n)))
    log("")


def export_md(text, date):
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"日报_{date}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    latest = os.path.join(OUT_DIR, "最新日报.md")
    shutil.copyfile(path, latest)
    return path, latest


# ------------------------------------------------------------------ 体检
def do_check(conn, db_path):
    size = os.path.getsize(db_path) if os.path.exists(db_path) else 0
    log(f"库：{db_path}  {size / 1e6:.1f} MB")
    ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
    log(f"integrity_check: {ok}")
    tbl = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    log("表：" + "  ".join(tbl))
    n = conn.execute("SELECT COUNT(*) FROM market_quote").fetchone()[0]
    log(f"market_quote 总行数：{n}")
    rows = conn.execute(
        "SELECT date, COUNT(*) n, ROUND(SUM(amount)/1e8,0) amt "
        "FROM market_quote GROUP BY date ORDER BY date DESC LIMIT 10").fetchall()
    for r in rows:
        log(f"  {r['date']}  {r['n']:>5} 只  {r['amt'] or 0:>8.0f} 亿")
    log("最近一日字段覆盖率：")
    last = conn.execute("SELECT MAX(date) FROM market_quote").fetchone()[0]
    if last:
        for c in ("close", "prev_close", "pct_chg", "amount", "turnover",
                  "pe_ttm", "pb", "mktcap", "industry", "vol_ratio"):
            hit = conn.execute(
                f"SELECT COUNT({c}) FROM market_quote WHERE date=?", (last,)).fetchone()[0]
            tot = conn.execute("SELECT COUNT(*) FROM market_quote WHERE date=?",
                               (last,)).fetchone()[0]
            log(f"  {c:<12} {hit:>5}/{tot}")
    b = conn.execute("SELECT * FROM market_breadth ORDER BY date DESC LIMIT 3").fetchall()
    for r in b:
        log(f"  温度 {r['date']}  涨{r['up']} 跌{r['down']} 涨停{r['limit_up']} "
            f"跌停{r['limit_down']} 中位{r['median_pct']}")
    return 0


# ------------------------------------------------------------------ 主流程
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="A股全市场每日快照（新浪为主、东财补充行业、腾讯兜底）")
    ap.add_argument("--db", default=None, help="数据库路径，默认 数据\\量化.db")
    ap.add_argument("--date", default=None, help="指定交易日 YYYY-MM-DD（读库）")
    ap.add_argument("--no-fetch", action="store_true", help="不联网，用库里数据出日报")
    ap.add_argument("--from-raw", default=None, metavar="DATE",
                    help="从 数据\\全市场\\raw\\DATE.json.gz 重新入库")
    ap.add_argument("--check", action="store_true", help="数据体检")
    ap.add_argument("--top", type=int, default=15, help="榜单条数（默认 15）")
    ap.add_argument("--min-amount", type=float, default=None, help="成交额下限（亿元）")
    ap.add_argument("--min-turnover", type=float, default=None, help="换手率下限（%%）")
    ap.add_argument("--board", default=None,
                    help="板块过滤：主板/创业板/科创板/北交所")
    ap.add_argument("--exclude-st", action="store_true", help="剔除 ST/退市")
    ap.add_argument("--no-enrich", action="store_true", help="跳过东财行业补充")
    ap.add_argument("--no-export", action="store_true", help="不导出 CSV/Markdown")
    ap.add_argument("--source", choices=["auto", "sina", "tx"], default="auto")
    args = ap.parse_args(argv)

    db = os.path.abspath(args.db or DB_PATH)
    conn = H.connect(db)
    conn.execute("PRAGMA busy_timeout=15000")
    H.init_db(conn)

    if args.check:
        return do_check(conn, db)

    t_start = time.time()
    meta = {}

    if args.from_raw:
        rows = load_raw(args.from_raw)
        date = args.from_raw
        for r in rows:
            r.setdefault("fetched_at", now_str())
        log(f"从原始留档重建：{date}   {len(rows)} 只")
    elif args.no_fetch or args.date:
        rows, date = load_from_db(conn, args.date)
        log(f"读库：{date}   {len(rows)} 只")
    else:
        rows, date = fetch_rows(conn, source=args.source, enrich=not args.no_enrich)
        if len(rows) < 4000:
            log(f"  ! 注意：只拿到 {len(rows)} 只，明显少于全市场（约 5900）")

    if not rows:
        log("没有数据，退出")
        return 1

    b = compute_breadth(rows, date)
    stored = store_rows(conn, rows)
    store_breadth(conn, b)
    H.set_meta(conn, "market_last_date", date)
    H.set_meta(conn, "market_last_fetch", now_str())
    H.set_meta(conn, "market_rows", str(stored))
    H.set_meta(conn, "market_source", b["source"] or "")
    conn.commit()

    if not args.no_fetch and not args.date and not args.from_raw:
        try:
            p = save_raw(rows, date)
            log(f"原始留档：{p}")
        except Exception as e:  # noqa: BLE001
            log(f"  ! 原始留档失败：{e}")

    meta["elapsed"] = f"{time.time() - t_start:.1f}"
    report = build_report(rows, b, args, meta)
    if not args.no_export:
        try:
            csv1, csv2 = export_csv(rows, date)
            md1, md2 = export_md(report, date)
            log(f"导出：{os.path.basename(csv1)} / {os.path.basename(md1)}"
                f"（另存 最新快照.csv / 最新日报.md）")
        except Exception as e:  # noqa: BLE001
            log(f"  ! 导出失败：{e}")

    print_report(rows, b, args, meta)
    log(f"入库 {stored} 行 → market_quote（date={date}），耗时 {meta['elapsed']}s")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        log("已中断")
        sys.exit(130)

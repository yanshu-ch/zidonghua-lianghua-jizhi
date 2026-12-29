# -*- coding: utf-8 -*-
"""自动值守（常驻）：无人值守地干两件事

1) 审批台：有人提交标的申请 -> 自动校验 + 抓日线 + 入池（失败则标记 rejected）
2) 每日收盘后自动更新池内标的日线：A股 15:05 / 港股 16:05 / 美股 05:05；另 15:20 跑全市场快照

开关：删/建 输出\\_停止值守.flag 可随时停/恢复自动审核（日线更新不受影响）
日志：输出\\值守.log

用法：
  python 自动值守.py once        立刻跑一轮（审核 + 到点的日线任务）
  python 自动值守.py auto        只跑一轮自动审核
  python 自动值守.py update cn   立刻更新池内 A 股日线（cn / us / hk）
  python 自动值守.py daemon      常驻
  python 自动值守.py status      看状态
"""
import datetime
import json
import os
import subprocess
import sys
import time
import traceback
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "数据", "量化.db")
OUT = os.path.join(BASE, "输出")
LOG = os.path.join(OUT, "值守.log")
FLAG = os.path.join(OUT, "_停止值守.flag")
STATE = os.path.join(OUT, "值守状态.json")
ERRLOG = os.path.join(OUT, "错误日志.txt")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

# 全局每天最多自动入池多少只（防止刷申请把数据源和磁盘打爆）
DAILY_CAP = 20
# 定时任务当天最多尝试次数，以及第 1、2 次失败后的重试间隔（分钟）
MAX_JOB_FAILS = 3
JOB_RETRY_MINUTES = (15, 30)

SR_DDL = """
CREATE TABLE IF NOT EXISTS symbol_request (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL, name TEXT, market TEXT DEFAULT 'A股',
    asset_type TEXT DEFAULT '股票', reason TEXT, user_id INTEGER, user_email TEXT,
    status TEXT NOT NULL DEFAULT 'pending', note TEXT, created_at TEXT NOT NULL,
    decided_at TEXT, done_at TEXT
)
"""


def now():
    return datetime.datetime.now()


def ts():
    return now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg):
    line = "[%s] %s" % (ts(), msg)
    print(line)
    try:
        os.makedirs(OUT, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def log_failure(job, exc=None, context="", tb_text=None):
    """把一次失败的报错原文和完整堆栈写进 错误日志.txt，并在主日志里留一行。

    主日志只放一行摘要（防止多行子进程输出刷屏）；错误日志里保留
    原始 str(exc)、repr(exc) 和完整 Traceback，不截断。
    """
    typ = type(exc).__name__ if exc is not None else "Exception"
    msg = str(exc) if exc is not None else ""
    rep = repr(exc) if exc is not None else ""
    if tb_text is None and exc is not None:
        tb_text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    if not tb_text:
        tb_text = "(无堆栈)"
    shown = " ".join(msg.splitlines())
    if len(shown) > 400:
        shown = shown[:400] + "…"
    head = "[失败原文] %s%s | %s: %s" % (
        job, (" [" + context + "]") if context else "", typ, shown)
    log(head + "（全文见 错误日志.txt）")
    try:
        os.makedirs(OUT, exist_ok=True)
        with open(ERRLOG, "a", encoding="utf-8") as f:
            f.write("\n" + "=" * 80 + "\n")
            f.write("时间: %s\n" % ts())
            f.write("场景: %s\n" % job)
            if context:
                f.write("上下文: %s\n" % context)
            f.write("异常类型: %s\n" % typ)
            f.write("报错原文(str):\n%s\n" % msg)
            f.write("异常表示(repr): %s\n" % rep)
            f.write("Traceback（原始堆栈）:\n%s\n" % tb_text.rstrip())
    except Exception as le:
        log("[错误日志写入失败] %r" % (le,))


def conn():
    import sqlite3
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute(SR_DDL)
    c.execute("CREATE INDEX IF NOT EXISTS idx_sr_status ON symbol_request(status)")
    c.commit()
    return c


# ---------- 抓数据 ----------

def _http(url, referer="https://finance.sina.com.cn/", encoding="utf-8", timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": referer, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    try:
        return raw.decode(encoding)
    except UnicodeDecodeError:
        return raw.decode("gbk", "ignore")


def sina_code(symbol):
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


def fetch_cn(symbol, count=1500):
    """A股日线（新浪，前复权）-> (name, [(date, open, high, low, close, volume)])"""
    code = sina_code(symbol)
    if not code:
        raise ValueError("不是 6 位 A 股代码：%s" % symbol)
    url = ("https://quotes.sina.cn/cn/api/jsonp_v2.php/var/CN_MarketDataService.getKLineData?"
           "symbol=%s&scale=240&ma=no&datalen=%d" % (code, count))
    txt = _http(url)
    i, j = txt.find("["), txt.rfind("]")
    if i < 0 or j <= i:
        raise ValueError("无行情数据：%s" % symbol)
    arr = json.loads(txt[i:j + 1])
    rows = []
    for it in arr:
        try:
            rows.append((it["day"], float(it["open"]), float(it["high"]),
                         float(it["low"]), float(it["close"]), float(it["volume"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not rows:
        raise ValueError("解析不出 K 线：%s" % symbol)
    try:
        t = _http("https://hq.sinajs.cn/list=" + code, encoding="gbk")
        name = t.split('"')[1].split(",")[0].strip() or symbol
    except Exception:
        name = symbol
    return name, rows


def fetch_us(symbol, count=800):
    """美股日线（腾讯前复权 usfqkline）-> (name, rows)

    每次拉取 2021-01-01 以来完整历史（每页 640 根，最多 8 页），
    前复权因子变化时整段一起更新。count 仅为兼容旧调用保留。
    """
    symbol = symbol.strip().upper()
    # 先查实时行情，拿腾讯的美股代码（例如 NVDA -> NVDA.OQ、SPY -> SPY.AM）
    qurl = "https://qt.gtimg.cn/q=us" + symbol
    t = _http(qurl, referer="https://gu.qq.com/", encoding="gbk", timeout=20)
    i, j = t.find('"'), t.rfind('"')
    if i < 0 or j <= i:
        raise ValueError("腾讯美股行情无返回：%s" % symbol)
    parts = t[i + 1:j].split("~")
    if len(parts) < 3 or not parts[2].strip():
        raise ValueError("腾讯美股代码解析失败：%s" % symbol)
    us_code = parts[2].strip().upper()
    if not us_code.startswith(symbol + "."):
        raise ValueError("腾讯美股代码异常：%s -> %s" % (symbol, us_code))
    code = "us" + us_code

    rows_by_date = {}
    end = ""
    for page in range(8):
        param = "%s,day,,%s,640,qfq" % (code, end)
        url = "https://web.ifzq.gtimg.cn/appstock/app/usfqkline/get?param=" + param
        d = json.loads(_http(url, referer="https://gu.qq.com/", timeout=25))
        node = (d.get("data") or {}).get(code) or {}
        k = node.get("qfqday")
        if not k:
            raise ValueError("腾讯美股日线无数据：%s（%s，第%d页）" % (symbol, code, page + 1))
        before = len(rows_by_date)
        for x in k:
            try:
                day = str(x[0])
                datetime.date.fromisoformat(day)
                o, cl, h, l, v = (float(x[1]), float(x[2]), float(x[3]),
                                  float(x[4]), float(x[5]))
            except (IndexError, TypeError, ValueError):
                continue
            if not (o > 0 and h > 0 and l > 0 and cl > 0 and h >= max(o, cl) and l <= min(o, cl)):
                continue
            rows_by_date[day] = (day, o, h, l, cl, v)
        if len(rows_by_date) == before:
            break
        earliest = min(rows_by_date)
        if earliest <= "2021-01-01":
            break
        end = (datetime.date.fromisoformat(earliest) - datetime.timedelta(days=1)).isoformat()
        time.sleep(0.25)

    rows = sorted(r for r in rows_by_date.values() if r[0] >= "2021-01-01")
    if not rows:
        raise ValueError("腾讯美股日线解析为空：%s" % symbol)
    return symbol, rows


def fetch_hk(symbol, count=800):
    """港股日线（腾讯前复权）-> (name, rows)"""
    code = "hk" + symbol.strip().upper().replace(".HK", "")
    if count > 800:
        end = datetime.date.today().isoformat()
        start = (datetime.date.today() - datetime.timedelta(days=2200)).isoformat()
        param = "%s,day,%s,%s,%d,qfq" % (code, start, end, int(count))
    else:
        param = "%s,day,,,%d,qfq" % (code, max(80, int(count)))
    url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=" + param)
    d = json.loads(_http(url, referer="https://gu.qq.com/"))
    node = (d.get("data") or {}).get(code) or {}
    k = node.get("qfqday") or node.get("day") or []
    rows = []
    for x in k:
        try:
            rows.append((x[0], float(x[1]), float(x[3]),
                         float(x[4]), float(x[2]), float(x[5])))
        except (IndexError, TypeError, ValueError):
            continue
    if not rows:
        raise ValueError("港股无数据：%s" % symbol)
    return symbol, rows


def market_of(symbol):
    s = symbol.strip().upper()
    if s.endswith(".HK"):
        return "港股"
    return "A股" if s.isdigit() else "美股"


def fetch_any(symbol, count=1500):
    market = market_of(symbol)
    if market == "A股":
        return fetch_cn(symbol, count)
    if market == "港股":
        return fetch_hk(symbol, count)
    return fetch_us(symbol, count)


def asset_type_of(symbol, name=""):
    s = symbol.strip().upper()
    if s in {"QQQ", "SPY", "DIA", "IWM"}:
        return "ETF"
    if s.endswith(".HK"):
        return "股票"
    if s.isdigit() and s.startswith(("51", "50", "56", "58", "15", "16")):
        return "ETF"
    return "股票"


# ---------- 入库 ----------

def upsert(conn, symbol, name, market, asset_type, rows, write_csv=False):
    conn.executemany(
        "INSERT INTO kline(symbol,name,market,asset_type,date,open,high,low,close,volume,adj) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,'qfq') "
        "ON CONFLICT(symbol,date) DO UPDATE SET open=excluded.open,high=excluded.high,"
        "low=excluded.low,close=excluded.close,volume=excluded.volume,name=excluded.name",
        [(symbol, name, market, asset_type, r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows])
    old = conn.execute("SELECT first_date FROM instrument WHERE symbol=?", (symbol,)).fetchone()
    first = rows[0][0]
    if old and old[0] and old[0] < first:
        first = old[0]
    conn.execute(
        "INSERT INTO instrument(symbol,name,market,asset_type,source,first_date,last_date,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?) "
        "ON CONFLICT(symbol) DO UPDATE SET name=excluded.name,market=excluded.market,"
        "asset_type=excluded.asset_type,source=excluded.source,last_date=excluded.last_date,"
        "updated_at=excluded.updated_at",
        (symbol, name, market, asset_type, "auto", first, rows[-1][0], ts()))
    conn.commit()
    if write_csv:
        path = os.path.join(BASE, "数据", symbol + ".csv")
        try:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write("date,open,close,high,low,volume\n")
                for dt, o, h, l, cl, v in rows:
                    f.write("%s,%.4f,%.4f,%.4f,%.4f,%.0f\n" % (dt, o, cl, h, l, v))
        except Exception as e:
            log_failure("写 CSV 失败 %s" % symbol, e, context="数据库已更新，CSV 未更新",
                        tb_text=traceback.format_exc())


def load_cfg():
    with open(os.path.join(BASE, "配置.json"), encoding="utf-8") as f:
        return json.load(f)


def sync_config_instruments(bootstrap=True, c=None, force=False):
    """把配置里的标的同步到 instrument；新标的自动补齐历史日线。"""
    own = c is None
    c = c or conn()
    cfg = load_cfg()
    ok = fail = 0
    try:
        for it in cfg["股票池"]:
            sym = it["代码"]
            market = it["市场"]
            asset_type = it.get("类型", asset_type_of(sym, it.get("名称", "")))
            c.execute(
                "INSERT INTO instrument(symbol,name,market,asset_type,source,first_date,last_date,updated_at) "
                "VALUES(?,?,?,?,?,NULL,NULL,?) "
                "ON CONFLICT(symbol) DO UPDATE SET name=excluded.name,market=excluded.market,"
                "asset_type=excluded.asset_type,source=excluded.source,updated_at=excluded.updated_at",
                (sym, it["名称"], market, asset_type, "config", ts()),
            )
            c.commit()
            n = c.execute("SELECT COUNT(*) FROM kline WHERE symbol=?", (sym,)).fetchone()[0]
            if not bootstrap or (not force and n >= 120):
                continue
            try:
                nm, kl = fetch_any(sym, 1500)
                upsert(c, sym, it["名称"] or nm, market, asset_type, kl, write_csv=True)
                ok += 1
                log("补齐历史 %s %s：%d 条，%s ~ %s"
                    % (sym, it["名称"], len(kl), kl[0][0], kl[-1][0]))
            except Exception as e:
                fail += 1
                log_failure("补齐历史失败 %s" % sym, e, context="配置标的同步",
                            tb_text=traceback.format_exc())
            time.sleep(0.3)
    finally:
        if own:
            c.close()
    if ok or fail:
        log("配置标的同步完成：补齐 %d，失败 %d" % (ok, fail))
    return ok, fail


# ---------- 自动审批 ----------

def auto_approve(limit=5):
    if os.path.exists(FLAG):
        return 0
    c = conn()
    done = 0
    try:
        # 全局每日上限：防止有人刷申请把抓取打爆（超出部分留在 pending 等明天）
        today = now().strftime("%Y-%m-%d")
        used = c.execute("SELECT count(*) FROM symbol_request WHERE status='done' AND done_at LIKE ?",
                         (today + "%",)).fetchone()[0]
        room = DAILY_CAP - used
        if room <= 0:
            return 0
        limit = min(limit, room)
        rows = c.execute("SELECT * FROM symbol_request WHERE status='pending' ORDER BY id LIMIT ?",
                         (limit,)).fetchall()
        for r in rows:
            sym = (r["symbol"] or "").strip()
            try:
                if not (sym.isdigit() and len(sym) == 6):
                    raise ValueError("只支持 6 位 A 股代码")
                name, kl = fetch_any(sym, 1500)
                if len(kl) < 120:
                    raise ValueError("历史太短（%d 根），不适合做回测" % len(kl))
                upsert(c, sym, r["name"] or name, market_of(sym), asset_type_of(sym), kl, write_csv=True)
                c.execute("UPDATE symbol_request SET status='done', done_at=?, name=?, note=? WHERE id=?",
                          (ts(), r["name"] or name, "自动入池：%d 条，%s ~ %s" % (len(kl), kl[0][0], kl[-1][0]), r["id"]))
                c.commit()
                done += 1
                log("自动入池 %s %s（%d 条）" % (sym, r["name"] or name, len(kl)))
            except Exception as e:
                msg = str(e)
                log_failure("申请审核失败 %s" % sym, e, context="申请 id=%s" % r["id"],
                            tb_text=traceback.format_exc())
                net_like = any(k in msg for k in (
                    "timed out", "timeout", "Connection", "URLError", "reset",
                    "RemoteDisconnected", "getaddrinfo", "Temporary failure",
                    "无行情数据", "解析不出", "美股无数据"))
                if net_like:
                    # 网络抖一下不该把用户的申请判死：累计 3 次再拒
                    tries = 0
                    note = (r["note"] or "")
                    if note.startswith("重试"):
                        try:
                            tries = int(note.split(":")[0].replace("重试", "").strip())
                        except Exception:
                            tries = 0
                    tries += 1
                    if tries >= 3:
                        c.execute("UPDATE symbol_request SET status='rejected', decided_at=?, note=? WHERE id=?",
                                  (ts(), "自动拒绝（%d 次抓取失败）：%s" % (tries, msg[:100]), r["id"]))
                        c.commit()
                        log("自动拒绝 %s：连续 %d 次抓取失败" % (sym, tries))
                    else:
                        c.execute("UPDATE symbol_request SET note=? WHERE id=?",
                                  ("重试%d: %s" % (tries, msg[:80]), r["id"]))
                        c.commit()
                        log("网络异常，保持待审 %s（第 %d 次）：%s" % (sym, tries, msg[:80]))
                else:
                    c.execute("UPDATE symbol_request SET status='rejected', decided_at=?, note=? WHERE id=?",
                              (ts(), "自动拒绝：" + msg[:120], r["id"]))
                    c.commit()
                    log("自动拒绝 %s：%s" % (sym, msg[:120]))
            time.sleep(0.6)
    finally:
        c.close()
    return done


# ---------- 每日更新 ----------

def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as e:
        log_failure("读取值守状态失败", e, tb_text=traceback.format_exc())
        return {}


def save_state(st):
    try:
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
    except Exception as e:
        log_failure("保存值守状态失败", e, tb_text=traceback.format_exc())


def rebuild_snapshots():
    import 历史库 as H
    c = H.connect()
    try:
        counts = H.rebuild_snapshots(conn=c)
    finally:
        c.close()
    total = sum(counts.values())
    log("策略快照已重算：%d 行，%d 只标的" % (total, len(counts)))
    return counts


def update_pool(market="A股", count=40, write_csv=False):
    c = conn()
    ok = fail = 0
    try:
        sync_config_instruments(bootstrap=True, c=c)
        syms = [(r["symbol"], r["name"]) for r in
                c.execute("SELECT symbol,name FROM instrument WHERE market=?", (market,)).fetchall()]
        if not syms:
            return 0, 0
        for sym, name in syms:
            try:
                nm, kl = fetch_any(sym, count)
                upsert(c, sym, name or nm, market, asset_type_of(sym), kl,
                       write_csv=write_csv)
                ok += 1
                last = kl[-1][0]
                log("日线更新 %s %s -> %s" % (sym, name or nm, last))
            except Exception as e:
                fail += 1
                log_failure("日线更新失败 %s" % sym, e, context="市场=%s" % market,
                            tb_text=traceback.format_exc())
            time.sleep(0.6)
    finally:
        c.close()
    if ok:
        rebuild_snapshots()
    return ok, fail


def run_market_snapshot():
    script = os.path.join(BASE, "全市场.py")
    if not os.path.exists(script):
        return
    p = subprocess.run([sys.executable, script], cwd=BASE, capture_output=True, timeout=900)
    out = (p.stdout or b"").decode("utf-8", "replace")
    err = (p.stderr or b"").decode("utf-8", "replace")
    tail = out[-400:]
    log("全市场快照 退出码=%s %s" % (p.returncode, tail.replace("\n", " ")[-200:]))
    if p.returncode != 0:
        raise RuntimeError(
            "全市场快照失败：退出码=%s\n--- STDOUT 原文 ---\n%s\n--- STDERR 原文 ---\n%s"
            % (p.returncode, out, err))


def run_daily_signal():
    script = os.path.join(BASE, "每日信号.ps1")
    if not os.path.exists(script):
        raise RuntimeError("找不到每日信号脚本")
    exe = os.path.join(os.environ.get("WINDIR", r"C:\Windows"),
                       "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    p = subprocess.run(
        [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
        cwd=BASE, capture_output=True, timeout=1800,
    )
    out = (p.stdout or b"").decode("utf-8", "replace")
    err = (p.stderr or b"").decode("utf-8", "replace")
    tail = out[-400:]
    log("每日信号结束：退出码=%s %s" % (p.returncode, tail.replace("\n", " ")[-200:]))
    if p.returncode != 0:
        raise RuntimeError(
            "每日信号失败：退出码=%s\n--- STDOUT 原文 ---\n%s\n--- STDERR 原文 ---\n%s\n"
            "（各步骤的完整原始输出见 输出\\信号日志.txt）" % (p.returncode, out, err))


def due_jobs(t, st):
    """返回此刻该跑的定时任务列表"""
    day = t.strftime("%Y-%m-%d")

    def ready(key):
        if st.get("paused_" + key) == day:
            return False
        until = st.get("retry_" + key)
        return not until or t.isoformat() >= until

    jobs = []
    is_weekday = t.weekday() < 5
    if t.hour * 60 + t.minute >= 5 and st.get("last_daily") != day and ready("daily"):
        jobs.append(("daily", run_daily_signal))
    if is_weekday and t.hour * 60 + t.minute >= 15 * 60 + 5 and st.get("last_cn") != day and ready("cn"):
        jobs.append(("cn", lambda: update_pool("A股", 40, write_csv=True)))
    if is_weekday and t.hour * 60 + t.minute >= 15 * 60 + 20 and st.get("last_mkt") != day and ready("mkt"):
        jobs.append(("mkt", run_market_snapshot))
    if is_weekday and t.hour * 60 + t.minute >= 16 * 60 + 5 and st.get("last_hk") != day and ready("hk"):
        jobs.append(("hk", lambda: update_pool("港股", 40, write_csv=True)))
    if t.hour * 60 + t.minute >= 5 * 60 + 5 and st.get("last_us") != day and ready("us"):
        jobs.append(("us", lambda: update_pool("美股", 40, write_csv=True)))
    return jobs


def note_failure(st, key, t):
    """记一次失败：15 分钟后重试，当天累计 3 次后暂停到第二天。返回等待分钟数，None=已暂停。"""
    day = t.strftime("%Y-%m-%d")
    try:
        fails = int(st.get("fails_" + key, 0)) if st.get("fails_day_" + key) == day else 0
    except (TypeError, ValueError):
        fails = 0
    fails += 1
    st["fails_" + key] = fails
    st["fails_day_" + key] = day
    if fails >= MAX_JOB_FAILS:
        st["paused_" + key] = day
        st.pop("retry_" + key, None)
        return None
    minutes = JOB_RETRY_MINUTES[min(fails - 1, len(JOB_RETRY_MINUTES) - 1)]
    st["retry_" + key] = (t + datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")
    return minutes


def tick():
    n = auto_approve()
    st = load_state()
    t = now()
    day = t.strftime("%Y-%m-%d")
    for key, fn in due_jobs(t, st):
        try:
            result = fn()
            if key in ("cn", "hk", "us") and isinstance(result, tuple) and result[1] > 0:
                raise RuntimeError("%s 更新有 %d 只失败" % (key, result[1]))
        except Exception as e:
            tb = traceback.format_exc()
            minutes = note_failure(st, key, t)
            attempt = st.get("fails_" + key, 0)
            if minutes is None:
                tail = "今日已连续失败 %d 次，暂停到明天再试" % attempt
            else:
                tail = "将在 %d 分钟后重试（今日第 %d 次失败）" % (minutes, attempt)
            log_failure("定时任务 %s 失败" % key, e, context=tail, tb_text=tb)
            log("定时任务 %s %s" % (key, tail))
        else:
            st["last_" + key] = day
            for prefix in ("retry_", "fails_", "fails_day_", "paused_"):
                st.pop(prefix + key, None)
        save_state(st)
    return n


def run_forever():
    log("自动值守启动：每60秒扫申请；每日00:05信号链 / A股15:05 / 全市场15:20 / 港股16:05 / 美股05:05")
    while True:
        try:
            tick()
        except Exception as e:
            log_failure("tick 异常", e, tb_text=traceback.format_exc())
        time.sleep(60)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    args = sys.argv[1:]
    cmd = args[0] if args else "status"
    if cmd == "once":
        n = tick()
        print("本轮自动入池 %d 条" % n)
    elif cmd == "auto":
        print("本轮自动入池 %d 条" % auto_approve())
    elif cmd == "snapshots":
        counts = rebuild_snapshots()
        print("策略快照重算完成：%d 行" % sum(counts.values()))
    elif cmd == "sync":
        ok, fail = sync_config_instruments(bootstrap=True, force="--force" in args)
        print("配置标的历史同步完成：成功 %d 失败 %d" % (ok, fail))
    elif cmd == "update":
        mk = {"cn": "A股", "us": "美股", "hk": "港股"}.get(args[1] if len(args) > 1 else "cn", "A股")
        ok, fail = update_pool(mk, 40, write_csv=True)
        print("%s 更新完成：成功 %d 失败 %d" % (mk, ok, fail))
        if fail:
            sys.exit(1)
    elif cmd == "daemon":
        run_forever()
    elif cmd == "status":
        c = conn()
        try:
            print("instrument:", [r[0] + "=" + r[1] for r in c.execute("select symbol,name from instrument order by symbol")])
            for stt in ("pending", "done", "rejected", "approved", "failed"):
                n = c.execute("select count(*) from symbol_request where status=?", (stt,)).fetchone()[0]
                if n:
                    print("  %-9s %d" % (stt, n))
            print("停止审核开关:", "已开启（不自动审批）" if os.path.exists(FLAG) else "未开启")
            print("上次定时:", load_state())
        finally:
            c.close()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()

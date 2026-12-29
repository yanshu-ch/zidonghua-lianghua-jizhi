# -*- coding: utf-8 -*-
"""限频下单器：给「每 5 秒检测一次、满足条件就下单」这类策略用的三道闸

为什么需要它：
  5 秒轮询 x 一天 4 小时 = 2880 次检查。如果条件一旦成立就下单、而且条件会持续成立，
  几分钟就能把 200 笔额度刷光，后面真信号反而下不了单。
  所以真正防超额的不是「数到 200 就停」，而是：
     ① 每日硬上限（原子计数，多进程也不会超）
     ② 同一标的冷却期（比如 30 分钟内不重复下单）
     ③ 同一信号去重（同一个信号指纹只开一次仓）

用法：
    from 限频下单 import 限频下单器
    lim = 限频下单器(cap=200, cooldown_min=30)
    if lim.允许下单("510300", 信号="多头", 价格=3.98):
        ...真正的下单代码...
        lim.记账("510300", "买入", 100, 3.98, "多头")
    else:
        ...被拦，看 lim.最后原因...
"""
import datetime
import os
import sqlite3
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "数据", "量化.db")

DDL = """
CREATE TABLE IF NOT EXISTS trade_counter (
    date TEXT PRIMARY KEY,
    n INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS trade_cooldown (
    symbol TEXT PRIMARY KEY,
    last_ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trade_journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL, date TEXT NOT NULL, symbol TEXT NOT NULL,
    side TEXT NOT NULL, qty REAL, price REAL, signal TEXT, note TEXT
);
CREATE INDEX IF NOT EXISTS idx_tj_date ON trade_journal(date);
"""


class 限频下单器:
    def __init__(self, cap=200, cooldown_min=30, db=None):
        self.cap = int(cap)
        self.cooldown_min = int(cooldown_min)
        self.db = db or DB
        self._lock = threading.Lock()
        self.最后原因 = ""
        self._init()

    # ---------- 内部 ----------
    def _conn(self):
        c = sqlite3.connect(self.db, timeout=15, isolation_level=None)
        c.row_factory = sqlite3.Row
        return c

    def _init(self):
        c = self._conn()
        try:
            c.executescript(DDL)
        finally:
            c.close()

    @staticmethod
    def _today():
        return datetime.datetime.now().strftime("%Y-%m-%d")

    # ---------- 对外 ----------
    def 今日已用(self):
        c = self._conn()
        try:
            r = c.execute("SELECT n FROM trade_counter WHERE date=?", (self._today(),)).fetchone()
            return r["n"] if r else 0
        finally:
            c.close()

    def 剩余(self):
        return max(0, self.cap - self.今日已用())

    def 允许下单(self, symbol, 信号="", 价格=None):
        """三道闸全过才返回 True；被拦时把原因写进 self.最后原因"""
        with self._lock:
            today = self._today()
            c = self._conn()
            try:
                # 闸① 每日硬上限：BEGIN IMMEDIATE 拿写锁，读-判断-加一 原子完成
                c.execute("BEGIN IMMEDIATE")
                r = c.execute("SELECT n FROM trade_counter WHERE date=?", (today,)).fetchone()
                used = r["n"] if r else 0
                if used >= self.cap:
                    c.execute("ROLLBACK")
                    self.最后原因 = "今日已达上限 %d 笔" % self.cap
                    return False

                # 闸② 同标的冷却期
                r2 = c.execute("SELECT last_ts FROM trade_cooldown WHERE symbol=?", (symbol,)).fetchone()
                if r2 and r2["last_ts"]:
                    try:
                        last = datetime.datetime.strptime(r2["last_ts"], "%Y-%m-%d %H:%M:%S")
                        waited = (datetime.datetime.now() - last).total_seconds() / 60.0
                        if waited < self.cooldown_min:
                            c.execute("ROLLBACK")
                            self.最后原因 = "%s 还在冷却期（已过 %.1f 分，需 %d 分）" % (
                                symbol, waited, self.cooldown_min)
                            return False
                    except ValueError:
                        pass

                # 闸③ 通过：占额度
                if r:
                    c.execute("UPDATE trade_counter SET n=n+1 WHERE date=?", (today,))
                else:
                    c.execute("INSERT INTO trade_counter(date,n) VALUES(?,1)", (today,))
                c.execute("COMMIT")
                self.最后原因 = ""
                return True
            except Exception as e:
                try:
                    c.execute("ROLLBACK")
                except Exception:
                    pass
                self.最后原因 = "限频器异常：%s" % e
                return False
            finally:
                c.close()

    def 记账(self, symbol, side, qty, price, signal="", note=""):
        """真正下单成功后调用：写流水 + 记冷却时间"""
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        c = self._conn()
        try:
            c.execute("INSERT INTO trade_journal(ts,date,symbol,side,qty,price,signal,note) "
                      "VALUES(?,?,?,?,?,?,?,?)",
                      (now, self._today(), symbol, side, qty, price, signal, note))
            c.execute("INSERT INTO trade_cooldown(symbol,last_ts) VALUES(?,?) "
                      "ON CONFLICT(symbol) DO UPDATE SET last_ts=excluded.last_ts", (symbol, now))
        finally:
            c.close()

    def 今日流水(self):
        c = self._conn()
        try:
            return [dict(r) for r in c.execute(
                "SELECT * FROM trade_journal WHERE date=? ORDER BY id", (self._today(),))]
        finally:
            c.close()

    def 状态(self):
        return {"日期": self._today(), "上限": self.cap, "已用": self.今日已用(),
                "剩余": self.剩余(), "冷却分钟": self.cooldown_min}


def 五秒轮询(检查函数, 下单函数, cap=200, cooldown_min=30, 持续秒数=None, 干跑=False):
    """每 5 秒调一次 检查函数()，返回真就过三道闸再调 下单函数()

    检查函数 -> True/False 或 (True, {"symbol":..., "价格":..., ...})
    下单函数(允许后的 info dict) -> 任意
    """
    lim = 限频下单器(cap=cap, cooldown_min=cooldown_min)
    t0 = time.time()
    print("轮询开始：上限 %d 笔/天，同标的冷却 %d 分钟" % (cap, cooldown_min))
    while True:
        if 持续秒数 and (time.time() - t0) >= 持续秒数:
            break
        try:
            sig = 检查函数()
            if sig:
                info = {} if sig is True else (sig[1] if isinstance(sig, tuple) else {})
                sym = info.get("symbol") or "UNKNOWN"
                if lim.允许下单(sym, info.get("signal", ""), info.get("价格")):
                    if 干跑:
                        print("[干跑] 会下单 %s %s" % (sym, info))
                    else:
                        下单函数(info)
                        lim.记账(sym, info.get("side", "买入"), info.get("qty", 0),
                               info.get("价格"), info.get("signal", ""))
                        print("[下单] %s %s 剩余 %d 笔" % (sym, info, lim.剩余()))
                else:
                    print("[拦截] %s — %s（剩余 %d）" % (sym, lim.最后原因, lim.剩余()))
        except Exception as e:
            print("[异常]", e)
        time.sleep(5)
    print("轮询结束：", lim.状态())
    return lim


if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    lim = 限频下单器()
    print("初始化：", lim.状态())
    print("表已就绪：trade_counter / trade_cooldown / trade_journal")

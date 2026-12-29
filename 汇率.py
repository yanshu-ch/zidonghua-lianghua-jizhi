# -*- coding: utf-8 -*-
"""汇率模块：u 计价（u = 人民币基准）

约定（用户确认口径）：
  1 美元 = 6.6645 u
  1 港币 = 0.8499 u
  1 元人民币 = 1 u
实时汇率来自腾讯外汇接口：
  https://qt.gtimg.cn/q=whUSDCNY  （美元兑人民币）
  https://qt.gtimg.cn/q=whHKDCNY  （港币兑人民币）

用法：
  python 汇率.py            # 抓一次并入库，打印当前汇率表
  python 汇率.py --no-save  # 只抓不入库
"""
import os
import re
import sys
import time
import datetime
import urllib.request

from 历史库 import connect, init_db, set_meta

BASE = os.path.dirname(os.path.abspath(__file__))

DEFAULTS = {"CNY": 1.0, "USD": 6.6645, "HKD": 0.8499}
TENCENT_CODES = {"USD": "whUSDCNY", "HKD": "whHKDCNY"}
CACHE_TTL = 60  # 秒

_cache = {"ts": 0.0, "rates": dict(DEFAULTS), "source": "default", "time": ""}


def _get(url, timeout=6):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("gb18030", errors="replace")


def fetch_rate(currency):
    """抓单个币种，返回 (rate, 行情时间字符串)。"""
    code = TENCENT_CODES[currency]
    txt = _get(f"https://qt.gtimg.cn/q={code}")
    m = re.search(r'"([^"]+)"', txt)
    if not m:
        raise ValueError(f"接口无数据: {txt[:120]}")
    parts = m.group(1).split("~")
    if len(parts) < 6:
        raise ValueError(f"字段不足: {parts}")
    rate = float(parts[3])          # 现价
    stamp = parts[5]                # yyyymmddHHMMSS
    if not (0.01 < rate < 100):
        raise ValueError(f"汇率异常: {rate}")
    return rate, stamp


def _tencent_stamp_to_str(s):
    try:
        return datetime.datetime.strptime(s, "%Y%m%d%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def refresh(force=True):
    """抓取全部币种；失败则保留旧值（或默认值）。"""
    global _cache
    if not force and time.time() - _cache["ts"] < CACHE_TTL:
        return dict(_cache["rates"])
    rates, src, stamp = {"CNY": 1.0}, [], ""
    for ccy in ("USD", "HKD"):
        try:
            r, s = fetch_rate(ccy)
            rates[ccy] = r
            src.append("腾讯")
            if s:
                stamp = _tencent_stamp_to_str(s)
        except Exception as e:
            rates[ccy] = _cache["rates"].get(ccy, DEFAULTS[ccy])
            print(f"  [警告] {ccy} 实时汇率获取失败({e})，沿用 {rates[ccy]}")
    _cache = {"ts": time.time(), "rates": rates,
              "source": "+".join(sorted(set(src))) or "默认",
              "time": stamp or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    return dict(rates)


def rates(force=False):
    return refresh(force=force)


def rate_to_u(currency):
    """1 单位该货币 = 多少 u。"""
    return rates().get(currency.upper(), 1.0)


def to_u(value, currency="CNY"):
    """把某币种金额折算成 u。"""
    return float(value) * rate_to_u(currency)


def from_u(u_value, currency):
    """把 u 折算成某币种金额（取出现金用）。"""
    return float(u_value) / rate_to_u(currency)


def snapshot():
    """返回当前汇率快照（页面显示用）。"""
    rates()
    return {"rates": dict(_cache["rates"]), "source": _cache["source"],
            "time": _cache["time"], "fetched_at": datetime.datetime.now().strftime("%H:%M:%S")}


def save_history(rates_map=None):
    """把当日汇率写入 fx_rate 表（按 date+currency 覆盖）。"""
    rm = rates_map or rates()
    today = datetime.date.today().isoformat()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    stamp = _cache["time"]
    conn = connect()
    init_db(conn)
    for ccy, r in rm.items():
        conn.execute(
            "INSERT OR REPLACE INTO fx_rate(date, currency, rate, source, fetched_at) "
            "VALUES (?, ?, ?, ?, ?)", (today, ccy, float(r), _cache["source"], stamp))
    set_meta(conn, "fx_updated", now)
    conn.commit()
    conn.close()


def history(currency="USD", limit=30):
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT date, rate, source, fetched_at FROM fx_rate WHERE currency=? "
            "ORDER BY date DESC LIMIT ?", (currency, limit)).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def main():
    no_save = "--no-save" in sys.argv
    r = rates(force=True)
    print(f"汇率来源：{_cache['source']}   行情时间：{_cache['time']}")
    print(f"  1 CNY = 1.0000 u")
    for ccy in ("USD", "HKD"):
        print(f"  1 {ccy} = {r[ccy]:.4f} u     1 u = {1 / r[ccy]:.4f} {ccy}")
    if not no_save:
        save_history(r)
        print(f"  已写入 fx_rate（{datetime.date.today().isoformat()}）")


if __name__ == "__main__":
    sys.exit(main())

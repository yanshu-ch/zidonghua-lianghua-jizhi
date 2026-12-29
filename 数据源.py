# -*- coding: utf-8 -*-
"""
数据源 v2：腾讯 fqkline（A股 ETF/个股，前复权，分页 640 根）+ 新浪（美股，qfq）
"""
import os
import time
from datetime import datetime, timedelta

import pandas as pd
import requests

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "数据")
os.makedirs(DATA_DIR, exist_ok=True)

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
      "Referer": "https://gu.qq.com/"}


def _prefix(code):
    if code[0] in "56":
        return "sh" + code
    if code[0] in "013":
        return "sz" + code
    return "sh" + code


def _rows_from_tencent(k):
    out = []
    for x in k:
        try:
            out.append({"date": x[0], "open": float(x[1]), "close": float(x[2]),
                        "high": float(x[3]), "low": float(x[4]), "volume": float(x[5])})
        except (ValueError, IndexError):
            continue
    return out


def fetch_tencent_A(sym, start="2019-01-01", end=None):
    """A股分页拉取前复权日线（腾讯单次上限 640 根）。"""
    end = end or datetime.now().strftime("%Y-%m-%d")
    s = datetime.strptime(start, "%Y-%m-%d")
    e_all = datetime.strptime(end, "%Y-%m-%d")
    rows, guard = [], 0
    while s <= e_all and guard < 20:
        guard += 1
        e = min(s + timedelta(days=730), e_all)   # 约 2 年 ≈ 490 根
        param = f"{sym},day,{s:%Y-%m-%d},{e:%Y-%m-%d},640,qfq"
        try:
            r = requests.get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
                             params={"param": param}, headers=UA, timeout=20)
            d = r.json()["data"][sym]
            k = d.get("qfqday") or d.get("day") or []
            rows += _rows_from_tencent(k)
        except Exception as ex:
            print(f"  [警告] {sym} {s:%Y-%m}~{e:%Y-%m} 拉取失败: {ex}")
        s = e + timedelta(days=1)
        time.sleep(0.4)   # 限速，别把腾讯也惹毛
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df.drop_duplicates(subset="date").sort_values("date").reset_index(drop=True)
    df["date"] = pd.to_datetime(df["date"])
    return df


def fetch_sina_us(code, adjust="qfq"):
    import akshare as ak
    raw = ak.stock_us_hist_sina(symbol=code, adjust=adjust)
    raw = raw.rename(columns={c: c.lower() for c in raw.columns})
    raw["date"] = pd.to_datetime(raw["date"])
    for c in ["open", "high", "low", "close", "volume"]:
        if c in raw.columns:
            raw[c] = pd.to_numeric(raw[c], errors="coerce")
    raw = raw.dropna(subset=["close"]).sort_values("date").reset_index(drop=True)
    # 只保留近年数据：新浪美股早期历史复权因子不可靠
    return raw[raw["date"] >= "2022-01-01"].reset_index(drop=True)


def sanity(df, label):
    """数据体检：报告单日跳变和负价格。"""
    bad_neg = (df[["open", "high", "low", "close"]] < 0).any(axis=1).sum()
    jumps = (df["close"] / df["close"].shift(1) - 1).abs()
    big = int((jumps > 0.30).sum())
    print(f"  [体检] {label}: {len(df)} 行, 负价格 {bad_neg} 行, 单日跳变>30% {big} 处")
    if bad_neg or big:
        print(f"        跳变日期: {df.loc[jumps > 0.30, 'date'].dt.strftime('%Y-%m-%d').tolist()[:8]}")
    return df


def main():
    tests = [("510300", "A股ETF"), ("510500", "A股ETF"), ("159915", "A股ETF"),
             ("513100", "A股ETF")]
    for code, kind in tests:
        try:
            df = fetch_tencent_A(_prefix(code))
            sanity(df, code)
            df.to_csv(os.path.join(DATA_DIR, f"{code}.csv"), index=False, encoding="utf-8")
        except Exception as e:
            print(code, "FAIL", repr(e)[:200])
    try:
        df = fetch_sina_us("NVDA")
        sanity(df, "NVDA")
        df.to_csv(os.path.join(DATA_DIR, "NVDA.csv"), index=False, encoding="utf-8")
    except Exception as e:
        print("NVDA FAIL", repr(e)[:200])


if __name__ == "__main__":
    main()

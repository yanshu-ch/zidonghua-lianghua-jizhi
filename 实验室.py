# -*- coding: utf-8 -*-
"""
策略实验室 · 参数化回测内核
- 只读本地 数据\\*.csv（由 模拟盘.py --refresh 维护），不联网、不写库
- 输入：市场 + 策略参数（均线短/长、动量窗口、持仓数、调仓间隔、费用档、区间）
- 输出：策略与等权买入持有的净值曲线、指标、成交明细（可直接 JSON 化给页面）
用法：
    python 实验室.py                 # 跑默认参数（A股）
    python 实验室.py 美股 --short 10 --long 40 --top 3
"""
import argparse
import json
import math
import os

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "数据")

DEFAULT_PARAMS = dict(
    market="A股",
    short=20,
    long=60,
    mom=60,
    top=2,
    rebal=20,
    fee="最低5元",
    start="2019-01-01",
    end="",
    slip=0.0005,
)

FEE_PRESETS = {
    "最低5元": dict(rate=0.0003, min_fee=5.0),
    "万一免五": dict(rate=0.0001, min_fee=0.0),
    "默认": dict(rate=0.0003, min_fee=5.0),
}


def load_universe(market):
    """从 配置.json 读股票池，按市场过滤。"""
    with open(os.path.join(BASE, "配置.json"), "r", encoding="utf-8") as f:
        cfg = json.load(f)
    items = [it for it in cfg.get("股票池", []) if it.get("市场") == market]
    if not items:
        raise ValueError(f"股票池里没有 {market} 标的")
    return items


def load_prices(items):
    out = {}
    for it in items:
        path = os.path.join(DATA_DIR, f"{it['代码']}.csv")
        if not os.path.exists(path):
            raise FileNotFoundError(f"缺少行情缓存：{path}（先跑 模拟盘.py --refresh）")
        df = pd.read_csv(path)
        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date").drop_duplicates("date").reset_index(drop=True)
        for c in ("open", "high", "low", "close"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        out[it["代码"]] = df
    return out


def add_signals(df, short, long, mom):
    df = df.copy()
    df["ma_s"] = df["close"].rolling(int(short)).mean()
    df["ma_l"] = df["close"].rolling(int(long)).mean()
    df["mom"] = df["close"] / df["close"].shift(int(mom)) - 1
    df["trend"] = (df["ma_s"] > df["ma_l"]) & (df["mom"] > 0)
    return df


def _fee(amount, market, fee_name):
    if market == "美股":
        return 0.0
    p = FEE_PRESETS.get(fee_name, FEE_PRESETS["最低5元"])
    return max(amount * p["rate"], p["min_fee"])


def _metrics(curve, bench_curve, trades, cap=1.0):
    """curve/bench_curve: [(date, value), ...]"""
    def _stats(vals):
        v = np.asarray([x[1] for x in vals], dtype=float)
        if len(v) < 2 or cap <= 0:
            return dict(total=0.0, annual=0.0, dd=0.0, sharpe=0.0, vol=0.0)
        ret = v[-1] / cap - 1
        days = max(1, len(v))
        annual = (v[-1] / cap) ** (252.0 / days) - 1
        peak = np.maximum.accumulate(np.insert(v, 0, cap))[1:]
        dd = float(np.min(v / peak - 1))
        dr = np.diff(v) / v[:-1]
        vol = float(np.std(dr, ddof=1) * math.sqrt(252)) if len(dr) > 1 else 0.0
        sharpe = float(np.mean(dr) / np.std(dr, ddof=1) * math.sqrt(252)) if len(dr) > 1 and np.std(dr, ddof=1) > 0 else 0.0
        return dict(total=round(float(ret), 6), annual=round(annual, 6),
                    dd=round(dd, 6), sharpe=round(sharpe, 3), vol=round(vol, 6))

    s = _stats(curve)
    b = _stats(bench_curve)
    sells = [t for t in trades if t["side"] == "卖出"]
    wins = [t for t in sells if t.get("pnl", 0) > 0]
    s["trades"] = len(trades)
    s["rounds"] = len(sells)
    s["win_rate"] = round(len(wins) / len(sells), 4) if sells else 0.0
    s["bench_total"] = b["total"]
    s["bench_dd"] = b["dd"]
    s["bench_annual"] = b["annual"]
    s["excess"] = round(s["total"] - b["total"], 6)
    return s


def backtest(market=None, short=None, long=None, mom=None, top=None,
             rebal=None, fee=None, start=None, end=None, slip=None, **kw):
    p = dict(DEFAULT_PARAMS)
    p.update({k: v for k, v in dict(market=market, short=short, long=long, mom=mom, top=top,
                                    rebal=rebal, fee=fee, start=start, end=end,
                                    slip=slip).items() if v not in (None, "")})
    market = p["market"]
    short, long, mom = int(p["short"]), int(p["long"]), int(p["mom"])
    top, rebal = max(1, int(p["top"])), max(1, int(p["rebal"]))
    slip = float(p["slip"])

    if short >= long:
        raise ValueError("短均线必须小于长均线")
    if long < 5 or mom < 5:
        raise ValueError("参数太小，至少 5 个交易日")

    items = load_universe(market)
    prices = load_prices(items)
    codes = [it["代码"] for it in items]
    names = {it["代码"]: it["名称"] for it in items}
    with open(os.path.join(BASE, "配置.json"), encoding="utf-8") as f:
        full_cfg = json.load(f)
    fee_cfg = full_cfg["费用"]
    lots = {it["代码"]: int(it.get("每手", 1 if market == "美股" else 100))
            for it in items}

    def fee_of(code, amount):
        if market == "A股":
            return _fee(amount, market, p["fee"])
        if market == "港股":
            fee = max(amount * float(fee_cfg.get("港股佣金率", 0.0003)),
                      float(fee_cfg.get("港股最低佣金", 3)))
            return fee + amount * (float(fee_cfg.get("港股印花税率", 0.001))
                                   + float(fee_cfg.get("港股其他费率", 0.0001)))
        return 0.0

    sig = {c: add_signals(prices[c], short, long, mom) for c in codes}

    dates = sorted(set().union(*[set(sig[c]["date"]) for c in codes]))
    common_start = max(sig[c]["date"].min() for c in codes)  # 全池都有数据的第一天
    win_start = max(common_start, pd.Timestamp(p["start"]))
    dates = [d for d in dates if d >= win_start]
    if p["end"]:
        dates = [d for d in dates if d <= pd.Timestamp(p["end"])]
    if len(dates) < long + 5:
        raise ValueError(f"区间太短：{len(dates)} 个交易日，不够跑 {long} 日均线")

    close_of, open_of = {}, {}
    for c in codes:
        d = sig[c].set_index("date")
        close_of[c] = d["close"].reindex(dates).ffill()
        open_of[c] = d["open"].reindex(dates).ffill()

    def _row(date, code):
        return sig[code].loc[sig[code]["date"] == date]

    def _target(date):
        cand = []
        for c in codes:
            r = _row(date, c)
            if r.empty:
                continue
            r = r.iloc[0]
            if bool(r["trend"]) and np.isfinite(r["mom"]):
                cand.append((c, float(r["mom"])))
        cand.sort(key=lambda x: x[1], reverse=True)
        return [c for c, _ in cand[:top]]

    cap = float(full_cfg.get("初始资金", {}).get(market, 10000.0))
    # ---- 策略 ----
    cash = cap
    shares, cost = {}, {}
    trades, curve = [], []
    last_idx = None
    for i, dt in enumerate(dates):
        if i == 0:
            curve.append((dt.strftime("%Y-%m-%d"), round(cash, 6)))
            continue

        is_rebal = (last_idx is None) or (i - last_idx >= rebal)
        target = _target(dates[i - 1]) if is_rebal else list(shares.keys())
        if is_rebal:
            last_idx = i

        for c in list(shares.keys()):
            if c in target and shares[c] > 0:
                continue
            px = float(open_of[c].loc[dt]) * (1 - slip)
            if not np.isfinite(px) or px <= 0:
                continue
            sh = shares[c]
            amt = px * sh
            fee_v = fee_of(c, amt)
            cash += amt - fee_v
            pnl = (px - cost.get(c, px)) * sh - fee_v
            trades.append(dict(date=dt.strftime("%Y-%m-%d"), code=c, name=names[c], side="卖出",
                               price=round(px, 4), shares=round(float(sh), 4), amount=round(amt, 4),
                               fee=round(fee_v, 4), pnl=round(float(pnl), 4)))
            del shares[c]
            cost.pop(c, None)

        if target:
            total = cash + sum(shares.get(c, 0) * float(open_of[c].loc[dt]) for c in shares)
            per = total / len(target)
            for c in target:
                if c in shares:
                    continue
                px = float(open_of[c].loc[dt]) * (1 + slip)
                if not np.isfinite(px) or px <= 0:
                    continue
                budget = min(per, cash)
                sh = budget / px
                lot = lots.get(c, 1)
                sh = int(sh // lot) * lot
                if sh <= 0:
                    continue
                amt = px * sh
                fee_v = fee_of(c, amt)
                if amt + fee_v > cash:
                    continue
                cash -= amt + fee_v
                shares[c] = sh
                cost[c] = px
                trades.append(dict(date=dt.strftime("%Y-%m-%d"), code=c, name=names[c], side="买入",
                                   price=round(px, 4), shares=round(float(sh), 4), amount=round(amt, 4),
                                   fee=round(fee_v, 4), pnl=0.0))

        mv = sum(shares.get(c, 0) * float(close_of[c].loc[dt]) for c in shares)
        curve.append((dt.strftime("%Y-%m-%d"), round(cash + mv, 6)))

    # ---- 基准：等权买入持有 ----
    first = dates[0]
    per = cap / len(codes)
    b_cash = cap
    b_shares, b_cost = {}, {}
    bench = []
    for c in codes:
        px = float(open_of[c].loc[first]) * (1 + slip)
        if not np.isfinite(px) or px <= 0:
            continue
        sh = per / px
        lot = lots.get(c, 1)
        sh = int(sh // lot) * lot
        amt = px * sh
        fee_v = fee_of(c, amt)
        if amt + fee_v <= b_cash:
            b_cash -= amt + fee_v
            b_shares[c] = sh
            b_cost[c] = px
    for dt in dates:
        mv = sum(b_shares.get(c, 0) * float(close_of[c].loc[dt]) for c in b_shares)
        bench.append((dt.strftime("%Y-%m-%d"), round(b_cash + mv, 6)))

    m = _metrics(curve, bench, trades, cap)
    m.update(dict(market=market, short=short, long=long, mom=mom, top=top, rebal=rebal,
                  fee=p["fee"], start=dates[0].strftime("%Y-%m-%d"),
                  end=dates[-1].strftime("%Y-%m-%d"), bars=len(dates)))

    return dict(ok=True, params=m, metrics=m,
                curve=dict(dates=[x[0] for x in curve], strategy=[x[1] for x in curve],
                           benchmark=[x[1] for x in bench]),
                trades=trades[-600:],
                universe=[dict(code=c, name=names[c]) for c in codes])


PRESETS = [
    dict(tag="默认 20/60 · top2 · 20日", short=20, long=60, top=2, rebal=20, fee="最低5元"),
    dict(tag="长线 30/120 · top1 · 60日", short=30, long=120, top=1, rebal=60, fee="最低5元"),
    dict(tag="高频 10/40 · top3 · 5日", short=10, long=40, top=3, rebal=5, fee="最低5元"),
    dict(tag="默认参数 + 万一免五", short=20, long=60, top=2, rebal=20, fee="万一免五"),
    dict(tag="60/120 · top2 · 20日", short=60, long=120, top=2, rebal=20, fee="最低5元"),
]


def compare(market="A股"):
    """跑一组预设参数，只返回指标（给页面对比表用）。"""
    rows = []
    for ps in PRESETS:
        try:
            r = backtest(market=market, **{k: v for k, v in ps.items() if k != "tag"})
            row = dict(tag=ps["tag"], ok=True)
            row.update(r["metrics"])
            rows.append(row)
        except Exception as e:  # noqa: BLE001
            rows.append(dict(tag=ps["tag"], ok=False, error=str(e)))
    return dict(ok=True, market=market, rows=rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("market", nargs="?", default="A股")
    ap.add_argument("--short", type=int, default=20)
    ap.add_argument("--long", type=int, default=60)
    ap.add_argument("--mom", type=int, default=60)
    ap.add_argument("--top", type=int, default=2)
    ap.add_argument("--rebal", type=int, default=20)
    ap.add_argument("--fee", default="最低5元")
    ap.add_argument("--start", default="2019-01-01")
    args = ap.parse_args()
    r = backtest(market=args.market, short=args.short, long=args.long, mom=args.mom,
                 top=args.top, rebal=args.rebal, fee=args.fee, start=args.start)
    m = r["metrics"]
    print(f"{m['market']}  {m['short']}/{m['long']} mom{m['mom']} top{m['top']} rebal{m['rebal']} {m['fee']}  "
          f"{m['start']}~{m['end']}")
    print(f"  策略 总收益 {m['total']*100:+.2f}%  年化 {m['annual']*100:+.2f}%  回撤 {m['dd']*100:.2f}%  "
          f"夏普 {m['sharpe']}  成交 {m['trades']} 笔")
    print(f"  基准 总收益 {m['bench_total']*100:+.2f}%  回撤 {m['bench_dd']*100:.2f}%  超额 {m['excess']*100:+.2f} pp")


if __name__ == "__main__":
    main()

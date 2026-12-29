# -*- coding: utf-8 -*-
"""
个人模拟盘 v0.1
- 数据：A股/ETF 用 akshare(fund_etf_hist_em / stock_zh_a_hist)，美股用 akshare(stock_us_hist_sina)
- 策略：双均线(20/60) 过滤趋势 + 60日动量排序，取前 N 只，等权
- 成交：用"前一日收盘出信号、当日开盘价成交"，含佣金/滑点
- 输出：ledger（逐笔成交）、equity（每日净值）、汇总.md
用法：
    python 模拟盘.py             # 用缓存数据跑（首次会自动下载）
    python 模拟盘.py --refresh   # 强制重新下载行情
    python 模拟盘.py --latest    # 只看最新一天的信号状态
"""
import json
import os
import sys
import time
import warnings
from datetime import datetime

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "数据")
OUT_DIR = os.path.join(BASE, "输出")
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(OUT_DIR, exist_ok=True)

START_DATE = "20200101"


def load_config(path="配置.json"):
    with open(os.path.join(BASE, path), "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- 数据层
def _normalize(df, colmap):
    df = df.rename(columns=colmap)
    keep = [c for c in ["date", "open", "high", "low", "close", "volume"] if c in df.columns]
    df = df[keep].copy()
    df["date"] = pd.to_datetime(df["date"])
    for c in keep:
        if c != "date":
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values("date").reset_index(drop=True)
    return df


def fetch_a_share(code, kind):
    """A股：腾讯 fqkline 分页（前复权）。"""
    from 数据源 import fetch_tencent_A, _prefix
    return fetch_tencent_A(_prefix(code))


def fetch_us(code):
    """美股：新浪 qfq（只保留 2022 年后，早期复权不可靠）。"""
    from 数据源 import fetch_sina_us
    return fetch_sina_us(code)


def _read_cache(path):
    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"])
    return df


def _read_db(code):
    import 历史库
    df = 历史库.query_kline([code])
    if df.empty:
        raise RuntimeError(f"{code} 数据库里没有行情")
    keep = [c for c in ["date", "open", "high", "low", "close", "volume"]
            if c in df.columns]
    return df[keep].sort_values("date").reset_index(drop=True)


def get_prices(item, refresh=False, from_db=False):
    cache = os.path.join(DATA_DIR, f"{item['代码']}.csv")
    if from_db:
        return _read_db(item["代码"])
    if os.path.exists(cache) and not refresh:
        return _read_cache(cache)
    try:
        if item["市场"] == "A股":
            df = fetch_a_share(item["代码"], item.get("类型", "ETF"))
        else:
            df = fetch_us(item["代码"])
        if len(df) < 80:
            raise RuntimeError(f"{item['代码']} 数据太少({len(df)}行)")
    except Exception as e:
        if os.path.exists(cache):
            print(f"  [警告] {item['代码']} 刷新失败({e})，改用本地缓存")
            return _read_cache(cache)
        raise
    df.to_csv(cache, index=False, encoding="utf-8")
    print(f"  [下载] {item['代码']} {item['名称']} {len(df)} 行 {df['date'].min().date()} ~ {df['date'].max().date()}")
    time.sleep(0.3)
    return df


# ---------------------------------------------------------------- 策略层
def add_signal(df, cfg):
    s = cfg["策略"]
    df = df.copy()
    df["ma_short"] = df["close"].rolling(s["均线短"]).mean()
    df["ma_long"] = df["close"].rolling(s["均线长"]).mean()
    df["mom"] = df["close"] / df["close"].shift(s["动量窗口"]) - 1
    df["趋势"] = (df["ma_short"] > df["ma_long"]) & (df["mom"] > 0)
    return df


def target_on(date, sig_map, n_hold):
    """给定日期，返回当日应持有的代码集合（等权）。"""
    cand = []
    for code, df in sig_map.items():
        row = df.loc[df["date"] == date]
        if row.empty:
            continue
        r = row.iloc[0]
        if bool(r["趋势"]):
            cand.append((code, float(r["mom"])))
    cand.sort(key=lambda x: x[1], reverse=True)
    return [c for c, _ in cand[:n_hold]]


# ---------------------------------------------------------------- 回测/模拟层
def run_market(market, items, prices, cfg):
    s = cfg["策略"]
    fee_cfg = cfg["费用"]
    cap = float(cfg["初始资金"][market])
    slip = float(fee_cfg["滑点"])
    n_hold = int(s["持仓数"])

    sig_map = {}
    for it in items:
        df = add_signal(prices[it["代码"]], cfg)
        sig_map[it["代码"]] = df
    name_map = {it["代码"]: it["名称"] for it in items}
    lot_map = {it["代码"]: int(it.get("每手", 1 if market == "美股" else 100))
               for it in items}

    def fee_of(amount):
        if market == "A股":
            return max(amount * float(fee_cfg["A股佣金率"]),
                       float(fee_cfg["A股最低佣金"]))
        if market == "港股":
            fee = max(amount * float(fee_cfg.get("港股佣金率", 0.0003)),
                      float(fee_cfg.get("港股最低佣金", 3)))
            return fee + amount * (float(fee_cfg.get("港股印花税率", 0.001))
                                   + float(fee_cfg.get("港股其他费率", 0.0001)))
        return amount * float(fee_cfg["美股佣金率"])

    # 统一交易日
    dates = sorted(set().union(*[set(df["date"]) for df in sig_map.values()]))
    close_of, open_of = {}, {}
    for code, df in sig_map.items():
        d = df.set_index("date")
        close_of[code] = d["close"].reindex(dates).ffill()
        open_of[code] = d["open"].reindex(dates).ffill()

    cash = cap
    shares = {}
    cost = {}            # 代码 -> 每股成本
    ledger, equity = [], []
    last_rebalance_week = None
    last_rebalance_idx = None
    freq = str(cfg.get("策略", {}).get("调仓频率", "每周一"))
    period_days = None
    if freq.startswith("每") and freq.endswith("个交易日"):
        try:
            period_days = max(1, int(freq[1:-4]))
        except ValueError:
            period_days = None

    for i, dt in enumerate(dates):
        if i == 0:
            equity.append((dt, cash, 0.0, cash))
            continue
        prev_dt = dates[i - 1]

        # 调仓：首日必调；之后按“每 N 个交易日”或“每周一”
        if last_rebalance_week is None:
            is_rebal = True
        elif period_days:
            is_rebal = (i - (last_rebalance_idx or 0)) >= period_days
        else:
            week = dt.isocalendar()[:2]
            is_rebal = (week != last_rebalance_week) and (dt.weekday() == 0)

        target = target_on(prev_dt, sig_map, n_hold) if is_rebal else list(shares.keys())
        if is_rebal:
            last_rebalance_week = dt.isocalendar()[:2]
            last_rebalance_idx = i

        # 先卖
        for code in list(shares.keys()):
            if code not in target or shares[code] <= 0:
                px = float(open_of[code].loc[dt]) * (1 - slip)
                sh = shares[code]
                amt = px * sh
                fee = fee_of(amt)
                cash += amt - fee
                pnl = (px - cost.get(code, px)) * sh - fee
                ledger.append((dt, market, code, name_map.get(code, code), "卖出",
                               round(px, 4), sh, round(amt, 2), round(fee, 2),
                               round(cash, 2), round(pnl, 2), "趋势/动量出局"))
                del shares[code]
                cost.pop(code, None)

        # 再买
        if target:
            total = cash + sum(shares.get(c, 0) * float(open_of[c].loc[dt]) for c in shares)
            per = total / len(target)
            for code in target:
                if code in shares:
                    continue
                px = float(open_of[code].loc[dt]) * (1 + slip)
                if px <= 0 or not np.isfinite(px):
                    continue
                budget = min(per, cash)
                if cfg.get("允许碎股", False):
                    sh = round(budget / px, 2)
                else:
                    sh = int(budget // px)
                    lot = lot_map.get(code, 1)
                    sh = sh // lot * lot
                if sh <= 0:
                    continue
                amt = px * sh
                fee = fee_of(amt)
                if amt + fee > cash:
                    continue
                cash -= amt + fee
                shares[code] = sh
                cost[code] = px
                ledger.append((dt, market, code, name_map.get(code, code), "买入",
                               round(px, 4), sh, round(amt, 2), round(fee, 2),
                               round(cash, 2), 0.0, "趋势+动量入选"))

        mv = sum(shares.get(c, 0) * float(close_of[c].loc[dt]) for c in shares)
        equity.append((dt, cash, mv, cash + mv))

    eq = pd.DataFrame(equity, columns=["date", "cash", "mv", "total"])
    led = pd.DataFrame(ledger, columns=["date", "market", "code", "name", "action",
                                        "price", "shares", "amount", "fee", "cash_after",
                                        "pnl", "reason"])
    return eq, led


# ---------------------------------------------------------------- 基准：等权买入持有
def run_benchmark(market, items, prices, cfg):
    fee_cfg = cfg["费用"]
    cap = float(cfg["初始资金"][market])
    slip = float(fee_cfg["滑点"])
    series = {it["代码"]: prices[it["代码"]].set_index("date").sort_index() for it in items}
    start = max(df.index[0] for df in series.values())
    dates = sorted(set().union(*[set(df.index) for df in series.values()]))
    dates = [d for d in dates if d >= start]
    close = {c: df["close"].reindex(dates).ffill() for c, df in series.items()}
    openp = {c: df["open"].reindex(dates).ffill() for c, df in series.items()}
    lot_map = {it["代码"]: int(it.get("每手", 1 if market == "美股" else 100))
               for it in items}

    def fee_of(amount):
        if market == "A股":
            return max(amount * float(fee_cfg["A股佣金率"]),
                       float(fee_cfg["A股最低佣金"]))
        if market == "港股":
            fee = max(amount * float(fee_cfg.get("港股佣金率", 0.0003)),
                      float(fee_cfg.get("港股最低佣金", 3)))
            return fee + amount * (float(fee_cfg.get("港股印花税率", 0.001))
                                   + float(fee_cfg.get("港股其他费率", 0.0001)))
        return amount * float(fee_cfg["美股佣金率"])

    per = cap / len(items)
    cash, shares, fee_total = cap, {}, 0.0
    for c in series:
        px = float(openp[c].loc[start]) * (1 + slip)
        budget = min(per, cash)
        if cfg.get("允许碎股", False):
            sh = round(budget / px, 2)
        else:
            sh = int(budget // px)
            lot = lot_map.get(c, 1)
            sh = sh // lot * lot
        if sh <= 0:
            continue
        amt = px * sh
        fee = fee_of(amt)
        cash -= amt + fee
        fee_total += fee
        shares[c] = sh
    rows = [(d, cash + sum(sh * float(close[c].loc[d]) for c, sh in shares.items())) for d in dates]
    return pd.DataFrame(rows, columns=["date", "total"])


# ---------------------------------------------------------------- 统计
def metrics(eq, led, cap):
    eq = eq.copy()
    eq["ret"] = eq["total"].pct_change().fillna(0)
    final = float(eq["total"].iloc[-1])
    n = len(eq)
    years = max(n / 244.0, 1e-9)
    total_ret = final / cap - 1
    cagr = (final / cap) ** (1 / years) - 1
    peak = eq["total"].cummax()
    dd = (eq["total"] / peak - 1).min()
    vol = eq["ret"].std() * np.sqrt(244)
    sharpe = (eq["ret"].mean() / eq["ret"].std() * np.sqrt(244)) if eq["ret"].std() > 0 else 0
    sells = led[led["action"] == "卖出"] if len(led) else led
    win = float((sells["pnl"] > 0).mean()) if len(sells) else float("nan")
    return {
        "期末资产": final,
        "总收益": total_ret,
        "年化": cagr,
        "最大回撤": dd,
        "年化波动": vol,
        "夏普": sharpe,
        "交易笔数": len(led),
        "已平仓笔数": len(sells),
        "胜率": win,
    }


def save_latest(rows):
    """把最新信号写成：最新信号.json / 最新信号.txt，并检测与上次相比的变化。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = {"生成时间": now, "标的": rows}
    p_cur = os.path.join(OUT_DIR, "最新信号.json")
    p_prev = os.path.join(OUT_DIR, "上次信号.json")
    prev = None
    if os.path.exists(p_prev):
        try:
            with open(p_prev, "r", encoding="utf-8-sig") as f:
                prev = json.load(f)
        except Exception:
            prev = None
    prev_map = {x["代码"]: x for x in (prev or {}).get("标的", [])}
    changes = []
    for r in rows:
        old = prev_map.get(r["代码"])
        if old is None:
            continue
        if bool(old["趋势"]) != r["趋势"]:
            changes.append(f"{r['代码']} {r['名称']}："
                           f"{'多头' if old['趋势'] else '空头'} → {'多头' if r['趋势'] else '空头'}")

    lines = [f"更新时间：{now}", ""]
    lines.append("| 代码 | 名称 | 数据日期 | 收盘 | MA20 | MA60 | 60日动量 | 状态 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for r in rows:
        lines.append(f"| {r['代码']} | {r['名称']} | {r['日期']} | {r['收盘']} | {r['MA20']} | "
                     f"{r['MA60']} | {r['动量']*100:+.1f}% | {'多头' if r['趋势'] else '空头'} |")
    lines.append("")
    lines.append("变化：")
    if changes:
        lines += [f"- {c}" for c in changes]
    elif prev:
        lines.append("- 无（与上次一致）")
    else:
        lines.append("- 首次快照，无对比")
    with open(os.path.join(OUT_DIR, "最新信号.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    if changes:
        with open(os.path.join(OUT_DIR, "变化历史.txt"), "a", encoding="utf-8") as f:
            f.write(f"{now}  " + "；".join(changes) + "\n")
    with open(p_cur, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    with open(p_prev, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)


def main():
    cfg_path = "配置.json"
    if "--config" in sys.argv:
        i = sys.argv.index("--config")
        if i + 1 < len(sys.argv):
            cfg_path = sys.argv[i + 1]
    cfg = load_config(cfg_path)
    refresh = "--refresh" in sys.argv
    latest_only = "--latest" in sys.argv
    from_db = "--from-db" in sys.argv

    print("== 拉取/读取行情 ==")
    prices = {}
    for it in cfg["股票池"]:
        try:
            prices[it["代码"]] = get_prices(it, refresh, from_db=from_db)
        except Exception as e:
            print(f"  [跳过] {it['代码']} {it['名称']}: {e}")

    markets = {}
    for it in cfg["股票池"]:
        if it["代码"] in prices:
            markets.setdefault(it["市场"], []).append(it)

    if latest_only:
        print("\n== 最新信号状态 ==")
        rows = []
        for it in cfg["股票池"]:
            if it["代码"] not in prices:
                continue
            df = add_signal(prices[it["代码"]], cfg)
            r = df.iloc[-1]
            print(f"{it['代码']:8s} {it['名称']:10s} {r['date'].date()} "
                  f"收盘={r['close']:.3f} MA20={r['ma_short']:.3f} MA60={r['ma_long']:.3f} "
                  f"动量={r['mom']*100:+.1f}% 趋势={'是' if r['趋势'] else '否'}")
            rows.append({
                "代码": it["代码"],
                "名称": it["名称"],
                "日期": str(r["date"].date()),
                "收盘": round(float(r["close"]), 4),
                "MA20": round(float(r["ma_short"]), 4),
                "MA60": round(float(r["ma_long"]), 4),
                "动量": round(float(r["mom"]), 4),
                "趋势": bool(r["趋势"]),
            })
        save_latest(rows)
        return

    all_eq, summary, bench_summary = {}, {}, {}
    for market, items in markets.items():
        cap = float(cfg["初始资金"][market])
        print(f"\n== {market} 组合回测 ==")
        eq, led = run_market(market, items, prices, cfg)
        all_eq[market] = eq
        summary[market] = metrics(eq, led, cap)
        eq.to_csv(os.path.join(OUT_DIR, f"equity_{market}.csv"), index=False, encoding="utf-8-sig")
        led.to_csv(os.path.join(OUT_DIR, f"ledger_{market}.csv"), index=False, encoding="utf-8-sig")

        # 基准：等权买入持有
        bench = run_benchmark(market, items, prices, cfg)
        bench.to_csv(os.path.join(OUT_DIR, f"equity_基准_{market}.csv"),
                     index=False, encoding="utf-8-sig")
        bench_summary[market] = metrics(bench, pd.DataFrame(columns=["action", "pnl"]), cap)

    # 合并（美股折算人民币）
    fx = {"美股": float(cfg["汇率"]["USDCNY"]),
          "港股": float(cfg["汇率"].get("HKDCNY", 0.85)),
          "A股": 1.0}
    combined = None
    for market, eq in all_eq.items():
        e = eq.copy()
        if market in fx:
            e[["cash", "mv", "total"]] = e[["cash", "mv", "total"]] * fx[market]
        combined = e if combined is None else combined.merge(e, on="date", how="outer")
    if combined is not None:
        combined = combined.sort_values("date").ffill()
        total = combined[[c for c in combined.columns if c.endswith("total")]].sum(axis=1)
        combined["total"] = total
        combined[["date", "total"]].to_csv(os.path.join(OUT_DIR, "equity_合并.csv"),
                                           index=False, encoding="utf-8-sig")

    # 报告
    lines = ["# 模拟盘回测报告", f"生成时间：{datetime.now():%Y-%m-%d %H:%M}", ""]
    lines.append("## 标的概况")
    lines.append("")
    lines.append("| 代码 | 名称 | 区间 | 期间收益 | 最大回撤 | 最新趋势 | 60日动量 |")
    lines.append("|---|---|---|---|---|---|---|")
    for it in cfg["股票池"]:
        if it["代码"] not in prices:
            continue
        df = add_signal(prices[it["代码"]], cfg)
        r = df.iloc[-1]
        span = f"{df['date'].min():%Y-%m-%d}~{df['date'].max():%Y-%m-%d}"
        ret = df["close"].iloc[-1] / df["close"].iloc[0] - 1
        dd = (df["close"] / df["close"].cummax() - 1).min()
        lines.append(f"| {it['代码']} | {it['名称']} | {span} | {ret*100:+.1f}% | {dd*100:.1f}% | "
                     f"{'多头' if r['趋势'] else '空头'} | {r['mom']*100:+.1f}% |")
    lines.append("")
    for market, m in summary.items():
        lines.append(f"## {market}（本金 {cfg['初始资金'][market]:,.0f}）")
        lines.append("")
        lines.append("| 指标 | 数值 |")
        lines.append("|---|---|")
        lines.append(f"| 期末资产 | {m['期末资产']:,.2f} |")
        lines.append(f"| 总收益 | {m['总收益']*100:+.2f}% |")
        lines.append(f"| 年化收益 | {m['年化']*100:+.2f}% |")
        lines.append(f"| 最大回撤 | {m['最大回撤']*100:.2f}% |")
        lines.append(f"| 年化波动 | {m['年化波动']*100:.2f}% |")
        lines.append(f"| 夏普 | {m['夏普']:.2f} |")
        lines.append(f"| 交易笔数 | {m['交易笔数']} |")
        lines.append(f"| 已平仓 | {m['已平仓笔数']} |")
        lines.append(f"| 胜率 | {m['胜率']*100:.1f}% |" if m["胜率"] == m["胜率"] else "| 胜率 | - |")
        lines.append("")
        b = bench_summary[market]
        lines.append("### 策略 vs 等权买入持有")
        lines.append("")
        lines.append("| 指标 | 策略 | 基准 | 差额 |")
        lines.append("|---|---|---|---|")
        lines.append(f"| 期末资产 | {m['期末资产']:,.0f} | {b['期末资产']:,.0f} | {m['期末资产']-b['期末资产']:+,.0f} |")
        lines.append(f"| 总收益 | {m['总收益']*100:+.2f}% | {b['总收益']*100:+.2f}% | "
                     f"{(m['总收益']-b['总收益'])*100:+.2f} pp |")
        lines.append(f"| 年化收益 | {m['年化']*100:+.2f}% | {b['年化']*100:+.2f}% | "
                     f"{(m['年化']-b['年化'])*100:+.2f} pp |")
        lines.append(f"| 最大回撤 | {m['最大回撤']*100:.2f}% | {b['最大回撤']*100:.2f}% | "
                     f"{(m['最大回撤']-b['最大回撤'])*100:+.2f} pp |")
        lines.append(f"| 夏普 | {m['夏普']:.2f} | {b['夏普']:.2f} | {m['夏普']-b['夏普']:+.2f} |")
        lines.append("")
        print(f"\n--- {market} ---")
        for k, v in m.items():
            print(f"  {k}: {v:.4f}" if isinstance(v, float) else f"  {k}: {v}")
        b = bench_summary[market]
        print(f"  [基准] 等权买入持有 期末 {b['期末资产']:,.0f} 总收益 {b['总收益']*100:+.2f}% "
              f"回撤 {b['最大回撤']*100:.1f}% 夏普 {b['夏普']:.2f}")

    with open(os.path.join(OUT_DIR, "汇总.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\n报告已写入 {os.path.join(OUT_DIR, '汇总.md')}")


if __name__ == "__main__":
    main()

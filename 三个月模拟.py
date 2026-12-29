"""三个月远期模拟（历史重放）：给定起投资产，抽样历史 3 个月窗口跑策略。

- 标的池、MA/动量参数、费用都从 配置.json 读；调仓间隔默认读「调仓频率」（每 N 个交易日）。
- 每条路径 = 从历史里随机抽一个起点，往后走 63 个交易日，价格用真实历史片段。
- 返回分位带、期末分布与图，可被 服务.py 的「未来 3 个月模拟」按钮直接调用。
"""
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "数据")
OUT = os.path.join(BASE, "输出", "图表")
os.makedirs(OUT, exist_ok=True)

DARK, TXT, AXIS, GRID, MED = "#0b0e14", "#e5e7eb", "#cbd5e1", "#222a35", "#5ac8fa"
HORIZON = 63          # 3 个月 ≈ 63 个交易日
PATHS = 400


def _cfg():
    return json.load(open(os.path.join(BASE, "配置.json"), encoding="utf-8"))


def default_rebal(cfg=None):
    cfg = cfg or _cfg()
    freq = str(cfg.get("策略", {}).get("调仓频率", "每周一"))
    if freq.startswith("每") and freq.endswith("个交易日"):
        try:
            return max(1, int(freq[1:-4]))
        except ValueError:
            pass
    return 5  # 旧的“每周一”按一周 5 个交易日近似


def load_data(fx_usd=None):
    cfg = _cfg()
    fx = float((fx_usd if fx_usd is not None else
                cfg.get("汇率", {}).get("USDCNY", 7.1)))
    fx_hk = float(cfg.get("汇率", {}).get("HKDCNY", 0.85))
    frames = {}
    for it in cfg["股票池"]:
        code = it["代码"]
        df = pd.read_csv(os.path.join(DATA, f"{code}.csv"), parse_dates=["date"])
        df = df.set_index("date").sort_index()
        df = df[["open", "high", "low", "close", "volume"]].astype(float)
        mult = {"美股": fx, "港股": fx_hk}.get(it.get("市场"), 1.0)
        if mult != 1.0:
            for c in ("open", "high", "low", "close"):
                df[c] = df[c] * mult
        frames[code] = df
    codes = [it["代码"] for it in cfg["股票池"]]
    common = frames[codes[0]].index
    for c in codes[1:]:
        common = common.intersection(frames[c].index)
    common = common.sort_values()
    close = pd.DataFrame({c: frames[c].loc[common, "close"] for c in codes})
    opn = pd.DataFrame({c: frames[c].loc[common, "open"] for c in codes})
    return close, opn, list(common), codes


def precompute(close, codes, ma_short=20, ma_long=60, mom_win=60):
    ma_s = close.rolling(ma_short).mean()
    ma_l = close.rolling(ma_long).mean()
    mom = close / close.shift(mom_win) - 1.0
    trend = (ma_s > ma_l) & (mom > 0)
    return trend.values.astype(bool), mom.values.astype(float)


def _fee_for(sym, amount, min_fee, fee_cfg, market):
    if market == "美股":
        return amount * float(fee_cfg.get("美股佣金率", 0))
    if market == "港股":
        hkd = 0.85
        local = amount / hkd if hkd else amount
        fee = max(local * float(fee_cfg.get("港股佣金率", 0.0003)),
                  float(fee_cfg.get("港股最低佣金", 3)))
        fee += local * (float(fee_cfg.get("港股印花税率", 0.001))
                        + float(fee_cfg.get("港股其他费率", 0.0001)))
        return fee * hkd
    return max(amount * float(fee_cfg.get("A股佣金率", 0.0003)), float(min_fee))


def simulate(months=3, rebal=None, min_fee=None, paths=PATHS, start_u=None, save=True):
    cfg = _cfg()
    fee_cfg = cfg.get("费用", {})
    if start_u is None:
        raise ValueError("start_u 不能为空")
    start_u = float(start_u)
    if not np.isfinite(start_u) or start_u <= 0:
        raise ValueError("start_u 必须是大于 0 的有限数字")
    horizon = int(round(63 * months / 3))
    rebal = int(rebal or default_rebal(cfg))
    min_fee = float(min_fee if min_fee is not None else fee_cfg.get("A股最低佣金", 5))
    hold_n = max(1, int(cfg.get("策略", {}).get("持仓数", 2)))
    market_of = {it["代码"]: it.get("市场", "A股") for it in cfg["股票池"]}

    close, opn, dates, codes = load_data()
    trend, mom = precompute(close, codes)
    cl, op = close.values.astype(float), opn.values.astype(float)
    n = len(dates)
    if n - horizon <= 80:
        raise RuntimeError("历史数据不足")
    rng = np.random.default_rng(20261125)
    starts = rng.choice(np.arange(80, n - horizon), size=min(paths, n - horizon - 80), replace=False)

    def path(i0):
        nonlocal horizon
        H = horizon
        cash = float(start_u)
        q = np.zeros(len(codes))
        eq = np.empty(H + 1)
        eq[0] = start_u
        for k in range(H):
            i = i0 + k
            if k % rebal == 0:
                j = i - 1
                tr, mo = trend[j], np.where(np.isfinite(mom[j]), mom[j], -9e9)
                cand = [s for s in range(len(codes)) if tr[s]]
                cand = sorted(cand, key=lambda s: -mo[s])[:hold_n]
                for s in range(len(codes)):
                    if q[s] > 0:
                        amt = q[s] * op[i, s] * (1 - 0.0005)
                        cash += amt - _fee_for(codes[s], amt, min_fee, fee_cfg, market_of[codes[s]])
                        q[s] = 0.0
                if cand:
                    alloc = cash / len(cand)
                    for s in cand:
                        px = op[i, s] * (1 + 0.0005)
                        budget = min(alloc, cash)
                        fee = _fee_for(codes[s], budget, min_fee, fee_cfg, market_of[codes[s]])
                        spend = budget - fee
                        if spend <= 0:
                            continue
                        qty_buy = spend / px
                        for _ in range(3):
                            amount = qty_buy * px
                            fee = _fee_for(codes[s], amount, min_fee, fee_cfg, market_of[codes[s]])
                            spend = budget - fee
                            if spend <= 0:
                                qty_buy = 0.0
                                break
                            qty_buy = spend / px
                        if qty_buy <= 0:
                            continue
                        amount = qty_buy * px
                        fee = _fee_for(codes[s], amount, min_fee, fee_cfg, market_of[codes[s]])
                        q[s] = qty_buy
                        cash -= amount + fee
            eq[k + 1] = cash + float(np.dot(q, cl[i]))
        return eq

    eqs = np.array([path(int(i0)) for i0 in starts])
    final = eqs[:, -1]
    rets = final / start_u - 1
    dd = np.array([(1 - e / np.maximum.accumulate(e)).max() for e in eqs])

    bench = []
    for i0 in starts:
        i1 = int(i0) + horizon
        share = start_u / len(codes)
        bench.append(sum(share * close.iloc[i1][s] / opn.iloc[int(i0)][s] for s in codes))
    bench = np.array(bench)

    x = np.arange(horizon + 1)
    p5, p25, p50, p75, p95 = np.percentile(eqs, [5, 25, 50, 75, 95], axis=0)

    png = None
    if save:
        fig, ax = plt.subplots(figsize=(11.8, 5.2), dpi=140, facecolor=DARK)
        ax.set_facecolor(DARK)
        for sp in ax.spines.values():
            sp.set_color(GRID)
        ax.tick_params(colors=AXIS, labelsize=9.5)
        ax.grid(color=GRID, alpha=0.9, ls="--", lw=0.7)
        ax.fill_between(x, p5, p95, color=MED, alpha=0.14, label="5%–95% 区间")
        ax.fill_between(x, p25, p75, color=MED, alpha=0.26, label="25%–75% 区间")
        ax.plot(x, p50, color=MED, lw=2.2, label="中位数")
        ax.axhline(start_u, color="#8b95a5", lw=0.9, ls="--")
        ax.text(horizon - 1, start_u - (p95[-1] - p5[-1]) * 0.02, f"起投 {start_u:.2f}u",
                color="#8b95a5", fontsize=9, ha="right", va="top")
        ax.set_xlabel("交易日", color=AXIS, fontsize=10)
        ax.set_ylabel("总资产 u", color=AXIS, fontsize=10)
        ax.set_title(
            f"未来 {months} 个月（{horizon} 个交易日）策略模拟 · {len(starts)} 条历史路径 · "
            f"每 {rebal} 日调仓 · 期末中位数 {np.median(final):.2f}u"
            f"（{np.median(rets) * 100:+.2f}%）",
            color=TXT, fontsize=12, pad=12)
        lg = ax.legend(loc="upper left", fontsize=9, framealpha=0)
        for t in lg.get_texts():
            t.set_color(TXT)
        fig.subplots_adjust(left=0.085, right=0.975, top=0.87, bottom=0.13)
        png = os.path.join(OUT, f"模拟_{months}个月_{rebal}d.png")
        fig.savefig(png, facecolor=DARK)
        plt.close(fig)

    curve = {
        "x": list(range(horizon + 1)),
        "p5": [round(float(v), 2) for v in p5],
        "p25": [round(float(v), 2) for v in p25],
        "p50": [round(float(v), 2) for v in p50],
        "p75": [round(float(v), 2) for v in p75],
        "p95": [round(float(v), 2) for v in p95],
    }

    return {
        "png": png,
        "curve": curve,
        "months": months, "horizon": horizon, "rebal": rebal, "min_fee": min_fee,
        "paths": int(len(starts)), "start_u": round(float(start_u), 2),
        "final": {"p5": round(float(p5[-1]), 2), "p25": round(float(p25[-1]), 2),
                  "p50": round(float(p50[-1]), 2), "p75": round(float(p75[-1]), 2),
                  "p95": round(float(p95[-1]), 2), "mean": round(float(final.mean()), 2)},
        "ret_p50": round(float(np.median(rets)), 4),
        "loss_prob": round(float((rets < 0).mean()), 4),
        "dd_p50": round(float(np.median(dd)), 4),
        "dd_p95": round(float(np.percentile(dd, 95)), 4),
        "bench_p50": round(float(np.median(bench)), 2),
        "bench_ret": round(float(np.median(bench) / start_u - 1), 4),
    }


def main():
    cfg = _cfg()
    start = None
    try:
        import 账本
        s = 账本.summary()
        start = float(s["cash_total_u"]) + sum(
            float(p.get("value_u", 0)) for p in 账本.positions() if isinstance(p, dict))
    except Exception:  # noqa: BLE001
        start = 776.56
    r = simulate(months=3, start_u=start or 776.56)
    print(f"路径 {r['paths']}，起投 {r['start_u']}u，每 {r['rebal']} 日调仓，最低佣金 {r['min_fee']}：")
    for k in ("p5", "p25", "p50", "p75", "p95", "mean"):
        print(f"  {k}: {r['final'][k]:8.2f}u")
    print(f"  中位数收益 {r['ret_p50'] * 100:+.2f}%  亏损概率 {r['loss_prob'] * 100:.1f}%  "
          f"回撤中位 {r['dd_p50'] * 100:.2f}%  基准 {r['bench_p50']:.2f}u ({r['bench_ret'] * 100:+.2f}%)")
    print("图：", r["png"])


if __name__ == "__main__":
    main()

"""三种口径的未来 3 个月策略模拟对比（同一批历史起点）。

对比：调仓频率（5 日 / 20 日）× 最低佣金（5 元 / 万一免五）。
"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import 三个月模拟 as sim

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False

DARK, TXT, AXIS, GRID = "#0b0e14", "#e5e7eb", "#cbd5e1", "#222a35"
COLORS = ["#5ac8fa", "#ffd166", "#ff6b6b", "#30d158"]

VARIANTS = [
    ("每 5 日调仓 · 最低佣金 5 元（当前设置）", 5, 5.0),
    ("每 5 日调仓 · 万一免五", 5, 1.0),
    ("每 20 日调仓 · 最低佣金 5 元", 20, 5.0),
    ("每 20 日调仓 · 万一免五", 20, 1.0),
]


def main():
    close, opn, dates = sim.load()
    n = len(dates)
    starts = list(range(80, n - sim.HORIZON))
    rng = np.random.default_rng(20261125)
    pick = rng.choice(starts, size=min(sim.PATHS, len(starts)), replace=False)

    bench = []
    for i0 in pick:
        i1 = int(i0) + sim.HORIZON
        share = sim.START_U / len(sim.SYMS)
        bench.append(sum(share * close.iloc[i1][s] / opn.iloc[int(i0)][s] for s in sim.SYMS))
    bench = np.array(bench)

    x = np.arange(sim.HORIZON + 1)
    fig, ax = plt.subplots(figsize=(11.8, 5.4), dpi=140, facecolor=DARK)
    ax.set_facecolor(DARK)
    for sp in ax.spines.values():
        sp.set_color(GRID)
    ax.tick_params(colors=AXIS, labelsize=9.5)
    ax.grid(color=GRID, alpha=0.9, ls="--", lw=0.7)

    meds = []
    print(f"起投 {sim.START_U:.2f}u，路径 {len(pick)} 条（同一批历史起点），期末：")
    for (label, rebal, fee), color in zip(VARIANTS, COLORS):
        sim.REBAL, sim.MIN_FEE = rebal, fee
        eqs = np.array([sim.run_path(close, opn, int(i)) for i in pick])
        med = np.median(eqs, axis=0)
        final = eqs[:, -1]
        ret = final / sim.START_U - 1
        dd = np.array([(1 - e / np.maximum.accumulate(e)).max() for e in eqs])
        ax.plot(x, med, color=color, lw=2.0, label=label)
        meds.append(med)
        print(f"  {label:32s} 中位数 {np.median(final):7.2f}u ({np.median(ret) * 100:+6.2f}%) "
              f"亏损概率 {(ret < 0).mean() * 100:4.1f}% 回撤中位数 {np.median(dd) * 100:5.2f}%")

    ax.axhline(sim.START_U, color="#8b95a5", lw=0.9, ls="--")
    ax.text(sim.HORIZON - 1, sim.START_U - 1.6, f"起投 {sim.START_U:.2f}u", color="#8b95a5",
            fontsize=9, ha="right", va="top")

    ax.set_xlabel("交易日", color=AXIS, fontsize=10)
    ax.set_ylabel("总资产（u）", color=AXIS, fontsize=10)
    ax.set_title(f"未来 3 个月（{sim.HORIZON} 个交易日）策略模拟 · 中位数路径对比 · "
                 f"等权买入持有基准期末中位数 {np.median(bench):.2f}u "
                 f"({(np.median(bench) / sim.START_U - 1) * 100:+.2f}%)",
                 color=TXT, fontsize=12, pad=12)
    lg = ax.legend(loc="upper left", fontsize=9, framealpha=0)
    for t in lg.get_texts():
        t.set_color(TXT)
    lo = min(float(np.min(m)) for m in meds) - 22
    hi = max(float(np.max(m)) for m in meds) + 22
    ax.set_ylim(lo, hi)
    fig.subplots_adjust(left=0.085, right=0.975, top=0.87, bottom=0.125)
    path = os.path.join(sim.OUT, "模拟_3个月_对比.png")
    fig.savefig(path, facecolor=DARK)
    plt.close(fig)
    print("图：", path)


if __name__ == "__main__":
    main()

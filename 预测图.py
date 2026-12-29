# -*- coding: utf-8 -*-
"""预测 K 线图：普通方格 K 线 + 左侧历史最高/最低标记 + 底部 3 天一格时间轴 + 右侧黑色预测折线。

预测口径（用户确认）：
  * 方向：策略信号（MA20 > MA60 且 60 日动量 > 0 视为多头 → 向上，否则向下）
  * 跨度：未来 3 个交易日（与底部 3 天一轴对齐）
  * 幅度：近 60 日平均绝对日涨跌 × 0.8 逐步衰减，并截断在历史最高/最低之间
"""
import os
import sys
import json
import datetime

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator

from 历史库 import query_kline, connect

try:
    import 汇率
except Exception:  # pragma: no cover
    汇率 = None

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "输出", "图表")
DATA = os.path.join(BASE, "数据")
BARS = int(os.environ.get("KLINE_BARS", "60"))
PRED_DAYS = 3

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False

UP, DOWN = "#e74c3c", "#2ecc71"
BLACK = "#111111"

# ---- 深色主题配色（页面为深黑，图表同色系）
DARK_BG = "#0b0e14"
TEXT = "#e5e7eb"
AXIS = "#cbd5e1"
PRED = "#f8fafc"
UP_D = "#ef5350"
DOWN_D = "#26a69a"
HI_D = "#f87171"
LO_D = "#4ade80"


def load_symbol(code):
    df = query_kline([code])
    if df.empty:
        raise SystemExit(f"{code} 没有 K 线数据")
    df = df.sort_values("date").reset_index(drop=True)
    return df


def predict(df):
    """返回 (方向, [未来 3 个交易日价格], 说明)。"""
    d = df.tail(BARS).reset_index(drop=True)
    close = d["close"].astype(float)
    ma20 = close.rolling(20).mean().iloc[-1]
    ma60 = close.rolling(60).mean().iloc[-1] if len(close) >= 60 else close.mean()
    mom = close.iloc[-1] / close.iloc[-61] - 1 if len(close) > 60 else 0.0
    long_ = bool(ma20 > ma60 and mom > 0)
    direction = 1 if long_ else -1
    vol = float(close.pct_change().abs().tail(60).mean() or 0.01)
    step = vol * 0.8
    last = float(close.iloc[-1])
    hi = float(df["high"].max())
    lo = float(df["low"].min())
    pts = []
    for k in range(1, PRED_DAYS + 1):
        px = last * (1 + direction * step * k)
        px = min(max(px, lo), hi)
        pts.append(px)
    tag = "多头" if long_ else "空头"
    return direction, pts, f"{tag} · 近60日平均日波动 {vol * 100:.2f}% · 预测{PRED_DAYS}日"


def _u_scale(code):
    """价格折成 u：A股=人民币 1:1；美股按实时汇率。"""
    if 汇率 is None:
        return 1.0
    try:
        if code.upper().endswith(".HK"):
            return float(汇率.rate_to_u("HKD"))
        if code.isdigit():
            return 1.0
        return float(汇率.rate_to_u("USD"))
    except Exception:
        return 1.0


def draw(code="510300", out_name=None, start=None, end=None, bars=None):
    df = load_symbol(code)
    scale = _u_scale(code)
    full = df.copy()
    full["close"] = full["close"].astype(float)
    if start or end:
        f = df.copy()
        if start:
            f = f[f["date"] >= pd.to_datetime(start)]
        if end:
            f = f[f["date"] <= pd.to_datetime(end)]
        if len(f) >= 2:
            df = f
    d = df.tail(int(bars or BARS)).reset_index(drop=True)
    n = len(d)
    xs = np.arange(n)
    fig, ax = plt.subplots(figsize=(11.8, 5.1), dpi=140, facecolor=DARK_BG)
    ax.set_facecolor(DARK_BG)

    # ---- 方格 K 线（普通股市样式，价格统一折成 u）
    for i, r in d.iterrows():
        o, c, h, l = (r["open"] * scale, r["close"] * scale,
                      r["high"] * scale, r["low"] * scale)
        color = UP_D if c >= o else DOWN_D
        ax.vlines(i, l, h, color=color, linewidth=0.8, zorder=3)
        body = abs(c - o) or (h - l) * 0.002
        ax.bar(i, body, width=0.62, bottom=min(o, c), color=color,
               edgecolor=color, linewidth=0.3, zorder=2)

    close = d["close"].astype(float)
    full_close = full["close"].astype(float) * scale
    ma20 = full_close.rolling(20).mean().tail(n).values
    ma60 = full_close.rolling(60).mean().tail(n).values
    ax.plot(xs, ma20, color="#f5a623", linewidth=1.0, label="MA20")
    ax.plot(xs, ma60, color="#4fa3d9", linewidth=1.0, label="MA60")

    # ---- 左侧历史最高/最低标记（只画短标记，不横穿全图；超出画面时贴边显示）
    hi, lo = float(full["high"].max()) * scale, float(full["low"].min()) * scale
    hi_w, lo_w = float(d["high"].max()) * scale, float(d["low"].min()) * scale
    span = (hi_w - lo_w) or hi_w * 0.01
    y_top = hi_w + span * 0.10
    y_bot = lo_w - span * 0.10
    for y_real, txt, col, at_top in ((hi, f"历史最高 {hi:.2f}u", HI_D, True),
                                     (lo, f"历史最低 {lo:.2f}u", LO_D, False)):
        inside = (y_bot <= y_real <= y_top)
        y = y_real if inside else (y_top - span * 0.04 if at_top else y_bot + span * 0.04)
        ax.plot([-3.6, -2.0], [y, y], color=col, linewidth=1.6,
                solid_capstyle="butt", zorder=1, clip_on=False)
        ax.text(-4.0, y, txt, ha="right", va="center", fontsize=9.2, color=col)
        if not inside:
            ax.text(-2.0, y, "↑" if at_top else "↓", ha="left", va="center",
                    fontsize=8, color=col)

    # ---- 预测：虚线 K 线，实际 K 线保持实线
    direction, pts, note = predict(full)
    pts = [p * scale for p in pts]
    last_x, last_px = n - 1, float(close.iloc[-1]) * scale
    avg_range = float((d["high"] - d["low"]).mean()) * scale
    prev_px = last_px
    for k, close_px in enumerate(pts):
        open_px = prev_px
        color = UP_D if close_px >= open_px else DOWN_D
        hi = max(open_px, close_px) + avg_range * 0.25
        lo = min(open_px, close_px) - avg_range * 0.25
        xpos = n + k
        ax.vlines(xpos, lo, hi, color=color, linewidth=0.9,
                  linestyle="--", zorder=5, alpha=0.8)
        ax.bar(xpos, abs(close_px - open_px) or avg_range * 0.02,
               width=0.54, bottom=min(open_px, close_px),
               color=color, edgecolor=color, linewidth=0.9,
               linestyle="--", fill=False, zorder=5, alpha=0.9)
        prev_px = close_px
    px_list = [last_x] + [n + k for k in range(PRED_DAYS)]
    py_list = [last_px] + pts
    ax.plot(px_list, py_list, color=PRED, linewidth=1.6, linestyle="--",
            marker="o", markersize=4, markerfacecolor=PRED, zorder=6)
    ax.annotate(f"{pts[-1]:.2f}", xy=(px_list[-1], py_list[-1] + (hi_w - lo_w) * 0.022),
                textcoords="offset points", xytext=(-10, 9), fontsize=8.8,
                color=PRED, ha="right", va="bottom")

    # ---- 底部黑色时间轴：3 天一个刻度
    ax.set_xlim(-6.4, n + PRED_DAYS + 2.6)
    pad = (hi_w - lo_w) * 0.10
    ax.set_ylim(min(lo_w, min(pts)) - pad, max(hi_w, max(pts)) + pad)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.spines["bottom"].set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])
    yb = ax.get_ylim()[0]
    step_y = (hi_w - lo_w) * 0.012
    ax.plot([-1, n + PRED_DAYS + 2.0], [yb, yb], color=AXIS, linewidth=1.2, clip_on=False)

    # 3 天一格的主刻度 + 未来 3 天的预测刻度（灰色虚线分隔）
    tick_offsets = list(range(0, n, 3))
    for i in tick_offsets:
        if i >= n:
            break
        ax.plot([i, i], [yb, yb + step_y], color=AXIS, linewidth=1.2)
        ax.text(i, yb - pad * 0.55, d.loc[i, "date"].strftime("%m-%d"),
                ha="center", va="top", fontsize=9, color=AXIS)
    for k in range(1, PRED_DAYS + 1):
        ax.plot([n - 1 + k, n - 1 + k], [yb, yb + step_y],
                color="#5b6473", linewidth=1.0, linestyle=":")
    # 右侧价格刻度（普通股市样式）
    ax.yaxis.set_major_locator(MaxNLocator(5))
    ax.tick_params(axis="y", right=True, labelright=True, left=False, labelleft=False,
                   labelsize=9.5, length=0, pad=2, colors=AXIS)
    ax.yaxis.tick_right()

    ax.set_title(f"{d['name'].iloc[-1]}（{code}）  最新 {last_px:.2f}u  "
                 f"预测 {pts[-1]:.2f}u  {note}", fontsize=13, color=TEXT)
    handles, labels = ax.get_legend_handles_labels()
    handles += [
        Line2D([0], [0], color=TEXT, linewidth=1.6, label="实际 K 线"),
        Line2D([0], [0], color=TEXT, linewidth=1.6, linestyle="--", label="预测 K 线"),
    ]
    labels += ["实际 K 线", "预测 K 线"]
    ax.legend(handles=handles, labels=labels, loc="upper right",
              bbox_to_anchor=(0.99, 0.97), fontsize=9,
              frameon=False, ncol=2, labelcolor=TEXT)
    fig.subplots_adjust(left=0.088, right=0.918, top=0.875, bottom=0.15)
    out = os.path.join(OUT, out_name or f"预测_{code}.png")
    os.makedirs(OUT, exist_ok=True)
    fig.savefig(out, facecolor=DARK_BG)
    plt.close(fig)
    return out, direction, pts, note

def main():
    codes = sys.argv[1:] or ["510300", "NVDA"]
    for code in codes:
        out, direction, pts, note = draw(code)
        print(f"{code}: {out}  方向={'上' if direction > 0 else '下'}  "
              f"预测={[round(p, 3) for p in pts]}  {note}")


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""生成 K 线图 + 权益曲线 + 看板.html
用法：
    python 画图.py            # 用 配置.json 的股票池
    python 画图.py --config 配置_200元.json
"""
import json
import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager, rcParams

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "数据")
OUT = os.path.join(BASE, "输出")
BACKUP = os.path.join(BASE, "输出_10万备份")
CHART = os.path.join(OUT, "图表")
os.makedirs(CHART, exist_ok=True)

# 中文字体
_avail = {f.name for f in font_manager.fontManager.ttflist}
for _name in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC"):
    if _name in _avail:
        rcParams["font.family"] = _name
        break
rcParams["axes.unicode_minus"] = False

RED, GREEN = "#ef5350", "#26a69a"   # A股习惯：红涨绿跌（深色底）
DARK, TXT, AXISC, GRIDC = "#0b0e14", "#e5e7eb", "#cbd5e1", "#222a35"
BARS = int(os.environ.get("KLINE_BARS", "160"))


def load_cfg():
    path = "配置.json"
    if "--config" in sys.argv:
        i = sys.argv.index("--config")
        if i + 1 < len(sys.argv):
            path = sys.argv[i + 1]
    with open(os.path.join(BASE, path), "r", encoding="utf-8-sig") as f:
        return json.load(f)


def latest_map():
    p = os.path.join(OUT, "最新信号.json")
    if not os.path.exists(p):
        return {}
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        return {x["代码"]: x for x in d.get("标的", [])}
    except Exception:
        return {}


def draw_candle(it, status):
    code, name = it["代码"], it["名称"]
    p = os.path.join(DATA, f"{code}.csv")
    if not os.path.exists(p):
        print(f"  [跳过] {code} 无数据")
        return None
    df = pd.read_csv(p)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    df["ma20"] = df["close"].rolling(20).mean()
    df["ma60"] = df["close"].rolling(60).mean()
    d = df.tail(BARS).reset_index(drop=True)
    if len(d) < 20:
        print(f"  [跳过] {code} 数据不足")
        return None

    x = np.arange(len(d))
    o, c, h, l = d["open"].values, d["close"].values, d["high"].values, d["low"].values
    up = c >= o
    fig, ax = plt.subplots(figsize=(11.4, 5.6), dpi=140, facecolor=DARK)
    ax.set_facecolor(DARK)
    ax.vlines(x, l, h, color="#5b6473", linewidth=0.7, zorder=2)
    ax.bar(x[up], (c - o)[up], bottom=o[up], width=0.62, color=RED, edgecolor=RED, zorder=3)
    ax.bar(x[~up], (o - c)[~up], bottom=c[~up], width=0.62, color=GREEN, edgecolor=GREEN, zorder=3)
    ax.plot(x, d["ma20"].values, color="#f5a623", linewidth=1.2, label="MA20")
    ax.plot(x, d["ma60"].values, color="#4fa3d9", linewidth=1.2, label="MA60")

    try:
        import 预测图 as forecast
        _, pred_pts, _ = forecast.predict(df)
    except Exception:
        pred_pts = []
    avg_range = float((d["high"] - d["low"]).mean())
    prev_close = float(d["close"].iloc[-1])
    for k, close_px in enumerate(pred_pts):
        open_px = prev_close
        color = RED if close_px >= open_px else GREEN
        hi = max(open_px, close_px) + avg_range * 0.25
        lo = min(open_px, close_px) - avg_range * 0.25
        xpos = len(d) + k
        ax.vlines(xpos, lo, hi, color=color, linewidth=0.9,
                  linestyle="--", zorder=5, alpha=0.8)
        ax.bar(xpos, abs(close_px - open_px) or avg_range * 0.02,
               width=0.54, bottom=min(open_px, close_px),
               color=color, edgecolor=color, linewidth=0.9,
               linestyle="--", fill=False, zorder=5, alpha=0.9)
        prev_close = close_px

    last = d.iloc[-1]
    trend = bool(status.get("趋势", last["close"] > last["ma60"])) if status else bool(last["close"] > last["ma60"])
    tag = "多头" if trend else "空头"
    color = RED if trend else GREEN
    ax.annotate(f"{last['close']:.3f}", xy=(len(d) - 1, last["close"]),
                xytext=(6, 0), textcoords="offset points", color=color, fontsize=10, va="center")
    ax.set_title(f"{name}（{code}）  最新 {last['date']:%Y-%m-%d} 收盘 {last['close']:.3f}  状态：{tag}",
                 fontsize=13, color=TXT, pad=12)
    step = max(1, len(d) // 9)
    ax.set_xticks(x[::step])
    ax.set_xticklabels([t.strftime("%y-%m-%d") for t in d["date"][::step]], fontsize=9.5, color=AXISC)
    ax.grid(color=GRIDC, alpha=0.9, linestyle="--", linewidth=0.7)
    from matplotlib.lines import Line2D
    handles, labels = ax.get_legend_handles_labels()
    handles += [
        Line2D([0], [0], color=TXT, linewidth=1.6, label="实际 K 线"),
        Line2D([0], [0], color=TXT, linewidth=1.6, linestyle="--", label="预测 K 线"),
    ]
    labels += ["实际 K 线", "预测 K 线"]
    ax.legend(handles=handles, labels=labels, loc="upper left",
              fontsize=9.5, framealpha=0, labelcolor=TXT)
    ax.set_ylabel("价格", color=AXISC)
    fig.tight_layout()
    fn = f"{code}_{name}_K线.png"
    fig.savefig(os.path.join(CHART, fn), facecolor=DARK)
    plt.close(fig)
    print(f"  [K线] {code} {name} -> 图表/{fn}")
    return fn


def draw_equity(market):
    p1 = os.path.join(BACKUP, f"equity_{market}.csv")
    p2 = os.path.join(BACKUP, f"equity_基准_{market}.csv")
    if not (os.path.exists(p1) and os.path.exists(p2)):
        return None
    a = pd.read_csv(p1, parse_dates=["date"])
    b = pd.read_csv(p2, parse_dates=["date"])
    if a.empty or b.empty:
        return None
    a["ret"] = a["total"] / a["total"].iloc[0] - 1
    b["ret"] = b["total"] / b["total"].iloc[0] - 1
    fig, ax = plt.subplots(figsize=(11.4, 4.8), dpi=140, facecolor=DARK)
    ax.set_facecolor(DARK)
    ax.plot(a["date"], a["ret"] * 100, color="#ff6b6b", linewidth=1.5, label="策略")
    ax.plot(b["date"], b["ret"] * 100, color="#8b95a5", linewidth=1.3, linestyle="--", label="等权买入持有")
    ax.axhline(0, color="#3a4250", linewidth=0.8)
    ax.grid(color=GRIDC, alpha=0.9, linestyle="--", linewidth=0.7)
    ax.legend(loc="upper left", fontsize=9.5, framealpha=0, labelcolor=TXT)
    ax.set_title(f"{market}：策略 vs 等权买入持有（10 万本金版，累计收益 %）", fontsize=12)
    ax.set_ylabel("累计收益率 %")
    fig.tight_layout()
    fn = f"{market}_权益曲线.png"
    fig.savefig(os.path.join(CHART, fn), facecolor=DARK)
    plt.close(fig)
    print(f"  [权益] {market} -> 图表/{fn}")
    return fn


def build_html(pool, files):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sig = ""
    p = os.path.join(OUT, "最新信号.txt")
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8-sig") as f:
            sig = f.read()
    parts = [f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>量化模拟盘看板</title>
<style>
 html {{ -webkit-font-smoothing:antialiased; }}
 body {{ margin:0; padding:30px 34px 60px; color:#e8ecf1; max-width:1240px; margin-left:auto; margin-right:auto;
  background:radial-gradient(1200px 620px at 18% -12%,#151b25 0%,#0a0c10 55%,#090b0f 100%) fixed;
  font:16px/1.6 -apple-system,BlinkMacSystemFont,"SF Pro Display","SF Pro Text","PingFang SC","Helvetica Neue","Microsoft YaHei",sans-serif; }}
 h1 {{ font-size:26px; font-weight:700; margin:0 0 8px; letter-spacing:.2px; color:#f8fafc; }}
 h2 {{ font-size:19px; font-weight:600; margin:30px 0 16px; color:#f8fafc; }}
 .meta {{ color:#8b95a5; font-size:14px; margin-bottom:18px; }}
 .grid {{ display:grid; grid-template-columns: repeat(auto-fill, minmax(520px, 1fr)); gap:18px; }}
 .card {{ background:linear-gradient(180deg,#161a21,#11151b); border:1px solid rgba(255,255,255,.07); border-radius:20px; padding:10px; box-shadow:0 12px 34px rgba(0,0,0,.32); }}
 .card img {{ width:100%; display:block; border-radius:14px; }}
 .card .cap {{ font-size:13.5px; color:#8b95a5; margin:10px 6px 4px; }}
 pre {{ background:linear-gradient(180deg,#151920,#111419); border:1px solid rgba(255,255,255,.07); border-radius:20px; padding:20px 22px; box-shadow:0 12px 34px rgba(0,0,0,.32); overflow:auto; font-size:14px; line-height:1.8; color:#dbe3ee; }}
</style></head><body>
<h1>量化模拟盘看板</h1>
<div class="meta">生成时间：{now} ｜ 数据：{len(pool)} 只标的 ｜ K线窗口：最近 {BARS} 根</div>
<div class="grid">
"""]
    for it, fn in files:
        if not fn:
            continue
        parts.append(f'<div class="card"><img src="图表/{fn}" alt="{it["名称"]}"><div class="cap">{it["名称"]}（{it["代码"]}）</div></div>\n')
    parts.append('</div>\n')
    parts.append('<h2>策略 vs 等权买入持有（10 万本金版）</h2>\n<div class="grid">\n')
    for m in ("A股", "港股", "美股"):
        fn = f"{m}_权益曲线.png"
        if os.path.exists(os.path.join(OUT, "图表", fn)):
            parts.append(f'<div class="card"><img src="图表/{fn}" alt="{m}权益曲线"><div class="cap">{m} 权益曲线（红=策略，灰=等权基准）</div></div>\n')
    parts.append('</div>\n<h2>最新信号</h2>\n<pre>')
    parts.append(sig.replace("&", "&amp;").replace("<", "&lt;"))
    parts.append("</pre>\n</body></html>")
    out = os.path.join(OUT, "看板.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write("".join(parts))
    return out


def main():
    cfg = load_cfg()
    pool = [it for it in cfg["股票池"] if os.path.exists(os.path.join(DATA, f"{it['代码']}.csv"))]
    status = latest_map()
    files = []
    print("== 生成 K 线 ==")
    for it in pool:
        files.append((it, draw_candle(it, status.get(it["代码"]))))
    print("== 生成权益曲线 ==")
    for market in ("A股", "港股", "美股"):
        draw_equity(market)
    out = build_html(pool, files)
    print(f"看板已生成：{out}")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""代码与回测 · 量化看盘（预览用，不是正式信号）

- 抓腾讯实时价 + 今日分时，画“日K+实时尾柱”和“今日分时”，每 60 秒刷新
- 正式信号仍然只由收盘后的 模拟盘.py 生成（信号看前一日收盘）
- 用法：python 盯盘.py          跑一次
        python 盯盘.py --loop 60 每 60 秒刷新一次（配合 盯盘.bat 双击）
"""
import argparse
import json
import os
import time
import urllib.request
from datetime import datetime, timedelta

import pandas as pd

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.patches import Rectangle
    from matplotlib.lines import Line2D
    import matplotlib.dates as mdates
    _HAS_MPL = True
except ImportError:  # 服务端只用 load_cfg/realtime；没有 matplotlib 也能启动
    plt = None
    font_manager = None
    Rectangle = None
    mdates = None
    _HAS_MPL = False

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "数据")
OUT = os.path.join(BASE, "输出")
CHART = os.path.join(OUT, "图表")
CFG_PATH = os.path.join(BASE, "配置.json")
os.makedirs(CHART, exist_ok=True)

if _HAS_MPL:
    for _name in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC"):
        if _name in {f.name for f in font_manager.fontManager.ttflist}:
            plt.rcParams["font.family"] = _name
            break
    plt.rcParams["axes.unicode_minus"] = False

RED, GREEN = "#ff6b6b", "#30d158"      # A股习惯：红涨绿跌（深色底适配）
DK_BG, DK_TXT, DK_AX, DK_GRID = "#0b0e14", "#e5e7eb", "#cbd5e1", "#222a35"
LIVE = "#f39c12"                        # 实时柱/实时价
BARS = int(os.environ.get("KLINE_BARS", "60"))


def load_cfg():
    with open(CFG_PATH, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def qt_code(it):
    code = it["代码"]
    if it["市场"] == "A股":
        return ("sh" if code[0] in "569" else "sz") + code
    if it["市场"] == "港股":
        return "hk" + code.upper().replace(".HK", "")
    return "us" + code


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=6).read()


def realtime(codes):
    raw = _get("https://qt.gtimg.cn/q=" + ",".join(codes)).decode("gbk", "ignore")
    out = {}
    for line in raw.split(";"):
        line = line.strip()
        if not line or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.replace("v_", "").strip()
        p = val.strip().strip('"').split("~")
        if len(p) < 6:
            continue

        def f(i):
            try:
                return float(p[i])
            except Exception:
                return 0.0

        out[key] = {
            "name": p[1] if len(p) > 1 else key,
            "price": f(3), "prev": f(4), "open": f(5),
            "high": f(33), "low": f(34), "time": p[30] if len(p) > 30 else "",
        }
    return out


def fetch_minute(code):
    """返回 (日期字符串, [(HH:MM, price), ...])，失败返回 ("", [])"""
    try:
        raw = _get(f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={code}")
        js = json.loads(raw.decode("utf-8", "ignore"))
        node = js["data"][code]["data"]
        pts = []
        for s in node["data"]:
            parts = s.split()
            if len(parts) >= 2:
                pts.append((parts[0][:2] + ":" + parts[0][2:], float(parts[1])))
        return node.get("date", ""), pts
    except Exception:
        return "", []


def _ret(closes, price, n):
    if len(closes) >= n and closes[-n]:
        return price / closes[-n] - 1
    return None


def _ytd(closes, dates, price):
    year = datetime.now().year
    base = None
    for c, d in zip(closes, dates):
        if d.year == year - 1:
            base = c
    return price / base - 1 if base else None


def _anchor_before(closes, dates, cutoff):
    """cutoff 之前最后一个交易日的收盘价（自然周/自然月口径）"""
    base = None
    for c, d in zip(closes, dates):
        if d.date() < cutoff:
            base = c
    return base


def _natural(closes, dates, price, cutoff):
    base = _anchor_before(closes, dates, cutoff)
    return price / base - 1 if base else None


LABELS = {"1日": "1日", "1周": "1周(本周)", "1月": "1月(本月)",
          "3月": "3月", "6月": "6月", "1年": "1年", "今年": "今年"}


def load_prev_signal():
    p = os.path.join(OUT, "上次信号.json")
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            js = json.load(f)
        return {x["代码"]: x for x in js.get("标的", [])}
    except Exception:
        return {}


def fmt_pct(v):
    return f"{v*100:+.2f}%" if v is not None else "—"


def load_pool(cfg):
    rows = []
    for it in cfg["股票池"]:
        path = os.path.join(DATA, f"{it['代码']}.csv")
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path)
        df["date"] = pd.to_datetime(df["date"])
        rows.append((it, df.sort_values("date").reset_index(drop=True)))
    return rows


def _in_session(market, qt_time):
    if not qt_time or len(qt_time) < 12:
        return False
    if qt_time[:8] != datetime.now().strftime("%Y%m%d"):
        return False
    hm = int(qt_time[8:12])
    if market == "A股":
        return (915 <= hm <= 1135) or (1255 <= hm <= 1505)
    if market == "港股":
        return (930 <= hm <= 1205) or (1255 <= hm <= 1605)
    return hm >= 2130 or hm <= 505


def probe(it, df, q, cfg):
    s = cfg["策略"]
    closes = [float(x) for x in df["close"].tolist()]
    price = q.get("price", 0) if q else 0
    live = bool(price and price > 0)
    if not live:
        price = closes[-1]
    series = closes + [price]
    ma20 = sum(series[-s["均线短"]:]) / s["均线短"]
    ma60 = sum(series[-s["均线长"]:]) / s["均线长"]
    base = series[-1 - s["动量窗口"]] if len(series) > s["动量窗口"] else series[0]
    mom = price / base - 1
    bullish = (ma20 > ma60) and (mom > 0)
    return {
        "代码": it["代码"], "名称": it["名称"], "现价": price,
        "昨收": q.get("prev", 0) if q else 0, "实时": live,
        "盘中": _in_session(it["市场"], q.get("time", "") if q else ""),
        "今开": q.get("open", 0) if q else 0, "最高": q.get("high", 0) if q else 0,
        "最低": q.get("low", 0) if q else 0,
        "MA20": ma20, "MA60": ma60, "动量": mom, "多头": bullish,
        "距MA20": price / ma20 - 1 if ma20 else 0,
        "距MA60": price / ma60 - 1 if ma60 else 0,
        "日期": df["date"].iloc[-1].strftime("%Y-%m-%d"),
        "涨跌": {
            "1日": price / closes[-1] - 1 if closes and closes[-1] else None,
            "1周": _natural(closes, list(df["date"]), price,
                             datetime.now().date() - timedelta(days=datetime.now().isoweekday() - 1)),
            "1月": _natural(closes, list(df["date"]), price,
                             datetime.now().date().replace(day=1)),
            "3月": _ret(closes, price, 63),
            "6月": _ret(closes, price, 126),
            "1年": _ret(closes, price, 250),
            "今年": _ytd(closes, list(df["date"]), price),
        },
    }


def draw_live_candle(it, df, r):
    """日K（最近 BARS 根）+ 交易时段内画一根实时尾柱"""
    d = df.tail(BARS).reset_index(drop=True)
    ma20 = df["close"].rolling(20).mean().tail(BARS).tolist()
    ma60 = df["close"].rolling(60).mean().tail(BARS).tolist()
    fig, ax = plt.subplots(figsize=(9.4, 4.4), dpi=130, facecolor=DK_BG)
    ax.set_facecolor(DK_BG)
    for _sp in ax.spines.values(): _sp.set_color(DK_GRID)
    for i, row in d.iterrows():
        c = RED if row["close"] >= row["open"] else GREEN
        ax.vlines(i, row["low"], row["high"], color=c, linewidth=0.8)
        body_l = min(row["open"], row["close"])
        body_h = abs(row["close"] - row["open"]) or (row["high"] - row["low"]) * 0.02
        ax.add_patch(Rectangle((i - 0.32, body_l), 0.64, body_h, color=c, alpha=0.9))
    ax.plot(range(len(d)), ma20, color="#f5a623", lw=1.1, label="MA20")
    ax.plot(range(len(d)), ma60, color="#4fa3d9", lw=1.1, label="MA60")
    if r["盘中"]:
        i = len(d)
        o = r["今开"] if r["今开"] > 0 else d["close"].iloc[-1]
        h = max(r["最高"], r["现价"], o)
        l = min([x for x in (r["最低"], r["现价"], o) if x > 0])
        ax.vlines(i, l, h, color=LIVE, linewidth=1.4)
        ax.add_patch(Rectangle((i - 0.32, min(o, r["现价"])), 0.64,
                               abs(r["现价"] - o) or (h - l) * 0.02,
                               facecolor="none", edgecolor=LIVE, linewidth=1.5))
        ax.axhline(r["现价"], color=LIVE, lw=0.8, ls="--", alpha=0.6)
        ax.annotate(f"实时 {r['现价']:.3f}", xy=(i, r["现价"]), xytext=(-6, 12),
                    textcoords="offset points", fontsize=9, color=LIVE, ha="right")
    # 预测未来 3 根 K 线：虚线 + 空心，和真实 K 线区分
    try:
        import 预测图 as forecast
        _, pred_pts, _ = forecast.predict(df)
    except Exception:
        pred_pts = []
    pred_start = len(d) + (1 if r["盘中"] else 0)
    avg_range = float((d["high"] - d["low"]).mean())
    prev_close = float(d["close"].iloc[-1])
    for k, close_px in enumerate(pred_pts):
        open_px = prev_close
        color = RED if close_px >= open_px else GREEN
        hi = max(open_px, close_px) + avg_range * 0.25
        lo = min(open_px, close_px) - avg_range * 0.25
        xpos = pred_start + k
        ax.vlines(xpos, lo, hi, color=color, linewidth=0.9,
                  linestyle="--", alpha=0.8)
        ax.add_patch(Rectangle(
            (xpos - 0.28, min(open_px, close_px)), 0.56,
            abs(close_px - open_px) or avg_range * 0.02,
            facecolor="none", edgecolor=color,
            linewidth=1.1, linestyle="--", alpha=0.9))
        prev_close = close_px
    step = max(1, len(d) // 6)
    ticks = list(range(0, len(d), step))
    ax.set_xticks(ticks)
    ax.set_xticklabels([d["date"].iloc[i].strftime("%m-%d") for i in ticks], fontsize=8.5, color=DK_AX)
    if r["盘中"] and r["昨收"]:
        chg = (r["现价"] / r["昨收"] - 1) * 100
        price_txt = f"{r['现价']:.3f}  {chg:+.2f}%"
    else:
        price_txt = f"收盘 {r['现价']:.3f}"
    flag = "多头" if r["多头"] else "空头"
    color = RED if r["多头"] else GREEN
    ax.set_title(f"{r['名称']}（{r['代码']}）  {price_txt}  {flag}   动量 {r['动量']*100:+.1f}%",
                 fontsize=11, color=color)
    ax.grid(color=DK_GRID, alpha=0.9, ls=":", lw=0.7)
    handles, labels = ax.get_legend_handles_labels()
    handles += [
        Line2D([0], [0], color=DK_TXT, linewidth=1.8, label="实际 K 线"),
        Line2D([0], [0], color=DK_TXT, linewidth=1.8, linestyle="--", label="预测 K 线"),
    ]
    labels += ["实际 K 线", "预测 K 线"]
    ax.legend(handles=handles, labels=labels, loc="upper left",
              fontsize=8.5, framealpha=0, labelcolor=DK_TXT)
    ax.set_xlim(-1, pred_start + len(pred_pts) + 0.5)
    fig.tight_layout()
    path = os.path.join(CHART, f"live_{r['代码']}.png")
    fig.savefig(path, facecolor=DK_BG)
    plt.close(fig)
    return f"live_{r['代码']}.png"


def draw_minute(it, date, pts, r):
    """分时线（当天有数据就是今日，休市时是最近交易日）"""
    if len(pts) < 5:
        return None
    xs = list(range(len(pts)))
    ys = [p for _, p in pts]
    fig, ax = plt.subplots(figsize=(9.4, 3.4), dpi=130, facecolor=DK_BG)
    ax.set_facecolor(DK_BG)
    for _sp in ax.spines.values(): _sp.set_color(DK_GRID)
    ax.plot(xs, ys, color="#4da3ff", lw=1.3)
    ax.fill_between(xs, ys, min(ys), color="#4da3ff", alpha=0.12)
    if r["昨收"]:
        ax.axhline(r["昨收"], color="#8b95a5", lw=0.8, ls="--", label="昨收")
    step = max(1, len(pts) // 6)
    ticks = list(range(0, len(pts), step))
    ax.set_xticks(ticks)
    ax.set_xticklabels([pts[i][0] for i in ticks], fontsize=8.5, color=DK_AX)
    chg = (ys[-1] / ys[0] - 1) * 100 if ys[0] else 0
    label = f"{date} 分时" if date else "分时"
    ax.set_title(f"{r['名称']} {label}  最新 {ys[-1]:.3f}（较开盘 {chg:+.2f}%）", fontsize=10.5, color=DK_TXT)
    ax.grid(color=DK_GRID, alpha=0.9, ls=":", lw=0.7)
    ax.legend(loc="upper left", fontsize=8.5, framealpha=0, labelcolor=DK_TXT)
    fig.tight_layout()
    path = os.path.join(CHART, f"minute_{r['代码']}.png")
    fig.savefig(path, facecolor=DK_BG)
    plt.close(fig)
    return f"minute_{r['代码']}.png"


CLOCK_JS = """<script>
(function(){
  var PERIOD = 60;
  var t0 = Date.now();
  function pad(n){ return n < 10 ? '0' + n : '' + n; }
  function fmt(d){ return pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds()); }
  function hm(minutes){
    var t = Math.max(0, Math.round(minutes * 60));
    var h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60;
    return (h ? h + '时' : '') + m + '分' + s + '秒';
  }
  function market(d){
    var wd = d.getDay();
    if (wd === 0 || wd === 6) return { text: '周末休市', live: false };
    var mm = d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60;
    var o1 = 9 * 60 + 30, c1 = 11 * 60 + 30, o2 = 13 * 60, c2 = 15 * 60;
    if (mm < o1)  return { text: '距开盘 ' + hm(o1 - mm), live: false };
    if (mm < c1)  return { text: '交易中 · 距午休 ' + hm(c1 - mm), live: true };
    if (mm < o2)  return { text: '午间休市 · 距开盘 ' + hm(o2 - mm), live: false };
    if (mm < c2)  return { text: '交易中 · 距收盘 ' + hm(c2 - mm), live: true };
    return { text: '已收盘', live: false };
  }
  function tick(){
    var d = new Date();
    document.getElementById('now').textContent = fmt(d);
    document.getElementById('cd').textContent = Math.max(0, Math.ceil((t0 + PERIOD * 1000 - Date.now()) / 1000));
    var mk = market(d);
    var el = document.getElementById('mkt');
    el.textContent = mk.text;
    el.style.color = mk.live ? '#e74c3c' : '#888';
    el.style.fontWeight = mk.live ? '700' : '400';
  }
  tick();
  setInterval(tick, 1000);
})();
</script>"""


def render_html(rows, n_hold, kfiles, mfiles, ts, path, prev_holds=None, buy=None, sell=None):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    buys = buy or []
    sells = sell or []
    kcards = "".join(
        f'<div class="card"><img src="图表/{fn}?v={ts}" alt="{r["名称"]}">'
        f'<div class="cap">{r["名称"]}（{r["代码"]}）</div></div>\n'
        for r, fn in zip(rows, kfiles) if fn)
    mcards = "".join(
        f'<div class="card"><img src="图表/{fn}?v={ts}" alt="{r["名称"]}分时">'
        f'<div class="cap">{r["名称"]} 今日分时</div></div>\n'
        for r, fn in zip(rows, mfiles) if fn)
    trs = []
    for r in rows:
        color = RED if r["多头"] else GREEN
        trs.append(
            "<tr>"
            f"<td>{r['名称']}<br><span class=code>{r['代码']}</span></td>"
            f"<td class=num>{r['现价']:.3f}</td>"
            f"<td class=num>{r['距MA20']*100:+.2f}%</td>"
            f"<td class=num>{r['距MA60']*100:+.2f}%</td>"
            f"<td class=num>{r['动量']*100:+.1f}%</td>"
            f"<td style='color:{color};font-weight:700'>{'多头' if r['多头'] else '空头'}</td>"
            f"<td class=hint>{'实时' if r['实时'] else '取昨收'}</td>"
            "</tr>")
    holds = sorted([r for r in rows if r["多头"]], key=lambda x: x["动量"], reverse=True)[:n_hold]
    hold_txt = "、".join(f"{h['名称']}({h['动量']*100:+.1f}%)" for h in holds) or "空仓"
    periods = ["1日", "1周", "1月", "3月", "6月", "1年", "今年"]
    ret_rows = []
    for r in rows:
        tds = "".join(
            f"<td class=num style='color:{RED if (r['涨跌'][p] or 0) >= 0 else GREEN}'>"
            f"{fmt_pct(r['涨跌'][p])}</td>"
            for p in periods)
        ret_rows.append(f"<tr><td>{r['名称']}<br><span class=code>{r['代码']}</span></td>{tds}</tr>")
    if prev_holds is None:
        plan_html = ('<div class="card" style="padding:14px">还没有正式信号快照'
                     '（先跑一次 `模拟盘.py --latest`），暂无法算调仓。</div>')
    else:
        prev_txt = "、".join(f"{h['名称']}" for h in prev_holds) or "空仓"
        buy_txt = "、".join(f"{h['名称']}" for h in buys) or "无"
        sell_txt = "、".join(f"{h['名称']}" for h in sells) or "无"
        plan_html = (f'<table><tr><th>项目</th><th>内容</th></tr>'
                     f'<tr><td>上次正式信号持有</td><td>{prev_txt}</td></tr>'
                     f'<tr><td>若现在收盘应持有</td><td>{hold_txt}</td></tr>'
                     f'<tr><td>需要卖出</td><td style="color:{GREEN};font-weight:700">{sell_txt}</td></tr>'
                     f'<tr><td>需要买入</td><td style="color:{RED};font-weight:700">{buy_txt}</td></tr>'
                     f'</table>')
    html = f"""<!DOCTYPE html><html lang=zh-CN><head><meta charset=utf-8>
<meta http-equiv="refresh" content="60">
<title>代码与回测 · 量化看盘</title>
<style>
 html{{-webkit-font-smoothing:antialiased}}
 body{{margin:0;padding:30px 34px 60px;color:#e8ecf1;max-width:1240px;margin-left:auto;margin-right:auto;
  background:radial-gradient(1200px 620px at 18% -12%,#151b25 0%,#0a0c10 55%,#090b0f 100%) fixed;
  font:16px/1.6 -apple-system,BlinkMacSystemFont,"SF Pro Display","SF Pro Text","PingFang SC","Helvetica Neue","Microsoft YaHei",sans-serif}}
 h1{{font-size:26px;font-weight:700;margin:0 0 8px;letter-spacing:.2px;color:#f8fafc}}
 h2{{font-size:19px;font-weight:600;margin:30px 0 16px;color:#f8fafc;letter-spacing:.2px}}
 .meta{{color:#8b95a5;font-size:14px;margin-bottom:18px}}
 .warn{{background:rgba(255,159,10,.09);border:1px solid rgba(255,159,10,.28);color:#ffcf8a;padding:14px 16px;border-radius:14px;font-size:14px;margin-bottom:20px}}
 .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(520px,1fr));gap:18px}}
 .card{{background:linear-gradient(180deg,#161a21,#11151b);border:1px solid rgba(255,255,255,.07);border-radius:20px;
  padding:10px;box-shadow:0 12px 34px rgba(0,0,0,.32)}}
 .card img{{width:100%;display:block;border-radius:14px}}
 .cap{{font-size:13.5px;color:#8b95a5;margin:10px 6px 4px}}
 table{{width:100%;border-collapse:separate;border-spacing:0;background:linear-gradient(180deg,#151920,#111419);
  border:1px solid rgba(255,255,255,.07);border-radius:20px;overflow:hidden;box-shadow:0 12px 34px rgba(0,0,0,.32)}}
 th,td{{padding:14px 16px;border-bottom:1px solid rgba(255,255,255,.05);font-size:15px;text-align:left}}
 th{{color:#8b95a5;font-weight:600;font-size:13px;background:transparent}}
 .num{{text-align:right;font-variant-numeric:tabular-nums}}
 .code{{color:#8b95a5;font-size:12.5px}} .hint{{color:#8b95a5;font-size:13px}}
 .hold{{margin-top:18px;font-size:16px;padding:18px 20px;background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.07);border-radius:16px}}
 .badge{{background:rgba(10,132,255,.14);color:#4da3ff;border:1px solid rgba(10,132,255,.3);padding:4px 12px;border-radius:999px;font-size:14.5px}}
 .clockbar b{{font-variant-numeric:tabular-nums;font-size:15px;color:#f8fafc}} .clockbar .lbl{{color:#8b95a5}} .sep{{color:#3a4250;margin:0 8px}}
 .src{{color:#6b7686;font-size:13px;margin-top:24px;line-height:1.8}}
</style></head><body>
<h1>代码与回测 · 量化看盘</h1>
<div class="meta clockbar">
  <span class="lbl">现在</span> <b id="now">--:--:--</b>
  <span class="sep">｜</span>
  <span class="lbl">距数据刷新</span> <b id="cd">60</b> 秒
  <span class="sep">｜</span>
  <b id="mkt">--</b>
  <span class="sep">｜</span>
  <span class="lbl">本次数据生成于 {now}</span>
</div>
<div class="warn">正式信号只在收盘后生成：前一日收盘价判断 → 次日开盘成交。盘中只做观察，不按这里下单。</div>
<h2>多周期涨跌幅（含盘中实时）</h2>
<table><tr><th>标的</th>{''.join(f'<th class=num>{LABELS[p]}</th>' for p in periods)}</tr>
{''.join(ret_rows)}
</table>
<h2>调仓建议（若现在收盘 vs 上次正式信号）</h2>
{plan_html}
<h2>日 K（橙框=实时尾柱，随现价变化）</h2>
<div class="grid">{kcards or '<div class="card">暂无数据</div>'}</div>
<h2>今日分时</h2>
<div class="grid">{mcards or '<div class="card">暂无分时数据</div>'}</div>
<h2>信号预览</h2>
<table><tr><th>标的</th><th class=num>现价</th><th class=num>距 MA20</th><th class=num>距 MA60</th><th class=num>60日动量</th><th>若现在收盘</th><th>数据</th></tr>
{''.join(trs)}
</table>
<div class="hold">若现在收盘，应持有：<span class=badge>{hold_txt}</span>（上限 {n_hold} 只，按动量排序）</div>
<div class="src">数据源：腾讯行情（实时价/分时，服务端约 3 秒一笔，免费接口有秒级延迟）｜ 日K/均线/动量：本地 CSV（腾讯前复权、新浪美股 qfq），每日 00:00 由任务刷新 ｜ 本页每 60 秒由后台重算重绘一次</div>
{CLOCK_JS}
</body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=int, default=0, help="每隔 N 秒刷新一次，0=只跑一次")
    args = ap.parse_args()
    while True:
        try:
            cfg = load_cfg()
            pool = load_pool(cfg)
            codes = [qt_code(it) for it, _ in pool]
            quotes = {}
            try:
                quotes = realtime(codes)
            except Exception as e:
                print(f"[警告] 实时行情失败：{e}，改用昨日收盘价")
            rows, kfiles, mfiles = [], [], []
            for it, df in pool:
                q = quotes.get(qt_code(it)) or quotes.get(qt_code(it) + ".OQ")
                r = probe(it, df, q or {}, cfg)
                rows.append(r)
                kfiles.append(draw_live_candle(it, df, r))
                mdate, pts = fetch_minute(qt_code(it))
                if pts:
                    mfiles.append(draw_minute(it, mdate, pts, r))
                else:
                    stale = os.path.join(CHART, f"minute_{r['代码']}.png")
                    mfiles.append(f"minute_{r['代码']}.png" if os.path.exists(stale) else "")
            n_hold = cfg["策略"]["持仓数"]
            print(f"\n===== 盘中盯盘 {datetime.now():%H:%M:%S}（预览，非正式信号）=====")
            print(f"{'标的':<8}{'现价':>9}{'距MA20':>9}{'距MA60':>9}{'动量':>8}  状态")
            for r in rows:
                flag = "多头" if r["多头"] else "空头"
                live = "" if r["实时"] else " (取昨收)"
                print(f"{r['名称']:<8}{r['现价']:>9.3f}{r['距MA20']*100:>8.2f}%"
                      f"{r['距MA60']*100:>8.2f}%{r['动量']*100:>7.1f}%  {flag}{live}")
            holds = sorted([r for r in rows if r["多头"]], key=lambda x: x["动量"], reverse=True)[:n_hold]
            print("若现在收盘应持有：" + ("、".join(h["名称"] for h in holds) or "空仓"))
            for r in rows:
                print("  涨跌 %-8s 1日 %7s  1周(本周) %7s  1月(本月) %7s  3月 %7s  6月 %7s  1年 %7s  今年 %7s" % (
                    r["名称"], fmt_pct(r["涨跌"]["1日"]), fmt_pct(r["涨跌"]["1周"]),
                    fmt_pct(r["涨跌"]["1月"]), fmt_pct(r["涨跌"]["3月"]),
                    fmt_pct(r["涨跌"]["6月"]), fmt_pct(r["涨跌"]["1年"]), fmt_pct(r["涨跌"]["今年"])))
            prev = load_prev_signal()
            prev_holds, buys, sells = None, [], []
            if prev:
                pb = [x for x in prev.values() if x.get("趋势")]
                pb.sort(key=lambda x: x.get("动量", 0), reverse=True)
                prev_holds = pb[:n_hold]
                prev_codes = {x["代码"] for x in prev_holds}
                cur_codes = {h["代码"] for h in holds}
                sells = [x for x in prev_holds if x["代码"] not in cur_codes]
                buys = [h for h in holds if h["代码"] not in prev_codes]
                print("调仓（对比上次正式信号）：上次持有 %s ｜ 卖出 %s ｜ 买入 %s" % (
                    "、".join(x["名称"] for x in prev_holds) or "空仓",
                    "、".join(x["名称"] for x in sells) or "无",
                    "、".join(x["名称"] for x in buys) or "无"))
            ts = datetime.now().strftime("%H%M%S")
            render_html(rows, n_hold, kfiles, mfiles, ts, os.path.join(OUT, "盯盘.html"),
                        prev_holds, buys, sells)
            lines = [f"更新时间：{datetime.now():%Y-%m-%d %H:%M:%S}（预览，非正式信号）", ""]
            lines.append("| 标的 | 现价 | 距MA20 | 距MA60 | 60日动量 | 若现在收盘 |")
            lines.append("|---|---|---|---|---|---|")
            for r in rows:
                lines.append(f"| {r['名称']}({r['代码']}) | {r['现价']:.3f} | {r['距MA20']*100:+.2f}% "
                             f"| {r['距MA60']*100:+.2f}% | {r['动量']*100:+.1f}% | {'多头' if r['多头'] else '空头'} |")
            lines.append("")
            lines.append("应持有：" + ("、".join(h["名称"] for h in holds) or "空仓"))
            with open(os.path.join(OUT, "盯盘.txt"), "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
        except Exception as e:
            print(f"[错误] {e}")
        if args.loop <= 0:
            break
        time.sleep(args.loop)


if __name__ == "__main__":
    main()

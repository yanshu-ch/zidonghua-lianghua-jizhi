# -*- coding: utf-8 -*-
"""代码与回测练习：本地网页服务（页面 + 区间查询 + 模拟买卖）。

纯模拟：所有额度与练习记录均为虚拟，不可充值、不可提现，不与真实账户关联。
用法：python 服务.py [端口]
  http://127.0.0.1:8899/           页面
  /api/overview                    汇率/组合/模拟资产/最近记录
  /api/range?symbols=&start=&end=  区间对比
  /api/trade  (POST JSON)          模拟买入/卖出
"""
import datetime
import json
import os
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import 实验室

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import 汇率
import 账本
import 历史库
import 盯盘
import 纸面
import 账号
import 用户库
import 学习

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("JW_PORT", "8899"))
HOST = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("JW_HOST", "127.0.0.1")

# 备案开关：存在这个文件时，整站只返回「备案办理中」页面。
# 备案通过后删掉该文件即可恢复全部功能，不用改代码。
BEIAN_FLAG = os.path.join(BASE, "输出", "_备案中.flag")
BEIAN_PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>代码与回测练习 · 备案办理中</title>
<style>
html,body{height:100%;margin:0}
body{display:flex;align-items:center;justify-content:center;background:#0f1420;
     color:#e6edf3;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
.box{max-width:520px;padding:44px 38px;text-align:center;line-height:1.9}
h1{font-size:21px;font-weight:600;margin:0 0 18px;letter-spacing:.5px}
p{margin:10px 0;color:#9aa7b8;font-size:14.5px}
.tip{margin-top:26px;font-size:13px;color:#6f7c8f}
a{color:#4f8cff;text-decoration:none}
</style></head><body>
<div class="box">
  <h1>代码与回测练习</h1>
  <p>本站正在办理 ICP 备案，暂不对外开放。</p>
  <p>备案通过后会恢复访问。</p>
  <p class="tip">个人学习站点 · 不提供投资建议 · 不涉及经营性内容</p>
  <p class="tip"><a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener">工业和信息化部政务服务平台</a></p>
</div></body></html>"""

# ---- 站点元信息：favicon / robots / meta ----
FAVICON_SVG = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<rect width="64" height="64" rx="14" fill="#0f1420"/>
<path d="M17 44 L32 18 L47 44" fill="none" stroke="#4f8cff" stroke-width="5.5"
 stroke-linecap="round" stroke-linejoin="round"/>
<path d="M23 36 h18" stroke="#4f8cff" stroke-width="5.5" stroke-linecap="round"/>
</svg>"""
ROBOTS_TXT = ("User-agent: *\n"
              "Disallow: /api/\n"
              "Disallow: /页面/\n"
              "Allow: /\n").encode("utf-8")

META_DESC = {
    "/": ("代码与回测练习：个人学习站。用 Python 读公开行情数据、写回测脚本，"
          "看它在历史上的表现，再把过程整理成短课。所有计算在自己的账户里完成，"
          "不涉及真实资金，不提供投资建议。"),
    "/learn": ("市场学堂：从零学回测，把 Python 读数据、写策略、看结果的过程"
               "拆成能跟着做完的短课。"),
    "/trade": ("回测练习台：选标的、设区间、跑一次回测，看收益曲线与最大回撤。"
               "免费试用，不需要真实账户。"),
    "/login": "登录代码与回测练习，继续你的回测练习。",
}


def _title_of(html):
    i = html.find("<title>")
    j = html.find("</title>", i + 7) if i >= 0 else -1
    return html[i + 7:j].strip() if (i >= 0 and j > i) else "代码与回测练习"


def with_head(html, path="/"):
    """给页面 <head> 补 description / og / favicon。"""
    desc = META_DESC.get(path, META_DESC["/"])
    title = _title_of(html)
    head = ('<link rel="icon" type="image/svg+xml" href="/favicon.svg">'
            '<meta name="theme-color" content="#0f1420">'
            '<meta name="description" content="%s">'
            '<meta property="og:type" content="website">'
            '<meta property="og:site_name" content="代码与回测练习">'
            '<meta property="og:title" content="%s">'
            '<meta property="og:description" content="%s">' % (desc, title, desc))
    if "</head>" in html:
        html = html.replace("</head>", head + "</head>", 1)
    # 全站页脚：支持入口（站内不提钱，只给 star 与邮箱）
    support = ('<div class="support" style="max-width:980px;margin:22px auto 30px;padding:14px 18px;'
               'color:#94a3b8;font-size:13px;line-height:1.9;border-top:1px solid #1f2733">'
               '如果这些笔记对你有用，欢迎到 '
               '<a href="https://github.com/yanshu-ch/jianwei-reconcile" target="_blank" '
               'rel="noopener" style="color:#7aa2f7;text-decoration:none">GitHub 点个 star</a>，'
               '或者发邮件告诉我一声：'
               '<b style="color:#e5e7eb">ljq121016@qq.com</b>（本站不收费，也不接任何付费委托）</div>')
    if "</body>" in html and "GitHub 点个 star" not in html:
        html = html.replace("</body>", support + "</body>", 1)
    return html

PAGE = r"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><title>回测练习台</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{box-sizing:border-box}
html{-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale}
body{margin:0;color:#e8ecf1;
 background:radial-gradient(1200px 620px at 18% -12%,#151b25 0%,#0a0c10 55%,#090b0f 100%) fixed;
 font:16px/1.6 -apple-system,BlinkMacSystemFont,"SF Pro Display","SF Pro Text","PingFang SC","Helvetica Neue","Microsoft YaHei",sans-serif}
header{position:sticky;top:0;z-index:20;padding:18px 34px;
 background:rgba(12,15,20,.72);backdrop-filter:saturate(180%) blur(20px);-webkit-backdrop-filter:saturate(180%) blur(20px);
 border-bottom:1px solid rgba(255,255,255,.06)}
.topline{display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.topline .me{margin-left:auto}
.meta{display:flex;align-items:baseline;gap:18px;flex-wrap:wrap;margin-top:7px;color:#8b95a5;font-size:12.5px}
.meta .fx{font-size:13px}
.brand{font-size:26px;font-weight:700;letter-spacing:.2px;color:#f8fafc}
.brand span{font-size:13px;color:#8b95a5;font-weight:500;margin-left:6px}
.guestbar{background:#13233a;border-bottom:1px solid #1f3a5c;color:#bcd3f5;font-size:12.5px;padding:8px 18px;text-align:center}
.guestbar a{color:#7aa2ff;margin-left:8px;text-decoration:none}
.qq{margin-left:14px;color:#94a3b8;font-size:12.5px;white-space:nowrap}
.qq b{color:#7aa2ff;cursor:pointer;font-variant-numeric:tabular-nums}
.qq b:hover{text-decoration:underline}
.clock{margin-left:16px;color:#94a3b8;font-size:12.5px;white-space:nowrap}
.clock b{color:#e5e7eb;font-variant-numeric:tabular-nums}
.fx{color:#8b95a5;font-size:14px}
.fx b{color:#4da3ff;font-weight:600}
main{max-width:1240px;margin:0 auto;padding:30px 30px 70px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:18px;margin-bottom:24px}
.card{background:linear-gradient(180deg,#161a21,#11151b);border:1px solid rgba(255,255,255,.07);border-radius:20px;
 padding:24px 26px;box-shadow:0 12px 34px rgba(0,0,0,.38)}
.card .k{font-size:13.5px;color:#8b95a5;letter-spacing:.2px}
.card .v{font-size:32px;font-weight:700;color:#f8fafc;margin-top:6px;letter-spacing:-.6px;font-variant-numeric:tabular-nums}
.card .s{font-size:13.5px;color:#8b95a5;margin-top:6px}
.ccys{display:flex;gap:14px;flex-wrap:wrap;font-size:12.5px;color:#8b95a5;margin-top:8px}
.ccys b{color:#e8ecf1;font-weight:600}
.panel{background:linear-gradient(180deg,#151920,#111419);border:1px solid rgba(255,255,255,.07);border-radius:20px;
 padding:26px 28px;margin-bottom:24px;box-shadow:0 12px 34px rgba(0,0,0,.32)}
.panel h2{margin:0 0 20px;font-size:19px;font-weight:600;color:#f8fafc;letter-spacing:.2px}
.muted{color:#8b95a5;font-weight:400;font-size:13px;margin-left:8px}
.panel h2.quote-head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.quote-head .muted{margin-left:0}
.quote-refresh{margin-left:auto;font-size:12.5px;color:#8b95a5;font-weight:400;line-height:1.6}
.quote-refresh b{color:#cbd5e1;font-weight:600}
.controls{display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.syms{display:flex;gap:16px;flex-wrap:wrap}
.syms label{display:inline-flex;align-items:center;gap:6px;font-size:15px;cursor:pointer;color:#cbd5e1}
input[type=date],input[type=number],input[type=text],select{border:1px solid rgba(255,255,255,.12);border-radius:12px;
 padding:10px 12px;font-size:15px;background:#0b0e14;color:#e8ecf1;color-scheme:dark;min-height:40px}
input:focus,select:focus{outline:none;border-color:#0a84ff;box-shadow:0 0 0 3px rgba(10,132,255,.25)}
button{border:0;border-radius:12px;padding:11px 22px;font-size:15px;font-weight:600;background:#0a84ff;color:#fff;cursor:pointer;transition:.15s}
button:hover{background:#379dff}
button:active{transform:scale(.98)}
img#chart{width:100%;border-radius:16px;background:#0b0e14;display:block}
#simImg{width:100%;border-radius:14px;display:block;margin-top:16px;background:#0b0e14}
.simplain{background:#11151d;border:1px solid #1f2733;border-radius:14px;padding:14px 18px;font-size:15px;line-height:1.75;color:#cbd5e1;margin-top:14px}
.simplain b{color:#f8fafc}
.simhelp{margin-top:14px;font-size:13.5px;color:#94a3b8}
.simhelp summary{cursor:pointer;color:#7fd1f7;padding:6px 0}
.simhelp p{margin:6px 0;line-height:1.7}
.chartwrap{position:relative;width:100%;margin-top:14px}
#simSvg{width:100%;height:auto;display:block;background:#0b0e14;border-radius:14px}
.tip{position:absolute;pointer-events:none;background:rgba(17,21,29,.97);border:1px solid #27303d;border-radius:10px;padding:8px 11px;font-size:12.5px;line-height:1.6;color:#cbd5e1;white-space:nowrap;transform:translate(-50%,-108%);box-shadow:0 10px 24px rgba(0,0,0,.45);z-index:5}
.tip b{color:#f8fafc;font-weight:600}
.simgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-top:14px}
.lab{display:grid;grid-template-columns:300px minmax(0,1fr);gap:22px;margin-top:14px}
@media(max-width:900px){.lab{grid-template-columns:1fr}}
@media(max-width:760px){
  main{padding:14px 12px 40px}
  .panel{padding:18px 14px;border-radius:16px}
  header{padding:10px 12px}
  .topline{gap:8px 12px}
  .meta{gap:8px 14px;margin-top:4px}
  .muted,.labtips{font-size:12.5px}
  .tablewrap{overflow-x:auto;-webkit-overflow-scrolling:touch;border-radius:10px}
  .tablewrap table{min-width:560px}
  #quoteTable{min-width:620px}
  .cards{grid-template-columns:1fr}
  .simgrid{grid-template-columns:repeat(2,1fr)}
  input,select,button{font-size:16px}      /* iOS/鸿蒙不缩放 */
  input[type=range]{height:28px}
  .taball{flex-wrap:wrap}
  .chartwrap svg{height:auto}
  header .fx{order:20;width:100%;font-size:12px;line-height:1.5}
  header .clock{font-size:12px}
  header .qq{font-size:12px}
  header .me{margin-left:auto}
  header .brand{font-size:17px}
  header .brand span{font-size:11px}
  #quoteTable{min-width:0;width:100%}
  #quoteTable th:nth-child(3),#quoteTable td:nth-child(3),
  #quoteTable th:nth-child(5),#quoteTable td:nth-child(5),
  #quoteTable th:nth-child(6),#quoteTable td:nth-child(6),
  #quoteTable th:nth-child(7),#quoteTable td:nth-child(7){display:none}
  #quoteTable th,#quoteTable td{font-size:13px;padding:9px 6px}
  #quoteTable th:nth-child(8),#quoteTable td:nth-child(8){display:none}
  #tradeTable{min-width:0;width:100%}
  #tradeTable th:nth-child(5),#tradeTable td:nth-child(5),
  #tradeTable th:nth-child(6),#tradeTable td:nth-child(6),
  #tradeTable th:nth-child(7),#tradeTable td:nth-child(7),
  #tradeTable th:nth-child(8),#tradeTable td:nth-child(8){display:none}
  #tradeTable th,#tradeTable td{font-size:12.5px;padding:8px 5px}
  #labTrades th:nth-child(4),#labTrades td:nth-child(4),
  #labTrades th:nth-child(5),#labTrades td:nth-child(5){display:none}
  #cmpTable th:nth-child(3),#cmpTable td:nth-child(3),
  #cmpTable th:nth-child(5),#cmpTable td:nth-child(5),
  #cmpTable th:nth-child(6),#cmpTable td:nth-child(6),
  #cmpTable th:nth-child(7),#cmpTable td:nth-child(7){display:none}
}
#collapseBar{display:none;flex-wrap:wrap;gap:8px;margin:0 0 12px}
#collapseBar button{background:#11151d;border:1px solid #27303d;color:#94a3b8;border-radius:10px;
 font-size:12.5px;padding:7px 11px}
@media(max-width:760px){#collapseBar{display:block;margin:0 0 12px}}
.collapsed{display:none}
.labctl{background:#11151d;border:1px solid #1f2733;border-radius:16px;padding:16px 18px}
.labctl label{display:block;font-size:13px;color:#94a3b8;margin:12px 0 0}
.labctl label b{color:#e5e7eb;float:right;font-weight:600}
.labctl input[type=range]{width:100%;accent-color:#0a84ff;margin-top:6px}
.labctl select,.labctl input[type=date]{width:100%;margin-top:6px;background:#0d1219;color:#e5e7eb;border:1px solid #1f2733;border-radius:10px;padding:8px 10px;font-size:14px}
.labload[hidden]{display:none}
.elapsed{font-variant-numeric:tabular-nums;color:#7aa2ff;margin-left:6px}
.labload{display:flex;align-items:center;gap:10px;background:#11151d;border:1px solid #1f2733;border-radius:12px;padding:10px 14px;color:#93a3b8;font-size:14px;margin-bottom:12px}
.spin{width:14px;height:14px;border-radius:50%;border:2px solid #2a3444;border-top-color:#0a84ff;display:inline-block;animation:sp .8s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
.ghost{background:#1a2331 !important;color:#cbd5e1 !important}
#labTrades td,#labTrades th{font-size:13px}
.labtips{font-size:12px;color:#6b7686;margin-top:10px;line-height:1.6}

.simcard{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.06);border-radius:14px;padding:12px 14px}
.simcard .k{font-size:13px;color:#94a3b8}
.simcard .v{font-size:19px;font-weight:700;margin-top:5px}
.tablewrap{overflow:auto}
table{border-collapse:separate;border-spacing:0;width:100%;font-size:15px;font-variant-numeric:tabular-nums}
th,td{padding:14px 12px;border-bottom:1px solid rgba(255,255,255,.05);text-align:right;white-space:nowrap}
#tradeTable td,#tradeTable th{font-size:14px}
#tradeTable td:last-child,#tradeTable th:last-child{white-space:normal;text-align:left;min-width:300px;line-height:1.45}
#tradeTable td:nth-child(2),#tradeTable th:nth-child(2){text-align:left}
th:first-child,td:first-child{text-align:left}
th{color:#8b95a5;font-weight:600;font-size:13px;background:transparent}
tbody tr{transition:background .12s}
tbody tr:hover{background:rgba(255,255,255,.035)}
.up{color:#ff6b6b}.down{color:#30d158}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:16px;align-items:end}
.grid label{font-size:13px;color:#8b95a5;display:flex;flex-direction:column;gap:7px}
.msg{margin-top:14px;font-size:14px}
.msg.ok{color:#30d158}.msg.err{color:#ff6b6b}
.tabs{display:inline-flex;gap:6px;margin-bottom:18px;flex-wrap:wrap;background:rgba(255,255,255,.05);padding:5px;border-radius:14px}
.tab{background:transparent;color:#a8b3c2;border:0;border-radius:10px;padding:9px 20px;font-size:15px;font-weight:500;cursor:pointer}
.tab.active{background:#0a84ff;color:#fff}
.pane{margin-top:2px}
.pane[hidden]{display:none}
.preview{grid-column:1/-1;font-size:14px;color:#9cc4ff;background:rgba(10,132,255,.1);border:1px solid rgba(10,132,255,.28);border-radius:14px;padding:12px 14px;margin-top:6px}
.preview b{color:#cfe4ff}
.sellable{grid-column:1/-1;font-size:14px;color:#a8b3c2;background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.07);border-radius:14px;padding:12px 14px;margin-top:6px;display:flex;gap:18px;flex-wrap:wrap}
.sellable b{color:#f8fafc;font-variant-numeric:tabular-nums}
.sellable .zeroq{opacity:.55}
.me{display:flex;align-items:center;gap:10px;font-size:13.5px;color:#a8b3c2}
.me .who{color:#e5e7eb}
.me .pro{background:linear-gradient(135deg,#2b6cb0,#0a84ff);color:#fff;border-radius:999px;padding:3px 10px;font-size:12px}
.me .free{background:#1c2530;color:#94a3b8;border-radius:999px;padding:3px 10px;font-size:12px}
.me button{background:none;border:1px solid #27303d;color:#94a3b8;border-radius:9px;padding:5px 10px;font-size:12.5px;cursor:pointer}
.topnav{display:flex;align-items:center;gap:3px;margin-left:8px}
.topnav a{color:#8b95a5;text-decoration:none;font-size:12.5px;padding:6px 10px;border-radius:8px;white-space:nowrap}
.topnav a:hover{color:#e5e7eb;background:#141a24}
.topnav a.on{color:#f8fafc;background:#1b2330}
@media(max-width:760px){.topnav{order:9;width:100%;margin-left:0;overflow:auto}}
.plans{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px;margin-top:6px}
.plan{border:1px solid #1f2733;border-radius:16px;padding:18px 20px;background:#0e1219}
.plan.hot{border-color:#2b6cb0;box-shadow:0 0 0 1px #2b6cb0 inset}
.plan h3{margin:0 0 6px;font-size:16px;color:#f8fafc}
.plan .p{font-size:28px;font-weight:700;color:#f8fafc;margin:6px 0}
.plan .p small{font-size:13px;color:#8b95a5;font-weight:500}
.plan ul{margin:10px 0 0;padding-left:18px;color:#a8b3c2;font-size:13.5px;line-height:1.9}

footer{color:#94a3b8;font-size:13px;padding:18px 0 34px}
.aboutbox{max-width:980px;margin:0 auto;line-height:1.85;border-top:1px solid #1f2733;padding-top:16px}
.support{max-width:980px;margin:22px auto 30px;padding:14px 18px;color:#94a3b8;font-size:13px;line-height:1.9;border-top:1px solid #1f2733}
.support a{color:#7aa2f7;text-decoration:none}
.support b{color:#e5e7eb;font-weight:600}
.aboutbox b{color:#e5e7eb}
.qqf{color:#7aa2ff;cursor:pointer}
.qqf:hover{text-decoration:underline}
</style></head><body>
<div id="guestBar" class="guestbar" hidden>浏览模式：行情与策略回测公开，登录后可记账、看自己的持仓和纸面账户。<a href="/login?next=/trade">登录 / 注册</a></div>
<header>
  <div class="topline">
    <div class="brand">代码与回测 <span>回测练习台</span></div>
    <nav class="topnav">
      <a href="/">首页</a><a href="/learn">市场学堂</a><a href="/trade" class="on">练习台</a>
    </nav>
    <div class="me" id="meChip"></div>
  </div>
  <div class="meta">
    <div class="clock">现在 <b id="liveNow">-------------------- --:--:--</b></div>
    <div class="qq">QQ 通知群 <b id="qqNum" title="点击复制群号">1098590633</b></div>
    <div class="fx" id="fxline">汇率加载中…</div>
  </div>
</header>
<div id="collapseBar">
  <button type="button" data-target="secRange" data-label="区间对比">展开 区间对比</button>
  <button type="button" data-target="secTrades" data-label="最近记录">展开 最近记录</button>
</div>
<main>
  <section class="cards" id="cards"></section>

  <section class="panel">
    <h2 class="quote-head">今日行情 <span class="muted" id="quoteMeta"></span><span class="quote-refresh">每 60 秒自动刷新 · 下次 <b id="quoteNextClock">--:--:--</b>（<b id="quoteCountdown">60</b>s）</span></h2>
    <div class="tablewrap"><table id="quoteTable">
      <thead><tr><th>标的</th><th>现价(u)</th><th>原币</th><th>涨跌</th><th>今开</th><th>最高</th><th>最低</th><th>行情时间</th></tr></thead>
      <tbody></tbody>
    </table></div>
  </section>

  <section class="panel" id="secRangeQ">
    <h2>区间查询</h2>
    <div class="controls"><div class="syms" id="syms"></div></div>
    <div class="controls" style="margin-top:12px">
      <button type="button" id="btnReqSym">申请添加标的</button>
      <span id="reqSymMsg" class="muted"></span>
    </div>
    <div class="controls" style="margin-top:16px">
      <label>开始 <input type="date" id="start"></label>
      <label>结束 <input type="date" id="end"></label>
      <button id="btnQuery">查询</button>
    </div>
  </section>

  <section class="panel" id="secRange">
    <h2>区间对比</h2>
    <div class="tablewrap"><table id="rangeTable">
      <thead><tr><th>标的</th><th>期初</th><th>期末</th><th>区间涨跌</th><th>最高</th><th>最低</th><th>天数</th></tr></thead>
      <tbody></tbody>
    </table></div>
  </section>

  <section class="panel" id="secSim">
    <h2>历史情景重放 <span class="muted">历史重放 · 不是预测</span></h2>
    <div class="row" style="align-items:center">
      <label style="display:flex;align-items:center;gap:10px;margin:0">
        <span class="muted">模拟天数</span>
        <select id="simMonths" style="width:150px">
          <option value="3" selected>3 个月</option>
          <option value="6">6 个月</option>
          <option value="12">12 个月</option>
        </select>
      </label>
      <label style="display:flex;align-items:center;gap:10px;margin:0">
        <span class="muted">调仓间隔</span>
        <select id="simRebal" style="width:190px">
          <option value="20" selected>每 20 个交易日</option>
          <option value="40">每 40 个交易日</option>
          <option value="60">每 60 个交易日</option>
        </select>
      </label>
      <button id="btnSim" type="button" style="max-width:220px">开始模拟</button>
      <span class="muted" id="simMsg">按当前模拟资产起投 · 用 400 段历史重演</span>
    </div>
    <div id="simOut" hidden>
      <div id="simPlain" class="simplain"></div>
      <div id="simWrap" class="chartwrap">
        <svg id="simSvg" viewBox="0 0 1000 380"></svg>
        <div id="simTip" class="tip" hidden></div>
      </div>
      <div class="simgrid" id="simStats"></div>
      <details class="simhelp">
        <summary>这些数字怎么算的？</summary>
        <p>用当前模拟资产当本金，在 2022 年以来的历史上随机抽 400 段同样长度的行情，按同一套规则重跑一遍，看结果分布。</p>
        <p><b>一般情况</b>＝400 条路径里排正中间的那条（一半比它好、一半比它差）；<b>悲观</b>＝最差的那 5%；<b>乐观</b>＝最好的那 5%；<b>一半的情况</b>＝中间 50% 落在的区间。</p>
        <p>这是“历史上发生过的类似行情”，不是对未来的预测；过去赚钱不代表以后赚钱。</p>
      </details>
    </div>
  </section>

  <section class="panel" id="labPanel">
    <h2>策略实验室 <span class="muted">改参数立刻回测 · 只读本地行情</span></h2>
    <div class="lab">
      <div class="labctl">
        <label>市场<select id="labMarket"><option value="A股">A股 ETF</option><option value="港股">港股</option><option value="美股">美股</option></select></label>
        <label>短均线 <b id="labShortV">20</b><input type="range" id="labShort" min="5" max="60" step="1" value="20"></label>
        <label>长均线 <b id="labLongV">60</b><input type="range" id="labLong" min="20" max="250" step="5" value="60"></label>
        <label>动量窗口 <b id="labMomV">60</b><input type="range" id="labMom" min="20" max="250" step="5" value="60"></label>
        <label>持仓只数 <b id="labTopV">2</b><input type="range" id="labTop" min="1" max="4" step="1" value="2"></label>
        <label>调仓间隔 <b id="labRebalV">20</b><input type="range" id="labRebal" min="1" max="120" step="1" value="20"></label>
        <label>费用<select id="labFee"><option value="最低5元">最低 5 元</option><option value="万一免五">万一免五</option></select></label>
        <label>起始日期<input type="date" id="labStart" value="2019-01-01"></label>
        <div class="row" style="margin-top:14px">
          <button id="btnLabRun" type="button" style="max-width:170px">开始回测</button>
          <button id="btnLabReset" type="button" class="ghost" style="max-width:110px">重置</button>
          <button id="btnLabCopy" type="button" class="ghost" style="max-width:130px">复制结果</button>
        </div>
        <div class="labtips">默认：20/60 · 持仓 2 只 · 每 20 个交易日调仓 · 佣金最低 5 元。<br>回测用「前一日收盘出信号、当日开盘成交」，避免未来函数。</div>
      </div>
      <div class="labbody">
        <div id="labLoading" class="labload" hidden><span class="spin"></span> 回测中… 正在读本地行情、逐日撮合 <span id="labElapsed" class="elapsed"></span></div>
        <div class="muted" id="labMsg">点「开始回测」看结果</div>
        <div class="simgrid" id="labStats"></div>
        <div id="labWrap" class="chartwrap" style="display:none">
          <svg id="labSvg" viewBox="0 0 1000 340"></svg>
          <div id="labTip" class="tip" hidden></div>
        </div>
        <div class="row" style="margin-top:10px" id="labMoreWrap" hidden>
          <button id="btnLabMore" type="button" class="ghost" style="max-width:230px">展开全部成交</button>
        </div>
        <div class="tablewrap" id="labTableWrap" style="margin-top:10px;display:none">
          <table id="labTrades">
            <thead><tr><th>日期</th><th>动作</th><th>标的</th><th>价格</th><th>数量</th><th>金额</th><th>盈亏</th></tr></thead>
            <tbody></tbody>
          </table>
        </div>

        <div style="margin-top:20px;border-top:1px solid #1f2733;padding-top:16px">
          <div class="row" style="align-items:center;gap:10px;flex-wrap:wrap">
            <button id="btnLabCompare" type="button" class="ghost" style="max-width:220px">跑 5 组预设对比</button>
            <button id="btnLabAddCmp" type="button" class="ghost" style="max-width:240px">把当前参数加入对比</button>
            <button id="btnLabExport" type="button" class="ghost" style="max-width:150px">导出 CSV</button>
            <span class="muted" id="cmpMsg"></span>
          </div>
          <div class="tablewrap" id="cmpWrap" style="margin-top:12px;display:none">
            <table id="cmpTable">
              <thead><tr><th>方案</th><th>区间涨跌</th><th>年化</th><th>最大回撤</th><th>夏普</th><th>成交</th><th>买入持有</th><th>超额</th></tr></thead>
              <tbody></tbody>
            </table>
          </div>
          <div class="labtips" style="margin-top:8px">对比结果只存在当前页面，点「导出 CSV」会下载一个 Excel 可直接打开的文件（带 BOM，中文不乱码）。</div>
        </div>
      </div>
    </div>
  </section>

  <section class="panel" id="secPaper">
    <h2>纸面跟踪 <span class="muted">只记账，不真下单 · 每日 03:00 自动推进</span></h2>
    <div class="simgrid" id="paperStats"></div>
    <div id="paperWrap" class="chartwrap" style="margin-top:16px;display:none">
      <svg id="paperSvg" viewBox="0 0 1000 300"></svg>
      <div id="paperTip" class="tip" hidden></div>
    </div>
    <div id="paperEmpty" class="muted" style="margin-top:10px;display:none">净值点还不够：等下一个交易日自动推进后，这里会出现纸面账户的净值曲线。</div>
    <div class="row" style="align-items:center;margin-top:14px">
      <button id="btnPaperStep" type="button" style="max-width:200px">立即推进一步</button>
      <button id="btnPaperInit" type="button" style="max-width:240px;display:none">创建纸面账户（1000u）</button>
      <span class="muted" id="paperMsg"></span>
    </div>
    <div class="tablewrap" style="margin-top:12px"><table id="paperTable">
      <thead><tr><th>日期</th><th>动作</th><th>标的</th><th>价格</th><th>数量</th><th>金额u</th><th>费用</th><th>备注</th></tr></thead>
      <tbody></tbody>
    </table></div>
  </section>

  <section class="panel" id="secCash">
    <h2>模拟练习 <span class="muted">虚拟币种钱包 · 不可充值/提现</span></h2>
    <div class="tablewrap" style="margin-bottom:10px"><table id="walletTable">
      <thead><tr><th>币种</th><th>余额</th><th>≈u</th><th>参考汇率</th></tr></thead>
      <tbody></tbody>
    </table></div>
    <div id="walletNote" class="muted" style="margin:-2px 0 12px">虚拟币种钱包：u 是计价基准（1u=1CNY）；买入从标的币种扣款，卖出回标的币种；兑换以 u 为源或目标，不直接外币互转。</div>
    <div class="tabs">
      <button type="button" class="tab active" data-pane="paneIn">① 模拟买入</button>
      <button type="button" class="tab" data-pane="paneOut">② 模拟卖出</button>
      <button type="button" class="tab" data-pane="paneFx">③ 兑换币种</button>
    </div>

    <form id="inForm" class="grid pane" data-pane="paneIn">
      <label>标的<select id="inSym"></select></label>
      <label>金额 u<input id="inAmt" type="number" step="0.01" min="0" value="100"></label>
      <label>备注<input id="inNote" type="text" placeholder="可选"></label>
      <div id="inCcyHint" class="ccys" style="grid-column:1/-1"></div>
      <button type="submit" id="btnIn">模拟买入</button>
      <div class="preview">所有金额均为虚拟 u，不涉及真实账户；成交价取最近交易日收盘价。</div>
    </form>

    <form id="outForm" class="grid pane" data-pane="paneOut" hidden>
      <label>标的<select id="outSym"></select></label>
      <label>数量<input id="outQty" type="number" step="0.0001" min="0" value="0"></label>
      <label>备注<input id="outNote" type="text" placeholder="可选"></label>
      <div id="outCcyHint" class="ccys" style="grid-column:1/-1"></div>
      <button type="submit" id="btnOut">模拟卖出</button>
      <div id="sellable" class="sellable"></div>
    </form>

    <form id="fxForm" class="grid pane" data-pane="paneFx" hidden>
      <label>从<select id="fxFrom"><option value="CNY">u</option><option value="USD">USD</option><option value="HKD">HKD</option></select></label>
      <label>到<select id="fxTo"><option value="USD">USD</option><option value="HKD">HKD</option></select></label>
      <label><span class="lbl">金额（<span id="fxAmtCcy">u</span>）</span><input id="fxAmt" type="number" step="0.01" min="0" value="1000"></label>
      <div id="fxPreview" class="preview"></div>
      <button type="submit" id="btnFx" style="justify-self:start;min-width:160px">兑换</button>
    </form>

    <form id="depositForm" class="grid" hidden style="margin-top:12px;border-top:1px dashed #2a3444;padding-top:10px">
      <label>模拟入金额 u<input id="depAmt" type="number" step="0.01" min="0" value="10000"></label>
      <button type="submit" id="btnDeposit">模拟入金</button>
      <div class="preview">开发者专用：只增加虚拟 u，不涉及真实账户，不可充值/提现。</div>
    </form>
    <div id="msg" class="msg"></div>
  </section>

  <section class="panel" id="secTrades">
    <h2>最近记录</h2>
    <div class="tablewrap"><table id="tradeTable">
      <thead><tr><th>日期</th><th>动作</th><th>标的</th><th>金额u</th><th>原币</th><th>价格</th><th>数量</th><th>汇率</th><th>备注</th></tr></thead>
      <tbody></tbody>
    </table></div>
  </section>
</main>
<footer id="about">
  <div class="aboutbox">
    <div><b>关于本站</b>：个人量化学习与模拟记录工具，用来记录和验证自己的策略。</div>
    <div>所有额度与练习记录均为虚拟，不可充值、不可提现，不与真实账户关联。</div>
    <div>数据源：A股/ETF、港股腾讯行情（前复权）· 美股 Nasdaq 历史日线 · 汇率腾讯外汇 · 日K 本地 SQLite · 实时价约 3 秒一笔（免费公开接口，非交易所授权行情，仅供学习）。</div>
    <div>策略、参数、回测结果公开可复算；<b>练习记录仅本人可见</b>。历史回测不代表未来表现。</div>
    <div><b>本站不构成投资建议，不荐股、不带单、不代客理财、不承诺任何回报。</b></div>
    <div>交流群：<b class="qqf" id="qqNum2" title="点击复制群号">1098590633</b></div>
    <div class="support">如果这些笔记对你有用，欢迎到 <a href="https://github.com/yanshu-ch/jianwei-reconcile" target="_blank" rel="noopener">GitHub 点个 star</a>，或者发邮件告诉我一声：<b>ljq121016@qq.com</b>（本站不收费，也不接任何付费委托）</div>
  </div>
</footer>
<script>
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

function tickClock(){
  const el = document.getElementById('liveNow');
  if(!el) return;
  const d = new Date(), p = n => String(n).padStart(2,'0');
  el.textContent = d.getFullYear() + '-' + p(d.getMonth()+1) + '-' + p(d.getDate())
                + ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
}
setInterval(tickClock, 1000);
tickClock();

function copyQQ(){
  const el = document.getElementById('qqNum');
  if(!el) return;
  const txt = el.textContent.trim();
  const done = () => {
    window.__qqCopied = txt;
    const old = el.textContent;
    el.textContent = '已复制 ' + txt;
    setTimeout(()=>{ el.textContent = old; }, 1200);
  };
  const fallback = () => {
    const ta = document.createElement('textarea');
    ta.value = txt; document.body.appendChild(ta); ta.select();
    try{ document.execCommand('copy'); }catch(e){}
    document.body.removeChild(ta);
    done();
  };
  if(navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(txt).then(done).catch(fallback);
  } else {
    fallback();
  }
}
const qqEl = document.getElementById('qqNum');
if(qqEl) qqEl.onclick = copyQQ;
const qqEl2 = document.getElementById('qqNum2');
if(qqEl2) qqEl2.onclick = () => { qqEl2.textContent = '已复制 1098590633'; setTimeout(()=>{ qqEl2.textContent='1098590633'; }, 1200); if(navigator.clipboard) navigator.clipboard.writeText('1098590633').catch(()=>{}); };
const INIT_HASH = location.hash;
const INIT_SIM = location.search.includes('sim=1');
const SIM_HOVER = Number(new URLSearchParams(location.search).get('hover') ?? -1);
const q = (u,o) => fetch(u,o).then(r => r.json());
const n2 = v => (v==null||isNaN(v)) ? '-' : Number(v).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
const pct = v => (v==null||isNaN(v)) ? '-' : (v*100).toFixed(2)+'%';
let FX = {USD:6.6645, HKD:0.8499, CNY:1};
let SYM = [];

async function loadMe(){
  try{
    const me = await q('/api/auth/me');
    if(!me || !me.email) return;
    $('#meChip').innerHTML = `<span class="who">${esc(me.email)}</span><span class="${me.is_pro?'pro':'free'}">${esc(me.plan_name)}${me.plan_expire?' · 至 '+esc(me.plan_expire.slice(0,10)):''}</span><button onclick="logout()">退出</button>`;
    const pn = $('#planNow'); if(pn) pn.textContent = me.is_pro ? '当前：Pro' : '当前：免费版';
    const dep = $('#depositForm'); if(dep) dep.hidden = !me.is_dev;
  }catch(e){}
}
async function logout(){ await fetch('/api/auth/logout',{method:'POST'}); location.href='/'; }

async function loadFxline(ov){
  FX = ov.fx.rates;
  $('#fxline').innerHTML = `1u = ¥1 · <b>1 USD = ${Number(FX.USD).toFixed(4)}u</b> · <b>1 HKD = ${Number(FX.HKD).toFixed(4)}u</b> · 汇率时间 ${ov.fx.time||'-'} · 数据截至 ${ov.latest_date||'-'}`;
}

async function loadCards(ov){
  const v = ov.valuation;
  const acts = (ov.summary && ov.summary.rows || []).map(r=>`${r.action} ${n2(r.total_u)}u`).join(' · ') || '无流水';
  const pos = (v.positions||[]).map(p=>`${p.name} ${p.qty.toFixed(4)} 份 = ${n2(p.value_u)}u`).join(' · ') || '无持仓';
  const ccys = v.cash_ccy || [];
  const walletRows = ccys.map(x=>{
    const lbl = x.currency === 'CNY' ? 'u' : x.currency;
    const rate = x.currency === 'CNY' ? '基准（1u=1CNY）' : `1 ${lbl} = ${n2(x.rate)}u`;
    return `<tr><td>${lbl}</td><td><b>${n2(x.amount)}</b></td><td>${n2(x.value_u)}u</td><td>${rate}</td></tr>`;
  }).join('');
  const wt = $('#walletTable tbody'); if(wt) wt.innerHTML = walletRows || '<tr><td colspan="4">暂无钱包</td></tr>';
  window.__WALLET__ = {};
  ccys.forEach(x => { window.__WALLET__[x.currency] = x; });
  const ccLine = `<div class="ccys"><span style="color:#6b7686">虚拟币种钱包：不可充值 / 不可提现</span></div>`;
  $('#cards').innerHTML = `
    <div class="card"><div class="k">总资产（u）</div><div class="v">${n2(v.total_u)} u</div><div class="s">≈ $${n2(v.total_u/FX.USD)} / HK$${n2(v.total_u/FX.HKD)}</div></div>
    <div class="card"><div class="k">现金（u）</div><div class="v">${n2(v.cash_total_u)} u</div>${ccLine}<div class="s">${acts}</div></div>
    <div class="card"><div class="k">持仓市值（u）</div><div class="v">${n2(v.pos_total_u)} u</div><div class="s">${pos}</div></div>`;
  window.__CASH_TOTAL__ = Number(v.cash_total_u)||0;
  renderSellable(ov.sellable || []);
  updateCcyHints();
  updateFxPreview();
}

function renderSellable(list){
  const el = $('#sellable'); if(!el) return;
  const items = (list||[]).map(x=>{
    const qty = Number(x.qty||0);
    return `<span class="${qty>0?'':'zeroq'}">${x.name}（${x.symbol}）<b>${qty.toFixed(4)}</b> 份</span>`;
  }).join('');
  el.innerHTML = `<span>当前可卖：</span>` + (items || '<span>无标的</span>');
}

const SR_LABEL = {pending:'审核中', approved:'已通过', done:'已入池', rejected:'未通过', failed:'抓取失败'};
async function requestSymbol(){
  const code = (prompt('输入 6 位 A 股代码，例如 600519') || '').trim();
  if(!code) return;
  const name = (prompt('这只标的叫什么？（可留空，我来查）') || '').trim();
  const reason = (prompt('一句话说明为什么想练它？（可留空）') || '').trim();
  const msg = $('#reqSymMsg');
  msg.textContent = '提交中…';
  try{
    const r = await fetch('/api/request-symbol', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({symbol:code, name, reason})});
    const d = await r.json();
    if(!r.ok || d.error){ msg.textContent = d.error || '提交失败'; return; }
    msg.textContent = `${d.symbol} 已提交（编号 #${d.id}），审核通过后当天入池`;
  }catch(e){ msg.textContent = '网络错误，稍后再试'; }
}
async function loadMyRequests(){
  try{
    const r = await fetch('/api/request-symbol/mine');
    if(!r.ok) return;
    const d = await r.json();
    const rows = (d.rows || []).slice(0,3);
    if(!rows.length) return;
    $('#reqSymMsg').innerHTML = '我的申请：' + rows.map(x =>
      `${x.symbol} ${SR_LABEL[x.status] || x.status}`).join(' · ');
  }catch(e){}
}
function renderSyms(syms){
  $('#syms').innerHTML = syms.map((s,i)=>`<label><input type="checkbox" value="${s.symbol}" ${i<2?'checked':''}>${s.name} ${s.symbol}</label>`).join('');  const opts = syms.map(s=>`<option value="${s.symbol}">${s.name}（${s.symbol}）</option>`).join('');
  $('#inSym').innerHTML = opts;
  $('#outSym').innerHTML = opts;
  const inSel = $('#inSym'), outSel = $('#outSym');
  if(inSel) inSel.onchange = updateCcyHints;
  if(outSel) outSel.onchange = updateCcyHints;
  updateCcyHints();
}

function ccyOf(symbol){
  const s = (SYM || []).find(x => x.symbol === symbol);
  if(!s) return 'CNY';
  return s.market === '美股' ? 'USD' : (s.market === '港股' ? 'HKD' : 'CNY');
}

function updateCcyHints(){
  const w = window.__WALLET__ || {};
  const inSel = $('#inSym'), outSel = $('#outSym');
  const inEl = $('#inCcyHint'), outEl = $('#outCcyHint');
  if(inSel && inEl){
    const c = ccyOf(inSel.value);
    const cl = c === 'CNY' ? 'u' : c;
    const b = w[c] ? Number(w[c].amount) : 0;
    const r = w[c] ? Number(w[c].rate) : 1;
    inEl.innerHTML = `标的币种：<b>${cl}</b> · 可用 <b>${n2(b)} ${cl}</b> · ${c === 'CNY' ? 'u 为基准' : `1 ${c} = ${n2(r)}u`}`;
  }
  if(outSel && outEl){
    const c = ccyOf(outSel.value);
    const cl = c === 'CNY' ? 'u' : c;
    const b = w[c] ? Number(w[c].amount) : 0;
    const r = w[c] ? Number(w[c].rate) : 1;
    outEl.innerHTML = `卖出到账：<b>${cl}</b> · 当前 ${cl} 余额 <b>${n2(b)}</b> · ${c === 'CNY' ? 'u 为基准' : `1 ${c} = ${n2(r)}u`}`;
  }
}

function syncFxOptions(){
  const f = $('#fxFrom'), t = $('#fxTo'), lab = $('#fxAmtCcy');
  if(!f || !t) return;
  const from = f.value;
  if(from === 'CNY'){
    t.innerHTML = '<option value="USD">USD</option><option value="HKD">HKD</option>';
    if(!['USD','HKD'].includes(t.value)) t.value = 'USD';
    if(lab) lab.textContent = 'u';
  }else{
    t.innerHTML = '<option value="CNY">u</option>';
    t.value = 'CNY';
    if(lab) lab.textContent = from;
  }
  updateFxPreview();
}

function updateFxPreview(){
  const f = $('#fxFrom'), t = $('#fxTo'), a = $('#fxAmt'), el = $('#fxPreview');
  if(!f || !t || !a || !el) return;
  const from = f.value, to = t.value;
  const amt = Number(a.value) || 0;
  const w = window.__WALLET__ || {};
  const rf = w[from] ? Number(w[from].rate) : 1;
  const rt = w[to] ? Number(w[to].rate) : 1;
  if(from === to){ el.innerHTML = '从/到币种不能相同'; return; }
  const fl = from === 'CNY' ? 'u' : from;
  const tl = to === 'CNY' ? 'u' : to;
  const out = amt * rf / rt;
  const rfTxt = from === 'CNY' ? 'u 为基准' : `1 ${from}=${n2(rf)}u`;
  const rtTxt = to === 'CNY' ? 'u 为基准' : `1 ${to}=${n2(rt)}u`;
  el.innerHTML = `按当前汇率：${n2(amt)} ${fl} ≈ <b>${n2(out)} ${tl}</b>（${rfTxt}；${rtTxt}）`;
}

function checkedSyms(){ return [...document.querySelectorAll('#syms input:checked')].map(e=>e.value); }

let quoteNextAt = 0;
function quoteRefreshTick(){
  const cd = document.getElementById('quoteCountdown');
  const clock = document.getElementById('quoteNextClock');
  if(!cd || !quoteNextAt) return;
  const left = Math.max(0, Math.ceil((quoteNextAt - Date.now()) / 1000));
  cd.textContent = left;
  if(clock){
    const d = new Date(quoteNextAt);
    clock.textContent = d.toLocaleTimeString('zh-CN', {hour12:false});
  }
}

async function loadQuotes(){
  const r = await q('/api/quotes');
  quoteNextAt = Date.now() + 60000;
  quoteRefreshTick();
  if(r.error){ $('#quoteMeta').textContent = r.error; return; }
  $('#quoteMeta').textContent = `A股 ${r.a_state} · 港股 ${r.hk_state} · 美股 ${r.us_state} · 更新 ${r.now}`;
  $('#quoteTable tbody').innerHTML = (r.quotes||[]).map(x=>{
    const cls = x.chg>=0?'up':'down';
    return `<tr><td>${x.name}（${x.symbol}）<span class="muted">${x.currency}</span></td>
      <td>${n2(x.price_u)}u</td><td>${n2(x.price)}</td>
      <td class="${cls}">${pct(x.chg)}</td>
      <td>${n2(x.open)}</td><td>${n2(x.high)}</td><td>${n2(x.low)}</td>
      <td>${x.time}</td></tr>`;
  }).join('') || '<tr><td colspan="8">暂无行情</td></tr>';
}

async function loadRange(){
  const syms = checkedSyms();
  if(!syms.length){ $('#rangeTable tbody').innerHTML = '<tr><td colspan="7">请至少勾选一个标的</td></tr>'; return; }
  const start = $('#start').value, end = $('#end').value;
  const r = await q(`/api/range?symbols=${syms.join(',')}&start=${start}&end=${end}`);
  const rows = r.rows || [];
  $('#rangeTable tbody').innerHTML = rows.map(x=>{
    const cls = x.chg>=0?'up':'down';
    return `<tr data-code="${x.symbol}"><td>${x.name}（${x.symbol}）<span class="muted">${x.currency}</span></td>
      <td>${n2(x.first_u)}u</td><td>${n2(x.last_u)}u</td>
      <td class="${cls}">${pct(x.chg)}</td><td>${n2(x.max_u)}u</td><td>${n2(x.min_u)}u</td><td>${x.n}</td></tr>`;
  }).join('') || '<tr><td colspan="7">区间内没有数据</td></tr>';
}

async function loadTrades(){
  const r = await q('/api/trades?limit=20');
  $('#tradeTable tbody').innerHTML = (r.trades||[]).map(t=>`<tr>
    <td>${t.trade_date}</td><td>${t.action}</td><td>${t.symbol||'-'}</td>
    <td>${n2(t.amount_u)}u</td><td>${n2(t.amount_ccy)}${t.currency||''}</td>
    <td>${n2(t.price)}${t.price!=null&&t.fx_rate?`（${n2(t.price*t.fx_rate)}u）`:''}</td>
    <td>${t.qty==null?'-':Number(t.qty).toFixed(4)}</td>
    <td>${n2(t.fx_rate)}</td><td>${esc(t.note||'')}</td></tr>`).join('') || '<tr><td colspan="9">还没有练习记录</td></tr>';
}

function switchTab(name){
  document.querySelectorAll('.tab').forEach(b=>b.classList.toggle('active', b.dataset.pane===name));
  document.querySelectorAll('form.pane').forEach(f=>f.hidden = (f.dataset.pane !== name));
  $('#msg').textContent='';
  if(location.hash !== '#'+name) history.replaceState(null,'','#'+name);
}

let TRADING = false;
async function postTrade(body){
  if(TRADING) return false;
  TRADING = true;
  try{
    const r = await fetch('/api/trade',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(x=>x.json());
    const m = $('#msg');
    if(r.error){ m.className='msg err'; m.textContent='失败：'+r.error; return false; }
    m.className='msg ok'; m.textContent = r.message || '已记录';
    await loadOverview(); await loadTrades(); await loadQuotes();
    return true;
  } finally {
    TRADING = false;
  }
}

async function submitIn(e){
  e.preventDefault();
  const btn = $('#btnIn'); btn.disabled = true;
  const body = {action:'买入', u:Number($('#inAmt').value), symbol:$('#inSym').value,
                note:$('#inNote').value};
  await postTrade(body); btn.disabled = false;
}

async function submitOut(e){
  e.preventDefault();
  const btn = $('#btnOut'); btn.disabled = true;
  const body = {action:'卖出', qty:Number($('#outQty').value), symbol:$('#outSym').value,
                note:$('#outNote').value};
  await postTrade(body); btn.disabled = false;
}

async function submitDeposit(e){
  e.preventDefault();
  const btn = $('#btnDeposit'); btn.disabled = true;
  const body = {action:'模拟入金', u:Number($('#depAmt').value)};
  await postTrade(body); btn.disabled = false;
}

async function submitFx(e){
  e.preventDefault();
  const btn = $('#btnFx'); btn.disabled = true;
  const from = $('#fxFrom').value, to = $('#fxTo').value;
  const amount = Number($('#fxAmt').value);
  const m = $('#msg');
  if(from === to){
    m.className = 'msg err'; m.textContent = '失败：从/到币种不能相同';
    btn.disabled = false; return;
  }
  if(from !== 'CNY' && to !== 'CNY'){
    m.className = 'msg err'; m.textContent = '失败：兑换需经过 u，请先换成 u，再换外币';
    btn.disabled = false; return;
  }
  if(!(amount > 0)){
    m.className = 'msg err'; m.textContent = '失败：兑换金额必须大于 0';
    btn.disabled = false; return;
  }
  await postTrade({action:'兑换', from, to, amount});
  btn.disabled = false;
}

const SIM_C = {p5:'#1f6f8b', p25:'#4aa3c0', p50:'#7fd1f7', hi:'#8b95a5'};
let SIM_DATA = null;

function renderSim(r){
  SIM_DATA = r;
  const c = r.curve || null;
  const svg = $('#simSvg');
  if(!c){ svg.innerHTML = ''; return; }
  const W=1000,H=380,L=68,R=20,T=16,B=40;
  const n = c.x.length - 1;
  const lo = Math.min(...c.p5), hi = Math.max(...c.p95);
  const startU = r.start_u;
  const pad = Math.max((hi-lo)*0.08, startU*0.01, 1);
  const ymin = Math.min(lo, startU) - pad, ymax = Math.max(hi, startU) + pad;
  const X = i => L + (W-L-R) * (i/n);
  const Y = v => T + (H-T-B) * (1 - (v-ymin)/(ymax-ymin));
  const line = arr => arr.map((v,i)=>(i?'L':'M')+X(i).toFixed(1)+' '+Y(v).toFixed(1)).join(' ');
  const band = (a,b)=> 'M' + a.map((v,i)=>X(i).toFixed(1)+' '+Y(v).toFixed(1)).join(' L ')
                     + ' L ' + b.map((v,i)=>X(i).toFixed(1)+' '+Y(v).toFixed(1)).reverse().join(' L ') + ' Z';
  let g = '';
  [0,0.25,0.5,0.75,1].forEach(t=>{
    const v = ymax - (ymax-ymin)*t, y = Y(v);
    g += `<line x1="${L}" y1="${y.toFixed(1)}" x2="${W-R}" y2="${y.toFixed(1)}" stroke="#222a35" stroke-width="1" stroke-dasharray="4 5"/>`;
    g += `<text x="${L-10}" y="${(y+4).toFixed(1)}" fill="#8b95a5" font-size="12" text-anchor="end">${v.toFixed(0)}</text>`;
  });
  const ticks = [0, Math.round(n/4), Math.round(n/2), Math.round(3*n/4), n];
  ticks.forEach(i=>{ g += `<text x="${X(i).toFixed(1)}" y="${H-14}" fill="#8b95a5" font-size="12" text-anchor="middle">第${i}日</text>`; });
  g += `<path d="${band(c.p5,c.p95)}" fill="#4aa3c0" opacity="0.16"/>`;
  g += `<path d="${band(c.p25,c.p75)}" fill="#4aa3c0" opacity="0.26"/>`;
  g += `<line x1="${L}" y1="${Y(startU).toFixed(1)}" x2="${W-R}" y2="${Y(startU).toFixed(1)}" stroke="#8b95a5" stroke-width="1" stroke-dasharray="5 5"/>`;
  g += `<text x="${W-R-4}" y="${(Y(startU)-7).toFixed(1)}" fill="#8b95a5" font-size="12" text-anchor="end">起投 ${startU.toFixed(2)}u</text>`;
  g += `<path d="${line(c.p50)}" fill="none" stroke="${SIM_C.p50}" stroke-width="2.4" stroke-linejoin="round"/>`;
  g += `<g id="simCursor" style="display:none"><line id="simVLine" stroke="#94a3b8" stroke-width="1" stroke-dasharray="3 3"/><circle id="simDot" r="4.5" fill="#f8fafc" stroke="#0b0e14" stroke-width="2"/></g>`;
  g += `<rect id="simHit" x="${L}" y="${T}" width="${W-L-R}" height="${H-T-B}" fill="transparent" style="cursor:crosshair"/>`;
  svg.innerHTML = g;
}

function bindSimHover(){
  const svg = $('#simSvg'), tip = $('#simTip'), wrap = $('#simWrap');
  if(!svg || svg.dataset.bound) return;
  svg.dataset.bound = '1';
  const W=1000,L=68,R=20;
  const onSimMove = e=>{
    if(!SIM_DATA || !SIM_DATA.curve) return;
    const c = SIM_DATA.curve, n = c.x.length-1;
    const rect = svg.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width * W;
    let i = Math.round((x - L) / (W-L-R) * n);
    i = Math.max(0, Math.min(n, i));
    const xv = L + (W-L-R) * (i/n);
    const P = $('#simCursor'), VL = $('#simVLine'), DOT = $('#simDot');
    P.style.display = '';
    VL.setAttribute('x1', xv); VL.setAttribute('x2', xv);
    VL.setAttribute('y1', 16); VL.setAttribute('y2', 342);
    DOT.setAttribute('cx', xv); DOT.setAttribute('cy', yIn(svg, c.p50[i]));
    const ret = (c.p50[i]/SIM_DATA.start_u - 1) * 100;
    const r2 = v => ((v/SIM_DATA.start_u - 1)*100).toFixed(2);
    tip.hidden = false;
    tip.innerHTML = `第 <b>${i}</b> 天 · 一般情况 <b>${c.p50[i].toFixed(2)}u</b>（${ret>=0?'+':''}${ret.toFixed(2)}%）<br>一半的情况在 ${c.p25[i].toFixed(0)}–${c.p75[i].toFixed(0)}u 之间<br>极端情况（最差5% ~ 最好5%）：${c.p5[i].toFixed(0)}–${c.p95[i].toFixed(0)}u`;
    const wr = wrap.getBoundingClientRect();
    tip.style.left = Math.min(Math.max((xv/1000)*wr.width, 70), wr.width-70) + 'px';
    tip.style.top = (e.clientY - wr.top) + 'px';
  };
  svg.addEventListener('pointermove', onSimMove);
  svg.addEventListener('pointerdown', onSimMove);
  svg.addEventListener('pointerleave', ()=>{ const P=$('#simCursor'); if(P) P.style.display='none'; $('#simTip').hidden = true; });
}

function yIn(svg, v){
  const c = SIM_DATA.curve;
  const lo = Math.min(...c.p5), hi = Math.max(...c.p95);
  const pad = Math.max((hi-lo)*0.08, SIM_DATA.start_u*0.01, 1);
  const ymin = Math.min(lo, SIM_DATA.start_u)-pad, ymax = Math.max(hi, SIM_DATA.start_u)+pad;
  return 16 + (380-16-40) * (1 - (v-ymin)/(ymax-ymin));
}

const LAB_DEFAULT = {market:'A股', short:20, long:60, mom:60, top:2, rebal:20, fee:'最低5元', start:'2019-01-01'};
let LAB_CUR = null;

function labParams(){
  return {
    market: $('#labMarket').value,
    short: Number($('#labShort').value),
    long: Number($('#labLong').value),
    mom: Number($('#labMom').value),
    top: Number($('#labTop').value),
    rebal: Number($('#labRebal').value),
    fee: $('#labFee').value,
    start: $('#labStart').value || '2019-01-01'
  };
}

function labSync(){
  ['short','long','mom','top','rebal'].forEach(k=>{
    const el = $('#lab'+k.charAt(0).toUpperCase()+k.slice(1));
    const out = $('#lab'+k.charAt(0).toUpperCase()+k.slice(1)+'V');
    if(el && out) out.textContent = el.value;
  });
}

function labReset(){
  const d = LAB_DEFAULT;
  $('#labMarket').value = d.market;
  $('#labShort').value = d.short; $('#labLong').value = d.long; $('#labMom').value = d.mom;
  $('#labTop').value = d.top; $('#labRebal').value = d.rebal;
  $('#labFee').value = d.fee; $('#labStart').value = d.start;
  labSync();
  $('#labMsg').textContent = '已重置为默认参数，点「开始回测」重新跑';
}

let LAB_TRADES = [];
let LAB_EXPANDED = false;
let LAB_RESULT = null;

function syncLabUrl(p){
  const sp = new URLSearchParams(location.search);
  sp.set('lab', '1');
  sp.set('market', p.market); sp.set('short', p.short); sp.set('long', p.long);
  sp.set('mom', p.mom); sp.set('top', p.top); sp.set('rebal', p.rebal);
  sp.set('fee', p.fee); sp.set('start', p.start);
  history.replaceState(null, '', '?' + sp.toString() + location.hash);
}

function applyLabUrl(){
  const sp = new URLSearchParams(location.search);
  if(sp.get('lab') !== '1') return false;
  const set = (id, v) => { if(v !== null && v !== '') $('#'+id).value = v; };
  set('labMarket', sp.get('market') || LAB_DEFAULT.market);
  set('labShort', sp.get('short') || LAB_DEFAULT.short);
  set('labLong', sp.get('long') || LAB_DEFAULT.long);
  set('labMom', sp.get('mom') || LAB_DEFAULT.mom);
  set('labTop', sp.get('top') || LAB_DEFAULT.top);
  set('labRebal', sp.get('rebal') || LAB_DEFAULT.rebal);
  set('labFee', sp.get('fee') || LAB_DEFAULT.fee);
  set('labStart', sp.get('start') || LAB_DEFAULT.start);
  labSync();
  return true;
}

function copyText(txt, okMsg){
  const ok = () => { window.__lastCopy = txt; if(okMsg) $('#labMsg').textContent = okMsg; };
  if(navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(txt).then(ok).catch(()=>fallbackCopy(txt, ok));
  } else {
    fallbackCopy(txt, ok);
  }
}

function fallbackCopy(txt, ok){
  const ta = document.createElement('textarea');
  ta.value = txt; document.body.appendChild(ta); ta.select();
  try{ document.execCommand('copy'); }catch(e){}
  document.body.removeChild(ta); ok();
}

function labText(){
  if(!LAB_RESULT) return '';
  const {r, ms} = LAB_RESULT, m = r.metrics;
  const pp = v => (v*100>=0?'+':'') + (v*100).toFixed(1) + 'pp';
  return [
    `代码与回测 · 策略实验室`,
    `${m.market} · ${m.short}/${m.long} · 动量${m.mom} · 持仓${m.top} · 每${m.rebal}日调仓 · ${m.start} ~ ${m.end}`,
    `区间涨跌 ${pct(m.total)} | 年化 ${pct(m.annual)} | 最大回撤 ${pct(m.dd)} | 夏普 ${(m.sharpe||0).toFixed(2)}`,
    `成交 ${m.trades} 笔 | 胜率 ${((m.win_rate||0)*100).toFixed(1)}% | 等权买入持有 ${pct(m.bench_total)} | 超额 ${pp(m.excess)}`,
    `耗时 ${ms}ms（服务端 ${(r.elapsed_ms||0).toFixed(1)}ms）· 回测不代表未来表现`
  ].join('\n');
}

function copyLab(){
  if(!LAB_RESULT){ $('#labMsg').textContent = '先跑一次回测，再复制结果'; return; }
  copyText(labText(), '已复制回测结果到剪贴板');
}

function renderTrades(){
  const rows = LAB_EXPANDED ? LAB_TRADES.slice().reverse() : LAB_TRADES.slice(-20).reverse();
  $('#labTrades tbody').innerHTML = rows.map(t=>{
    const pnl = t.side === '卖出'
      ? `<span style="color:${t.pnl>=0?'#ff6b6b':'#30d158'}">${t.pnl>=0?'+':''}${n2(t.pnl)}</span>`
      : '<span class="muted">-</span>';
    return `<tr><td>${t.date}</td><td>${t.side}</td><td>${t.name}</td><td>${t.price.toFixed(3)}</td><td>${t.shares}</td><td>${n2(t.amount)}</td><td>${pnl}</td></tr>`;
  }).join('') || '<tr><td colspan="7" class="muted">这段区间没有成交（策略一直空仓）</td></tr>';
  const wrap = $('#labMoreWrap'), btn = $('#btnLabMore');
  const total = (LAB_RESULT && LAB_RESULT.r.metrics.trades) || LAB_TRADES.length;
  if(LAB_TRADES.length > 20){
    wrap.hidden = false;
    if(LAB_EXPANDED) btn.textContent = '只看最近 20 笔';
    else if(total > LAB_TRADES.length) btn.textContent = `展开最近 ${LAB_TRADES.length} 笔（共 ${total} 笔）`;
    else btn.textContent = `展开全部成交（共 ${total} 笔）`;
  } else {
    wrap.hidden = true;
  }
}

let LAB_CMP = [];

function cmpTag(r){
  return `当前 ${r.short}/${r.long} · top${r.top} · ${r.rebal}日 · ${r.fee}`;
}

function renderCmp(){
  const tb = $('#cmpTable tbody');
  tb.innerHTML = LAB_CMP.map(r=>{
    const col = v => v >= 0 ? '#ff6b6b' : '#30d158';
    return `<tr>
      <td>${r.tag}</td>
      <td style="color:${col(r.total)}">${pct(r.total)}</td>
      <td style="color:${col(r.annual)}">${pct(r.annual)}</td>
      <td style="color:#30d158">${pct(r.dd)}</td>
      <td>${(r.sharpe||0).toFixed(2)}</td>
      <td>${r.trades}</td>
      <td style="color:${col(r.bench_total)}">${pct(r.bench_total)}</td>
      <td style="color:${col(r.excess)}">${(r.excess*100>=0?'+':'')+(r.excess*100).toFixed(1)}pp</td>
    </tr>`;
  }).join('');
  $('#cmpWrap').style.display = LAB_CMP.length ? '' : 'none';
}

async function runCompare(){
  const m = $('#labMarket').value;
  $('#btnLabCompare').disabled = true;
  $('#cmpMsg').textContent = '正在跑 5 组预设…';
  try{
    const r = await q('/api/lab/compare?market=' + encodeURIComponent(m) + '&_t=' + Date.now(), {cache:'no-store'});
    if(!r.ok){ $('#cmpMsg').textContent = '对比失败：' + (r.error||''); return; }
    LAB_CMP = (r.rows||[]).filter(x=>x.ok);
    renderCmp();
    $('#cmpMsg').textContent = `已加载 ${LAB_CMP.length} 组预设（${m}）`;
  }catch(e){
    $('#cmpMsg').textContent = '连不上服务：' + (e.message||e);
  }finally{
    $('#btnLabCompare').disabled = false;
  }
}

async function addCmp(){
  const p = labParams();
  if(p.short >= p.long){ $('#cmpMsg').textContent = '短均线必须小于长均线'; return; }
  $('#btnLabAddCmp').disabled = true;
  $('#cmpMsg').textContent = '正在回测当前参数…';
  try{
    const r = await q('/api/lab?' + new URLSearchParams(p).toString() + '&_t=' + Date.now(), {cache:'no-store'});
    if(!r.ok){ $('#cmpMsg').textContent = '回测失败：' + (r.error||''); return; }
    const row = Object.assign({tag: cmpTag(p)}, r.metrics);
    const i = LAB_CMP.findIndex(x=>x.tag === row.tag);
    if(i >= 0) LAB_CMP[i] = row; else LAB_CMP.push(row);
    renderCmp();
    $('#cmpMsg').textContent = i >= 0 ? `已更新「${row.tag}」` : `已加入「${row.tag}」，共 ${LAB_CMP.length} 组`;
  }catch(e){
    $('#cmpMsg').textContent = '连不上服务：' + (e.message||e);
  }finally{
    $('#btnLabAddCmp').disabled = false;
  }
}

function exportCmp(){
  if(!LAB_CMP.length){ $('#cmpMsg').textContent = '先跑对比或加入当前参数，再导出'; return; }
  const head = ['方案','短均线','长均线','持仓','调仓(日)','费用','区间涨跌','年化','最大回撤','夏普','成交笔数','胜率','买入持有','超额'];
  const rows = LAB_CMP.map(r=>[
    r.tag, r.short, r.long, r.top, r.rebal, r.fee,
    pct(r.total), pct(r.annual), pct(r.dd), (r.sharpe||0).toFixed(2),
    r.trades, ((r.win_rate||0)*100).toFixed(1) + '%',
    pct(r.bench_total), (r.excess*100>=0?'+':'') + (r.excess*100).toFixed(1) + 'pp'
  ]);
  const esc = v => '"' + String(v).replace(/"/g, '""') + '"';
  const csv = '\ufeff' + [head].concat(rows).map(a=>a.map(esc).join(',')).join('\r\n');
  window.__lastCsv = csv;
  const d = new Date(), pad = n => String(n).padStart(2,'0');
  const name = '策略对比_' + $('#labMarket').value + '_' +
    d.getFullYear() + pad(d.getMonth()+1) + pad(d.getDate()) + '_' + pad(d.getHours()) + pad(d.getMinutes()) + '.csv';
  const blob = new Blob([csv], {type:'text/csv;charset=utf-8'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href), 2000);
  $('#cmpMsg').textContent = `已导出 ${LAB_CMP.length} 组 → ${name}`;
}

async function runLab(){
  const p = labParams();
  if(p.short >= p.long){
    $('#labMsg').textContent = '短均线（'+p.short+'）必须小于长均线（'+p.long+'）';
    return;
  }
  const btn = $('#btnLabRun');
  btn.disabled = true;
  $('#labLoading').hidden = false;
  $('#labMsg').textContent = '';
  const t0 = performance.now();
  const elEl = $('#labElapsed');
  if(elEl) elEl.textContent = '已用 0.0s';
  const tick = setInterval(()=>{
    const e = $('#labElapsed');
    if(e) e.textContent = '已用 ' + ((performance.now()-t0)/1000).toFixed(1) + 's';
  }, 100);
  try{
    const r = await q('/api/lab?' + new URLSearchParams(p).toString() + '&_t=' + Date.now(), {cache:'no-store'});
    if(!r.ok){ $('#labMsg').textContent = '回测失败：' + (r.error || '未知原因'); return; }
    renderLab(r, Math.round(performance.now() - t0));
  }catch(e){
    $('#labMsg').textContent = '连不上服务：' + (e.message || e);
  }finally{
    clearInterval(tick);
    btn.disabled = false;
    $('#labLoading').hidden = true;
  }
}

function renderLab(r, ms){
  const m = r.metrics;
  const col = v => v >= 0 ? '#ff6b6b' : '#30d158';
  const cards = [
    ['区间涨跌', `<span style="color:${col(m.total)}">${pct(m.total)}</span>`],
    ['年化', `<span style="color:${col(m.annual)}">${pct(m.annual)}</span>`],
    ['最大回撤', `<span style="color:#30d158">${pct(m.dd)}</span>`],
    ['夏普', m.sharpe.toFixed(2)],
    ['成交笔数', m.trades],
    ['胜率', (m.win_rate*100).toFixed(1) + '%'],
    ['等权买入持有', pct(m.bench_total)],
    ['超额', `<span style="color:${col(m.excess)}">${(m.excess*100>=0?'+':'') + (m.excess*100).toFixed(1)}pp</span>`]
  ];
  $('#labStats').innerHTML = cards.map(([k,v])=>`<div class="simcard"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
  const srv = (r.elapsed_ms != null) ? ` · 服务端 ${r.elapsed_ms}ms` : '';
  $('#labMsg').textContent = `${m.market} · ${m.short}/${m.long} · 动量 ${m.mom} · 持仓 ${m.top} · 每 ${m.rebal} 日调仓 · ${m.start} ~ ${m.end} · 总耗时 ${ms}ms${srv}`;
  $('#labWrap').style.display = '';
  drawLabCurve(r.curve);
  LAB_RESULT = {r, ms};
  LAB_TRADES = (r.trades || []).slice();
  LAB_EXPANDED = false;
  $('#labTableWrap').style.display = '';
  renderTrades();
  syncLabUrl(labParams());
}

function drawLabCurve(c){
  const svg = $('#labSvg');
  const W = 1000, H = 340, L = 78, R = 16, T = 16, B = 30;
  const n = c.dates.length;
  if(!n){ svg.innerHTML = ''; return; }
  const vals = c.strategy.concat(c.benchmark).filter(v=>v!=null);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = (hi - lo) * 0.08 || 1;
  lo -= pad; hi += pad;
  const X = i => L + (W - L - R) * (i / Math.max(1, n - 1));
  const Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const path = arr => arr.map((v,i)=>`${i?'L':'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join('');
  const dash = 'stroke-dasharray="5 5"';
  let grid = '';
  for(let k=0;k<=4;k++){
    const v = lo + (hi - lo) * k / 4, y = Y(v);
    grid += `<line x1="${L}" y1="${y.toFixed(1)}" x2="${W-R}" y2="${y.toFixed(1)}" stroke="#222a35"/>`;
    const lab = Math.abs(v) >= 10000 ? (v/10000).toFixed(1) + '万' : Math.round(v);
    grid += `<text x="${L-8}" y="${(y+4).toFixed(1)}" fill="#6b7686" font-size="11" text-anchor="end">${lab}</text>`;
  }
  const idxs = [0, Math.floor((n-1)/2), n-1];
  const xlab = idxs.map(i=>`<text x="${X(i).toFixed(1)}" y="${H-8}" fill="#6b7686" font-size="11" text-anchor="${i===0?'start':(i===n-1?'end':'middle')}">${c.dates[i]}</text>`).join('');
  svg.innerHTML = grid + xlab
    + `<path d="${path(c.benchmark)}" fill="none" stroke="#8b95a5" stroke-width="1.6" ${dash}/>`
    + `<path d="${path(c.strategy)}" fill="none" stroke="#4da3ff" stroke-width="2"/>`
    + `<text x="${W-R}" y="${T+12}" fill="#8b95a5" font-size="11" text-anchor="end">灰虚线＝等权买入持有　蓝线＝策略</text>`
    + `<line id="labVLine" x1="0" y1="${T}" x2="0" y2="${H-B}" stroke="#0a84ff" stroke-width="1" visibility="hidden"/>`
    + `<rect id="labHit" x="${L}" y="${T}" width="${W-L-R}" height="${H-T-B}" fill="transparent"/>`;
  LAB_CUR = {c, X, Y, n, L, W, R, T, B, H};
  bindLabHover();
}

function bindLabHover(){
  const hit = $('#labHit'), tip = $('#labTip'), line = $('#labVLine');
  if(!hit) return;
  const onLabPoint = ev => {
    if(!LAB_CUR) return;
    const {c, X, n, L, W, R} = LAB_CUR;
    const rect = $('#labSvg').getBoundingClientRect();
    const x = (ev.clientX - rect.left) / rect.width * 1000;
    const i = Math.round((x - L) / ((W - L - R) / Math.max(1, n-1)));
    const k = Math.max(0, Math.min(n-1, i));
    line.setAttribute('x1', X(k)); line.setAttribute('x2', X(k));
    line.setAttribute('visibility', 'visible');
    const s = c.strategy[k], b = c.benchmark[k];
    tip.hidden = false;
    tip.innerHTML = `<b>${c.dates[k]}</b><br>策略 ${s.toFixed(2)}（${((s/c.strategy[0]-1)*100).toFixed(1)}%）<br>买入持有 ${b.toFixed(2)}（${((b/c.benchmark[0]-1)*100).toFixed(1)}%）`;
    const left = Math.min(Math.max(ev.clientX - rect.left + 12, 8), rect.width - 170);
    tip.style.left = left + 'px';
    tip.style.top = '10px';
  };
  hit.onpointermove = onLabPoint;
  hit.onpointerdown = onLabPoint;
  hit.onpointerleave = () => { tip.hidden = true; line.setAttribute('visibility', 'hidden'); };
}

async function runSim(){
  const btn = $('#btnSim');
  btn.disabled = true; btn.textContent = '模拟中…';
  $('#simMsg').textContent = '正在跑历史路径，约 2~5 秒…';
  try{
    const months = $('#simMonths').value;
    const rebal = $('#simRebal').value;
    const r = await q('/api/sim?months=' + encodeURIComponent(months) + '&rebal=' + encodeURIComponent(rebal));
    if(r.error) throw new Error(r.error);
    if(r.ok === false){ $('#simMsg').textContent = r.msg; return; }
    const f = r.final;
    renderSim(r);
    if(SIM_HOVER >= 0 && SIM_DATA && SIM_DATA.curve){
      setTimeout(()=>{
      const svg0 = $('#simSvg'), rb = svg0.getBoundingClientRect();
      if(rb.width < 10) return;
      const x0 = (68 + (1000-68-20) * (Math.min(SIM_HOVER, SIM_DATA.curve.x.length-1) / (SIM_DATA.curve.x.length-1))) / 1000 * rb.width;
      svg0.dispatchEvent(new MouseEvent('mousemove', {clientX: rb.left + x0, clientY: rb.top + rb.height * 0.5, bubbles: true}));
      }, 80);
    }
    const rows = [
      ['起投', n2(r.start_u)+'u'],
      ['一般情况', n2(f.p50)+'u（'+pct(r.ret_p50)+'）'],
      ['悲观（最差 5%）', n2(f.p5)+'u'],
      ['乐观（最好 5%）', n2(f.p95)+'u'],
      ['亏钱概率', (r.loss_prob*100).toFixed(1)+'%'],
      ['一般最大回撤', (r.dd_p50*100).toFixed(2)+'%'],
      ['如果买了不动', n2(r.bench_p50)+'u（'+pct(r.bench_ret)+'）']
    ];
    $('#simPlain').innerHTML = `历史重演 <b>${r.months} 个月</b>、${r.paths} 条路径：最典型的结果是 <b>${n2(f.p50)}u</b>（${pct(r.ret_p50)}），一半的情况落在 <b>${n2(f.p25)}–${n2(f.p75)}u</b> 之间；<b>${(r.loss_prob*100).toFixed(0)}%</b> 的路径是亏钱的。`;
    $('#simStats').innerHTML = rows.map(([k,v])=>`<div class="simcard"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
    $('#simOut').hidden = false;
    $('#simMsg').textContent = `${r.months} 个月 · ${r.paths} 条历史路径 · 每 ${r.rebal} 个交易日调仓 · 起投 ${n2(r.start_u)}u`;
  }catch(e){
    $('#simMsg').textContent = '模拟失败：' + e.message;
  }finally{
    btn.disabled = false; btn.textContent = '开始模拟';
  }
}

async function loadPaper(){
  const p = await q('/api/paper');
  if(p.ok === false){
    $('#paperStats').innerHTML = `<div class="simcard"><div class="k">状态</div><div class="v">还没有纸面账户</div></div>`;
    $('#paperMsg').textContent = '纸面跟踪是独立的模拟账户，不花真钱；点下面按钮创建一个 1000u 的虚拟账户';
    $('#btnPaperInit').style.display = 'inline-block';
    $('#paperWrap').style.display = 'none'; $('#paperEmpty').style.display = 'none';
    $('#btnPaperStep').style.display = 'none';
    return;
  }
  $('#btnPaperInit').style.display = 'none';
  $('#btnPaperStep').style.display = 'inline-block';
  const rows = [
    ['虚拟本金', n2(p.start_u)+'u'],
    ['最新权益', n2(p.total_u)+'u'],
    ['纸面涨跌', pct(p.ret)],
    ['等权基准', pct(p.bench_ret)],
    ['超额', pct(p.ret - p.bench_ret)],
    ['现金', n2(p.cash_u)+'u'],
    ['成交笔数', p.trades.length + ' 笔']
  ];
  $('#paperStats').innerHTML = rows.map(([k,v])=>`<div class="simcard"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
  const tb = $('#paperTable tbody');
  tb.innerHTML = (p.trades.length ? p.trades.slice().reverse() : []).map(t=>{
    const cls = t.action === '买入' ? 'up' : 'down';
    return `<tr><td>${t.date}</td><td class="${cls}">${t.action}</td><td>${t.name||t.symbol}</td>
      <td>${n2(t.price)}</td><td>${n2(t.qty)}</td><td>${n2(t.u_amount)}</td><td>${n2(t.fee)}</td><td class="muted">${t.note||''}</td></tr>`;
  }).join('') || '<tr><td colspan="8" class="muted">还没有成交：等下一个交易日开盘，按今天的信号成交第一笔</td></tr>';
  $('#paperMsg').textContent = `${p.start_date} 起 · 每 ${p.rebal} 个交易日调仓 · 最近权益日 ${p.last_date||p.start_date}`;
  renderPaperCurve(p.equity || []);
}


function renderPaperCurve(eq){
  const svg = $('#paperSvg'), tip = $('#paperTip'), wrap = $('#paperWrap'), empty = $('#paperEmpty');
  const NS = 'http://www.w3.org/2000/svg';
  const mk = (tag, attrs, text) => {
    const el = document.createElementNS(NS, tag);
    for(const k in attrs) el.setAttribute(k, attrs[k]);
    if(text != null) el.textContent = text;
    return el;
  };
  svg.innerHTML = '';
  if(!eq || eq.length < 2){
    wrap.style.display = 'none'; empty.style.display = 'block';
    return;
  }
  empty.style.display = 'none'; wrap.style.display = 'block';
  const W = 1000, H = 300, L = 58, R = 18, T = 16, B = 34;
  const iw = W - L - R, ih = H - T - B;
  const tot = eq.map(r => Number(r.total_u));
  const ben = eq.map(r => Number(r.benchmark_u || 0));
  const all = tot.concat(ben.filter(v => v > 0));
  let lo = Math.min(...all), hi = Math.max(...all);
  if(hi - lo < 1e-6){ hi = hi + 1; lo = lo - 1; }
  const pad = (hi - lo) * 0.12; lo -= pad; hi += pad;
  const X = i => L + i * iw / (eq.length - 1);
  const Y = v => T + ih - (v - lo) * ih / (hi - lo);
  for(let k = 0; k <= 4; k++){
    const yv = lo + (hi - lo) * k / 4, y = Y(yv);
    svg.appendChild(mk('line', {x1: L, x2: L + iw, y1: y, y2: y, stroke: '#1d2430', 'stroke-width': 1}));
    svg.appendChild(mk('text', {x: L - 8, y: y + 4, fill: '#8b95a5', 'font-size': 11, 'text-anchor': 'end'}, yv.toFixed(0)));
  }
  const path = (arr) => arr.map((v, i) => (i ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(v).toFixed(1)).join(' ');
  svg.appendChild(mk('path', {d: path(ben), fill: 'none', stroke: '#94a3b8', 'stroke-width': 1.4, 'stroke-dasharray': '5 4'}));
  svg.appendChild(mk('path', {d: path(tot), fill: 'none', stroke: '#4da3ff', 'stroke-width': 2.2}));
  const idxLbl = [0, Math.floor((eq.length - 1) / 2), eq.length - 1];
  idxLbl.forEach(i => svg.appendChild(mk('text',
    {x: X(i), y: H - 12, fill: '#8b95a5', 'font-size': 11,
     'text-anchor': i === 0 ? 'start' : (i === eq.length - 1 ? 'end' : 'middle')}, eq[i].date)));
  svg.appendChild(mk('line', {x1: L, x2: L + iw, y1: T + ih, y2: T + ih, stroke: '#33404f'}));
  const cur = mk('line', {x1: 0, x2: 0, y1: T, y2: T + ih, stroke: '#94a3b8', 'stroke-width': 1, 'stroke-dasharray': '3 3', opacity: 0});
  const dot = mk('circle', {r: 3.5, fill: '#4da3ff', opacity: 0});
  svg.appendChild(cur); svg.appendChild(dot);
  const hit = mk('rect', {x: L, y: T, width: iw, height: ih, fill: 'transparent'});
  svg.appendChild(hit);
  const onMove = ev => {
    const rb = svg.getBoundingClientRect();
    if(rb.width < 10) return;
    const vx = (ev.clientX - rb.left) / rb.width * W;
    let i = Math.round((vx - L) / iw * (eq.length - 1));
    i = Math.max(0, Math.min(eq.length - 1, i));
    const x = X(i), y = Y(tot[i]);
    cur.setAttribute('x1', x); cur.setAttribute('x2', x); cur.setAttribute('opacity', 1);
    dot.setAttribute('cx', x); dot.setAttribute('cy', y); dot.setAttribute('opacity', 1);
    const b = ben[i] > 0 ? ` · 基准 ${ben[i].toFixed(2)}u` : '';
    tip.innerHTML = `${eq[i].date}<br>纸面净值 <b>${tot[i].toFixed(2)}u</b>${b}`;
    tip.hidden = false;
    const rb2 = wrap.getBoundingClientRect();
    let tx = ev.clientX - rb2.left + 14, ty = ev.clientY - rb2.top + 14;
    if(tx + 190 > rb2.width) tx = tx - 210;
    tip.style.left = tx + 'px'; tip.style.top = ty + 'px';
  };
  hit.addEventListener('pointermove', onMove);
  hit.addEventListener('pointerdown', onMove);
  hit.addEventListener('pointerleave', () => { cur.setAttribute('opacity', 0); dot.setAttribute('opacity', 0); tip.hidden = true; });
}

async function initPaper(){
  const r = await fetch('/api/paper/init',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({start_u:1000})});
  const d = await r.json();
  loadPaper();
}
async function stepPaper(){
  const btn = $('#btnPaperStep'); btn.disabled = true; btn.textContent = '推进中…';
  try{
    await q('/api/paper/step', {method:'POST'});
    await loadPaper();
  }catch(e){ $('#paperMsg').textContent = '推进失败：' + e.message; }
  finally{ btn.disabled = false; btn.textContent = '立即推进一步'; }
}

async function loadOverview(){
  const ov = await q('/api/overview');
  SYM = ov.symbols || [];
  await loadFxline(ov); await loadCards(ov); renderSyms(SYM);
  updateCcyHints(); updateFxPreview();
  if(!$('#start').value){ const d = new Date(ov.today); d.setMonth(d.getMonth()-3); $('#start').value = d.toISOString().slice(0,10); }
  if(!$('#end').value) $('#end').value = ov.latest_date || ov.today;
}

let GUEST = false;

function applyGuest(){
  ['#cards','#secSim','#secPaper','#secCash','#secTrades'].forEach(sel=>{
    const e = $(sel); if(e) e.style.display = 'none';
  });
  const g = $('#guestBar'); if(g) g.hidden = false;
  const me = $('#meChip'); if(me) me.innerHTML = '<a class="ghost" style="text-decoration:none;padding:6px 12px" href="/login?next=/trade">登录 / 注册</a>';
  const qt = $('#quoteMeta'); if(qt) qt.textContent += ' · 浏览模式';
}

async function loadMarket(){
  const ov = await q('/api/market');
  SYM = ov.symbols || [];
  loadFxline(ov); renderSyms(SYM);
  if(!$('#start').value){ const d = new Date(ov.today); d.setMonth(d.getMonth()-3); $('#start').value = d.toISOString().slice(0,10); }
  if(!$('#end').value) $('#end').value = ov.latest_date || ov.today;
}

function initCollapse(){
  const bar = document.getElementById('collapseBar');
  if(!bar) return;
  if(!window.matchMedia('(max-width:760px)').matches){ bar.hidden = true; return; }
  bar.hidden = false;
  ['secRange','secTrades'].forEach(id=>{
    const el = document.getElementById(id);
    if(el) el.classList.add('collapsed');
  });
  bar.querySelectorAll('button').forEach(btn=>{
    const el = document.getElementById(btn.dataset.target);
    const label = btn.dataset.label;
    btn.textContent = (el && el.classList.contains('collapsed') ? '展开 ' : '收起 ') + label;
    btn.onclick = () => {
      if(!el) return;
      el.classList.toggle('collapsed');
      btn.textContent = (el.classList.contains('collapsed') ? '展开 ' : '收起 ') + label;
    };
  });
}

async function init(){
  try{
    await loadOverview();
    await loadTrades();
    await loadPaper();
  }catch(e){
    GUEST = true;
    applyGuest();
    await loadMarket();
  }
  await loadQuotes();
  await loadRange();
  $('#btnQuery').onclick = loadRange;
  const _rs = $('#btnReqSym'); if(_rs) _rs.onclick = requestSymbol;
  loadMyRequests();
  $('#btnPaperStep').onclick = stepPaper;
  $('#btnPaperInit').onclick = initPaper;
  $('#btnSim').onclick = runSim;
  ['#labShort','#labLong','#labMom','#labTop','#labRebal'].forEach(sel=>{
    const e = $(sel); if(e) e.oninput = labSync;
  });
  $('#btnLabRun').onclick = runLab;
  $('#btnLabCompare').onclick = runCompare;
  $('#btnLabAddCmp').onclick = addCmp;
  $('#btnLabExport').onclick = exportCmp;
  $('#btnLabReset').onclick = labReset;
  $('#btnLabCopy').onclick = copyLab;
  $('#btnLabMore').onclick = () => { LAB_EXPANDED = !LAB_EXPANDED; renderTrades(); };
  labSync();
  bindSimHover();
  $('#inForm').onsubmit = submitIn;
  $('#outForm').onsubmit = submitOut;
  $('#depositForm').onsubmit = submitDeposit;
  $('#fxForm').onsubmit = submitFx;
  const fxFrom = $('#fxFrom');
  if(fxFrom) fxFrom.onchange = syncFxOptions;
  ['#fxTo','#fxAmt'].forEach(sel=>{
    const e = $(sel);
    if(e){ e.oninput = updateFxPreview; e.onchange = updateFxPreview; }
  });
  syncFxOptions();
  document.querySelectorAll('.tab').forEach(b=>{ b.onclick = () => switchTab(b.dataset.pane); });
  const h = location.hash.replace('#','');
  switchTab(['paneIn','paneOut','paneFx'].includes(h) ? h : 'paneIn');
  setInterval(loadQuotes, 60000);
  setInterval(quoteRefreshTick, 1000);
  quoteRefreshTick();
  if(INIT_SIM || INIT_HASH === '#sim'){
    const qs = new URLSearchParams(location.search);
    const rb = qs.get('rebal');
    if(rb && ['20','40','60'].includes(rb)) $('#simRebal').value = rb;
    const mo = qs.get('months');
    if(mo && ['3','6','12'].includes(mo)) $('#simMonths').value = mo;
    runSim();
  }
  initCollapse();
  if(applyLabUrl()){
    runLab();
  }
}
loadMe().catch(()=>{});
init();
</script>
</body></html>"""

KLINE_PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>K线看板</title>
<style>
body{margin:0;padding:22px 20px 50px;color:#e8ecf1;background:#0a0c10;font:16px/1.6 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}
.wrap{max-width:1100px;margin:0 auto}
.top{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;margin-bottom:16px}
.back{color:#9fc3ff;text-decoration:none}
h1{font-size:22px;color:#f8fafc;margin:6px 0 0}
.controls{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:14px}
select,button{background:#12161d;color:#e8ecf1;border:1px solid #27303d;border-radius:10px;padding:9px 12px;font-size:14px;cursor:pointer}
button:hover{background:#1a2130}
.stage{background:#12161d;border:1px solid rgba(255,255,255,.07);border-radius:18px;padding:14px;box-shadow:0 12px 32px rgba(0,0,0,.28)}
.stage img{width:100%;display:block;border-radius:12px;min-height:220px}
.hint{color:#8b95a5;font-size:13px;margin-top:10px}
.muted{color:#8b95a5;font-size:13px}
</style></head><body>
<div class="wrap">
<div class="top"><a class="back" href="/">← 返回首页</a><div class="muted">实线=实际 K 线，虚线=预测 K 线</div></div>
<h1>K线看板</h1>
<div class="controls">
  <select id="symbol"></select>
  <button id="prev">上一个</button>
  <button id="next">下一个</button>
</div>
<div class="stage"><img id="chart" alt="K线"></div>
<div class="hint" id="status">加载中…</div>
</div>
<script>
var items=[], idx=0, code='', name='';
function show(){
  var it=items[idx]; code=it.symbol; name=it.name;
  document.getElementById('status').textContent = name+'（'+code+'）加载中…';
  document.getElementById('chart').src='/charts/'+encodeURIComponent(code)+'_'+encodeURIComponent(name)+'_K线.png';
}
document.getElementById('chart').onload=function(){
  document.getElementById('status').textContent = name+'（'+code+'）';
};
document.getElementById('prev').onclick=function(){idx=(idx-1+items.length)%items.length;show()};
document.getElementById('next').onclick=function(){idx=(idx+1)%items.length;show()};
document.getElementById('symbol').onchange=function(){idx=this.selectedIndex;show()};
fetch('/api/market').then(function(r){return r.json()}).then(function(d){
  items=d.symbols||[];
  var sel=document.getElementById('symbol');
  items.forEach(function(it,i){
    var o=document.createElement('option');
    o.textContent=it.name+'（'+it.symbol+'）';
    o.value=i; sel.appendChild(o);
  });
  if(items.length) show();
  else document.getElementById('status').textContent='没有标的';
}).catch(function(){document.getElementById('status').textContent='标的加载失败'});
</script>
</body></html>"""


LOGIN_PAGE = r"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><title>代码与回测 · 登录</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
 background:radial-gradient(1200px 600px at 20% -10%,#12283d 0%,#0a0c10 55%),#0a0c10;
 color:#e5e7eb;font-family:-apple-system,"SF Pro Text","PingFang SC","Microsoft YaHei",sans-serif}
.box{width:min(420px,92vw);background:#11151d;border:1px solid #1f2733;border-radius:22px;
 padding:34px 34px 26px;box-shadow:0 20px 60px rgba(0,0,0,.55)}
.brand{font-size:26px;font-weight:700;color:#f8fafc}
.brand span{font-size:13px;color:#8b95a5;font-weight:500;margin-left:6px}
.sub{color:#8b95a5;font-size:13.5px;margin:10px 0 22px;line-height:1.7}
.tabs{display:flex;background:#0b0e14;border:1px solid #1f2733;border-radius:12px;padding:4px;margin-bottom:18px}
.tabs button{flex:1;background:none;border:0;color:#94a3b8;font-size:14px;padding:9px 0;border-radius:9px;cursor:pointer}
.tabs button.on{background:#1b2330;color:#f8fafc}
label{display:block;font-size:13px;color:#8b95a5;margin:14px 0 6px}
input{width:100%;background:#0b0e14;border:1px solid #27303d;border-radius:11px;color:#f8fafc;
 font-size:15px;padding:12px 14px;outline:none}
input:focus{border-color:#0a84ff}
button.go{width:100%;margin-top:22px;background:#0a84ff;border:0;border-radius:11px;color:#fff;
 font-size:15.5px;font-weight:600;padding:13px 0;cursor:pointer}
button.go:disabled{opacity:.6}
.msg{min-height:20px;margin-top:12px;font-size:13.5px;color:#ff8a80}
.hint{margin-top:18px;font-size:12.5px;color:#6b7686;line-height:1.7}
.pwd{position:relative}
.pwd input{padding-right:46px}
.eye{position:absolute;right:6px;top:50%;transform:translateY(-50%);background:none;border:0;
 color:#94a3b8;font-size:16px;line-height:1;cursor:pointer;padding:8px}
.eye:hover{color:#e5e7eb}
</style></head><body>
<div class="box">
  <div class="brand">代码与回测 <span>回测练习台</span></div>
  <div class="sub">纯模拟研究工具 · 历史回测与纸面跟踪<br>不构成投资建议，不荐股、不带人。</div>
  <div class="tabs"><button id="tabLogin" class="on" onclick="setMode('login')">登录</button><button id="tabReg" onclick="setMode('reg')">注册</button></div>
  <form onsubmit="return submitForm(event)">
    <label>邮箱</label><input id="email" type="email" autocomplete="username" required placeholder="例如 xxx@gmail.com">
    <label>密码</label>
    <div class="pwd"><input id="pwd" type="password" autocomplete="current-password" required>
      <button type="button" class="eye" id="eye" title="显示/隐藏密码" onclick="toggleEye()">👁</button></div>
    <button class="go" id="go" type="submit">登录</button>
  </form>
  <div class="msg" id="msg"></div>
  <div class="hint">支持 Gmail / QQ / Outlook / 163 / 126 / iCloud 等常见邮箱<br>官方 QQ 通知群：<b>1098590633</b><br>内测阶段：自行注册为免费版；所有资金均为虚拟，不涉及真实账户，不构成投资建议。</div>
</div>
<script>
let MODE = 'login';
const NEXT = (() => {
  const n = new URLSearchParams(location.search).get('next') || '/';
  return (n.startsWith('/') && !n.startsWith('//')) ? n : '/';
})();
function toggleEye(){
  const p = document.getElementById('pwd'), e = document.getElementById('eye');
  const show = p.type === 'password';
  p.type = show ? 'text' : 'password';
  e.textContent = show ? '🙈' : '👁';
  p.focus();
}
function setMode(m){
  MODE = m;
  document.getElementById('tabLogin').classList.toggle('on', m==='login');
  document.getElementById('tabReg').classList.toggle('on', m==='reg');
  document.getElementById('go').textContent = m==='login' ? '登录' : '注册并登录';
  document.getElementById('msg').textContent = '';
}
async function submitForm(e){
  e.preventDefault();
  const email = document.getElementById('email').value.trim();
  const password = document.getElementById('pwd').value;
  const btn = document.getElementById('go'); btn.disabled = true;
  const msg = document.getElementById('msg'); msg.textContent = '';
  try{
    const url = MODE==='login' ? '/api/auth/login' : '/api/auth/register';
    const r = await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email,password})});
    const d = await r.json();
    if(d.ok){ location.href = NEXT; return; }
    if(d.fixed_email){ msg.textContent = '已按 ' + d.fixed_email + ' 登录'; }
    msg.textContent = d.error || '出错了';
  }catch(err){
    msg.textContent = (err && err.message && err.message.indexOf('fetch')>=0)
      ? '连不上服务：确认服务已启动（双击桌面「代码与回测练习」快捷方式），再刷新重试'
      : '网络错误：' + err.message;
  }
  btn.disabled = false;
  return false;
}
</script></body></html>"""


def _load_page(name):
    try:
        with open(os.path.join(BASE, "页面", name), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ("<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<body style='background:#0a0c10;color:#e5e7eb;font-family:sans-serif;padding:40px'>"
                f"<h1>页面缺失：{name}</h1><p><a style='color:#9fc3ff' href='/'>返回首页</a></p></body>")


HOME_PAGE = _load_page("首页.html")
LEARN_PAGE = _load_page("学堂.html")

MODEL_PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>量化模型</title>
<style>
body{margin:0;padding:28px 24px 64px;color:#e8ecf1;background:#0a0c10;font:16px/1.6 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}
.wrap{max-width:1100px;margin:0 auto}
h1{font-size:24px;color:#f8fafc}
h2{font-size:18px;margin:30px 0 12px;color:#f8fafc}
.muted{color:#8b95a5;font-size:13px}
.card{background:#12161d;border:1px solid rgba(255,255,255,.07);border-radius:16px;padding:16px 18px;box-shadow:0 12px 32px rgba(0,0,0,.28)}
table{width:100%;border-collapse:collapse;font-size:14px;margin-top:8px}
th,td{padding:8px 9px;border-bottom:1px solid #202733;text-align:left}
th{color:#8b95a5;font-weight:600}
.bar{height:8px;border-radius:99px;background:#202733;overflow:hidden;min-width:120px}
.bar i{display:block;height:8px;background:#5ac8fa}
.pos{color:#5ae08a}.neg{color:#f87171}
</style></head><body>
<div class="wrap">
<a href="/" style="color:#9fc3ff;text-decoration:none">← 返回首页</a>
<h1>量化模型</h1>
<div class="muted" id="meta">加载中…</div>
<h2>样本外预测能力</h2>
<div class="card"><table id="metrics"></table></div>
<h2>当前预测打分</h2>
<div class="card" style="overflow:auto"><table id="preds"></table></div>
<h2>组合权重</h2>
<div class="card" id="weights"></div>
</div>
<script>
fetch('/api/models/summary').then(r=>r.json()).then(d=>{
  document.getElementById('meta').textContent = '生成时间：' + d.generated_at + ' ｜ 因子数：' + d.feature_count;
  var m=d.models, t=document.getElementById('metrics');
  t.innerHTML='<tr><th>模型</th><th>样本外准确率</th><th>样本外 AUC</th></tr>'+
    '<tr><td>逻辑回归</td><td>'+(m.logistic.accuracy||'-')+'</td><td>'+(m.logistic.auc||'-')+'</td></tr>'+
    '<tr><td>随机森林</td><td>'+(m.random_forest.accuracy||'-')+'</td><td>'+(m.random_forest.auc||'-')+'</td></tr>'+
    '<tr><td>梯度提升</td><td>'+(m.gradient_boosting.accuracy||'-')+'</td><td>'+(m.gradient_boosting.auc||'-')+'</td></tr>';
  var p=document.getElementById('preds');
  p.innerHTML='<tr><th>标的</th><th>逻辑回归</th><th>随机森林</th><th>梯度提升</th><th>集成分</th><th></th></tr>';
  d.latest_probabilities.forEach(function(x){
    p.innerHTML+='<tr><td>'+x.symbol+'</td><td>'+x.logistic+'</td><td>'+x.random_forest+'</td><td>'+x.gradient_boosting+'</td><td>'+(x.score>=50?'<span class="pos">':'<span class="neg">')+x.score+'</span></td><td><div class="bar"><i style="width:'+x.score+'%"></i></div></td></tr>';
  });
  var w=document.getElementById('weights');
  var rp=d.risk_parity, keys=Object.keys(rp).sort(function(a,b){return rp[b]-rp[a]}).slice(0,5);
  var rpHtml='<b>风险平价前5：</b> '+keys.map(function(k){return k+' '+(rp[k]*100).toFixed(1)+'%'}).join('，');
  var k=d.kelly;
  w.innerHTML=rpHtml+'<div class="muted" style="margin-top:8px">凯利仓位建议：'+(k.position_fraction*100).toFixed(1)+'%（胜率 '+(k.win_rate*100).toFixed(1)+'%）</div>';
});
</script>
</body></html>"""

COOKIE_NAME = "jw_sid"


def _json(obj, status=200):
    data = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
    return status, data


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _pool():
    conn = 历史库.connect()
    try:
        rows = conn.execute("SELECT symbol, name, market, asset_type FROM instrument ORDER BY symbol").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


_SR_DDL = """
CREATE TABLE IF NOT EXISTS symbol_request (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    name TEXT,
    market TEXT DEFAULT 'A股',
    asset_type TEXT DEFAULT '股票',
    reason TEXT,
    user_id INTEGER,
    user_email TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    note TEXT,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    done_at TEXT
)
"""


def _sr_conn():
    conn = 历史库.connect()
    conn.execute(_SR_DDL)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sr_status ON symbol_request(status)")
    conn.commit()
    return conn


def api_request_symbol(me, symbol, name, reason):
    """用户提交标的应用：只落库，不抓数据（抓取由本机 标的审核.py 执行）"""
    symbol = (symbol or "").strip()
    name = (name or "").strip()[:40]
    reason = (reason or "").strip()[:200]
    if not (symbol.isdigit() and len(symbol) == 6):
        raise ValueError("只支持 6 位 A 股代码，例如 600519")
    conn = _sr_conn()
    try:
        pool = {r[0] for r in conn.execute("SELECT symbol FROM instrument").fetchall()}
        if symbol in pool:
            raise ValueError("%s 已经在练习池里，可以直接勾选" % symbol)
        dup = conn.execute(
            "SELECT id, status FROM symbol_request WHERE symbol=? AND status IN ('pending','approved') "
            "AND created_at >= ? ORDER BY id DESC LIMIT 1",
            (symbol, (datetime.datetime.now() - datetime.timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S"))
        ).fetchone()
        if dup:
            label = "审核中" if dup[1] == "pending" else "已通过，等待入池"
            raise ValueError("%s 之前提交过（%s），不用重复申请" % (symbol, label))
        today = datetime.date.today().strftime("%Y-%m-%d")
        used = conn.execute("SELECT COUNT(*) FROM symbol_request WHERE user_id=? AND created_at LIKE ?",
                            (me["id"], today + "%")).fetchone()[0]
        if used >= 3:
            raise ValueError("今天已经申请了 %d 只，明天再来" % used)
        cur = conn.execute(
            "INSERT INTO symbol_request(symbol,name,market,asset_type,reason,user_id,user_email,status,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (symbol, name, "A股", "股票", reason, me["id"], me.get("email"), "pending",
             datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
        return {"ok": True, "id": cur.lastrowid, "symbol": symbol, "status": "pending",
                "note": "已提交，审核通过后当天入池"}
    finally:
        conn.close()


def api_my_requests(me):
    conn = _sr_conn()
    try:
        rows = conn.execute(
            "SELECT id, symbol, name, status, note, created_at, done_at FROM symbol_request "
            "WHERE user_id=? ORDER BY id DESC LIMIT 20", (me["id"],)).fetchall()
        out = []
        for r in rows:
            out.append({"id": r[0], "symbol": r[1], "name": r[2], "status": r[3],
                        "note": r[4], "created_at": r[5], "done_at": r[6]})
        return {"ok": True, "rows": out}
    finally:
        conn.close()


def _audit(line):
    try:
        os.makedirs(os.path.join(BASE, "输出"), exist_ok=True)
        with open(os.path.join(BASE, "输出", "登录日志.txt"), "a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {line}\n")
    except Exception:  # noqa: BLE001
        pass


def _rate(ccy):
    try:
        return float(汇率.rate_to_u(ccy))
    except Exception:
        return {"USD": 6.6645, "HKD": 0.8499, "CNY": 1.0}.get(ccy, 1.0)


_QUOTES_CACHE = {"ts": 0.0, "data": None}
_QUOTES_TTL = 30  # 秒：公开接口每次请求都打上游太浪费，进程内缓存 30 秒


def api_quotes():
    """今日实时行情（腾讯 Level-1）：全部标的 + 市场状态（30 秒缓存）。"""
    if _QUOTES_CACHE["data"] is not None and time.time() - _QUOTES_CACHE["ts"] < _QUOTES_TTL:
        return _QUOTES_CACHE["data"]
    cfg = 盯盘.load_cfg()
    pool = cfg["股票池"]
    try:
        q = 盯盘.realtime([盯盘.qt_code(it) for it in pool])
    except Exception as e:  # noqa: BLE001
        return {"error": f"行情抓取失败：{e}", "quotes": []}
    rates = 汇率.rates()
    now = datetime.datetime.now()
    wd, hm = now.weekday(), now.hour * 60 + now.minute
    a_open = wd < 5 and (9 * 60 + 30 <= hm < 11 * 60 + 30 or 13 * 60 <= hm < 15 * 60)
    a_call = wd < 5 and (9 * 60 + 15 <= hm < 9 * 60 + 25)
    hk_open = wd < 5 and (9 * 60 + 30 <= hm < 12 * 60 or 13 * 60 <= hm < 16 * 60)
    us_open = (wd == 4 and hm >= 22 * 60 + 30) or (wd in (0, 1, 2, 3) and hm < 5 * 60)
    out = []
    for it in pool:
        r = q.get(盯盘.qt_code(it)) or {}
        ccy = 账本.MARKET_CCY.get(it["市场"], "CNY")
        rate = rates.get(ccy, 1.0)
        px, prev = r.get("price", 0.0), r.get("prev", 0.0)
        out.append({
            "symbol": it["代码"], "name": it["名称"], "market": it["市场"],
            "price": px, "price_u": round(px * rate, 2), "currency": ccy,
            "prev": prev, "chg": (px / prev - 1) if prev else 0.0,
            "open": r.get("open", 0.0), "high": r.get("high", 0.0),
            "low": r.get("low", 0.0), "time": r.get("time", ""),
        })
    result = {"quotes": out, "now": now.strftime("%Y-%m-%d %H:%M:%S"),
              "a_state": "集合竞价" if a_call else ("交易中" if a_open else "未开盘/休市"),
              "hk_state": "交易中" if hk_open else "未开盘/休市",
              "us_state": "交易中" if us_open else "已收盘"}
    _QUOTES_CACHE["ts"] = time.time()
    _QUOTES_CACHE["data"] = result
    return result


def api_market():
    """公开行情信息：汇率 + 股票池 + 最近数据日（不需要登录）。"""
    snap = 汇率.snapshot()
    latest = 历史库.latest_snapshot()
    pool = _pool()
    return {
        "fx": {"rates": {k: round(float(v), 4) for k, v in snap["rates"].items()},
               "time": snap.get("time"), "source": snap.get("source")},
        "symbols": pool,
        "latest_date": max((r["date"] for r in latest), default=None),
        "today": datetime.date.today().isoformat(),
        "guest": True,
    }


def _yi(v):
    """元 → 亿元。"""
    try:
        return round(float(v) / 1e8, 2)
    except (TypeError, ValueError):
        return 0.0


def api_breadth(days=60):
    """全市场温度（公开）：最近一日 + 近 N 日序列 + 板块分布。"""
    try:
        days = max(1, min(int(days or 60), 250))
    except (TypeError, ValueError):
        days = 60
    try:
        hist = 历史库.market_breadth(days=days)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"读取全市场快照失败：{e}"}
    if not hist:
        return {"ok": False, "error": "还没有全市场快照（每日 00:00 抓取后出现）",
                "history": [], "boards": []}
    cur = hist[-1]
    try:
        boards = 历史库.market_boards(date=cur["date"])
    except Exception:  # noqa: BLE001
        boards = []
    today = datetime.date.today()
    try:
        gap = (today - datetime.date.fromisoformat(str(cur["date"])[:10])).days
    except ValueError:
        gap = None
    return {
        "ok": True,
        "date": cur["date"],
        "data": {
            "total": cur["total"], "up": cur["up"], "down": cur["down"], "flat": cur["flat"],
            "limit_up": cur["limit_up"], "limit_down": cur["limit_down"],
            "amount_yi": _yi(cur["amount"]), "median_pct": cur["median_pct"],
            "pe_median": cur["pe_median"],
            "source": {"sina": "新浪财经", "eastmoney": "东方财富",
                       "tencent": "腾讯财经"}.get(cur["source"], cur["source"]),
            "updated_at": cur["updated_at"],
        },
        "boards": boards,
        "history": [{"date": r["date"], "up": r["up"], "down": r["down"],
                     "median_pct": r["median_pct"], "amount_yi": _yi(r["amount"])}
                    for r in hist],
        "stale_days": gap,
        "today": today.isoformat(),
    }


def api_leaders(kind="gain", limit=10):
    """全市场榜单（公开）：kind = gain 涨幅 / loss 跌幅 / amount 成交额 / turnover 换手 / jump 振幅。"""
    try:
        limit = max(1, min(int(limit or 10), 50))
    except (TypeError, ValueError):
        limit = 10
    try:
        rows = 历史库.market_leaders(kind=kind, limit=limit)
        date = 历史库.latest_market_date()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "kind": kind, "error": f"读取榜单失败：{e}", "rows": []}
    out = []
    for r in rows:
        out.append({
            "symbol": r["symbol"], "name": r["name"], "board": r["board"],
            "close": r["close"], "pct_chg": r["pct_chg"],
            "amount_yi": _yi(r["amount"]), "turnover": r["turnover"],
            "pe_ttm": r["pe_ttm"], "mktcap_yi": _yi(r["mktcap"]),
        })
    return {"ok": True, "kind": kind, "date": date, "rows": out}


def api_overview():
    账本.ensure_sim_account()
    snap = 汇率.snapshot()
    latest = 历史库.latest_snapshot()
    pool = _pool()
    s = 账本.summary()
    latest_map = {r["symbol"]: r for r in latest}
    pos_rows = []
    pos_total = 0.0
    for sym, qty in (s.get("positions") or {}).items():
        info = next((p for p in pool if p["symbol"] == sym), {"name": sym, "market": "A股"})
        ccy = 账本.MARKET_CCY.get(info.get("market"), "CNY")
        px = _num((latest_map.get(sym) or {}).get("close")) or 0.0
        val = float(qty) * px * _rate(ccy)
        pos_total += val
        pos_rows.append({"symbol": sym, "name": info.get("name", sym), "qty": float(qty),
                         "price": px, "currency": ccy, "value_u": round(val, 2)})
    cash_u = {k: round(float(v), 2) for k, v in (s.get("cash_u") or {}).items()}
    cash_total = float(s.get("cash_total_u") or 0.0)
    bal = s.get("cash_by_currency") or {}
    pos_q = {k: float(v) for k, v in (s.get("positions") or {}).items()}
    sellable = [{"symbol": p["symbol"], "name": p["name"],
                 "qty": round(pos_q.get(p["symbol"], 0.0), 4)} for p in pool]
    cash_ccy = []
    for c in ("CNY", "USD", "HKD"):
        amt = float(bal.get(c) or 0.0)
        r = _rate(c)
        cash_ccy.append({"currency": c, "amount": round(amt, 4), "rate": round(r, 4),
                         "value_u": round(amt * r, 2)})
    latest_date = max((r["date"] for r in latest), default=None)
    return {
        "fx": {"rates": {k: round(float(v), 4) for k, v in snap["rates"].items()},
               "time": snap.get("time"), "source": snap.get("source")},
        "symbols": pool,
        "sellable": sellable,
        "latest_date": latest_date,
        "today": datetime.date.today().isoformat(),
        "valuation": {"cash_u": cash_u, "cash_total_u": round(cash_total, 2),
                      "cash_ccy": cash_ccy,
                      "positions": pos_rows, "pos_total_u": round(pos_total, 2),
                      "total_u": round(cash_total + pos_total, 2)},
        "summary": s,
    }


_SIM_CACHE = {}


def api_sim(months="3", rebal=None, start_u=None):
    try:
        import 三个月模拟
    except Exception as e:  # matplotlib 等可选依赖缺失时，页面其余功能照常
        return {"ok": False, "msg": f"历史情景重放依赖 matplotlib，当前环境不可用：{e}"}
    ov = api_overview()
    try:
        start = float(start_u) if start_u else float((ov.get("valuation") or {}).get("total_u") or 0)
    except (TypeError, ValueError):
        return {"ok": False, "msg": "起始资金必须是数字"}
    if start <= 0:
        return {"ok": False, "msg": "账户还没有模拟额度，请重新登录或联系管理员发放初始模拟额度"}
    try:
        m = max(1, min(12, int(months or 3)))
    except (TypeError, ValueError):
        m = 3
    try:
        rb = int(rebal) if rebal else None
    except (TypeError, ValueError):
        rb = None
    key = (m, rb, round(start, 2), datetime.date.today().isoformat())
    now = time.time()
    if key in _SIM_CACHE and now - _SIM_CACHE[key][0] < 600:
        return _SIM_CACHE[key][1]
    r = 三个月模拟.simulate(months=m, rebal=rb, start_u=start)
    _SIM_CACHE[key] = (now, r)
    return r


def api_lab(q):
    """策略实验室：参数化回测，返回 JSON。"""
    def num(k, d):
        v = q.get(k)
        return d if v in (None, "") else int(float(v))

    t0 = time.perf_counter()
    try:
        r = 实验室.backtest(
            market=q.get("market") or "A股",
            short=num("short", 20), long=num("long", 60), mom=num("mom", 60),
            top=num("top", 2), rebal=num("rebal", 20),
            fee=q.get("fee") or "最低5元",
            start=q.get("start") or "2019-01-01",
            end=q.get("end") or "",
        )
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": "回测失败：" + repr(e)}
    r["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return r


def api_lab_compare(market="A股"):
    try:
        return 实验室.compare(market=market or "A股")
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": "对比失败：" + repr(e)}


def api_range(symbols, start, end):
    rows_in = [s for s in (symbols or []) if s]
    if not rows_in:
        return {"rows": []}
    df = 历史库.query_range(rows_in, start, end)
    if df is None or df.empty:
        return {"rows": []}
    out = []
    for sym, g in df.groupby("symbol"):
        g = g.dropna(subset=["close"]).sort_values("date")
        if g.empty:
            continue
        first, last = g.iloc[0], g.iloc[-1]
        info = g.iloc[-1]
        market = info.get("market") or "A股"
        ccy = 账本.MARKET_CCY.get(market, "CNY")
        rate = _rate(ccy)
        out.append({
            "symbol": sym, "name": info.get("name") or sym,
            "market": market, "currency": ccy,
            "first_date": str(first["date"])[:10], "last_date": str(last["date"])[:10],
            "first_u": round(float(first["close"]) * rate, 2),
            "last_u": round(float(last["close"]) * rate, 2),
            "chg": float(last["close"]) / float(first["close"]) - 1 if float(first["close"]) else 0.0,
            "max_u": round(float(g["high"].max()) * rate, 2),
            "min_u": round(float(g["low"].min()) * rate, 2),
            "n": int(len(g)),
        })
    out.sort(key=lambda x: -abs(x["chg"]))
    return {"rows": out}


def api_paper(name=None):
    conn = 用户库.connect()
    纸面.ensure_tables(conn)
    acc = 纸面.get_account(conn, name or 纸面.LIVE_NAME)
    if not acc:
        conn.close()
        return {"ok": False, "msg": "还没有纸面账户"}
    eq = [dict(r) for r in conn.execute(
        "SELECT date,total_u,cash_u,pos_u,benchmark_u FROM paper_equity WHERE account_id=? ORDER BY date",
        (acc["id"],))]
    tr = [dict(r) for r in conn.execute(
        "SELECT date,symbol,name,action,price,qty,u_amount,fee,note FROM paper_trade WHERE account_id=? ORDER BY date,id",
        (acc["id"],))]
    conn.close()
    last = eq[-1] if eq else None
    total = float(last["total_u"]) if last else float(acc["start_u"])
    bench = float(last["benchmark_u"]) if last and last["benchmark_u"] else float(acc["start_u"])
    plan = 纸面.load_cfg().get("跟踪计划", {})
    return {
        "ok": True, "name": acc["name"], "start_u": float(acc["start_u"]),
        "start_date": acc["start_date"], "cash_u": float(acc["cash_u"]),
        "total_u": round(total, 2), "last_date": last["date"] if last else acc["start_date"],
        "rebal": acc["rebal"], "ret": total / acc["start_u"] - 1,
        "bench_ret": bench / acc["start_u"] - 1, "trades": tr,
        "tracking_plan": plan,
        "equity": [{"date": r["date"], "total_u": r["total_u"], "benchmark_u": r["benchmark_u"]} for r in eq],
    }


def api_paper_init(start_u=1000.0):
    try:
        纸面.init_account(float(start_u))
    except SystemExit as e:
        return {"ok": False, "msg": str(e)}
    return api_paper()


def api_paper_step():
    try:
        纸面.step()
    except SystemExit as e:
        return {"ok": False, "msg": str(e)}
    return api_paper()


def api_trade(payload, is_dev=False):
    action = (payload.get("action") or "").strip()
    d = datetime.date.today().isoformat()
    note = str(payload.get("note") or "")[:200]
    try:
        if action == "模拟入金":
            if not is_dev:
                raise ValueError("仅开发者可模拟入金")
            try:
                u = float(payload.get("u"))
            except (TypeError, ValueError):
                raise ValueError("模拟入金额必须是数字")
            if not (u > 0 and u <= 账本.MAX_TRADE_U):
                raise ValueError("模拟入金额必须大于 0 且不超过 1,000,000u")
            tid = 账本.add_trade("模拟入金", d, "CNY", u, fx_rate=1.0,
                                  note="手动模拟入金（虚拟，不可充值/提现）")
            return {"ok": True, "id": tid,
                    "message": f"模拟入金 {u:.2f}u（虚拟额度，不可充值/提现）"}
        if action == "兑换":
            from_ccy = str(payload.get("from") or "CNY").upper()
            to_ccy = str(payload.get("to") or "USD").upper()
            if from_ccy == "U":
                from_ccy = "CNY"
            if to_ccy == "U":
                to_ccy = "CNY"
            if from_ccy not in ("CNY", "USD", "HKD") or to_ccy not in ("CNY", "USD", "HKD"):
                raise ValueError("币种只能是 u / USD / HKD")
            if from_ccy != "CNY" and to_ccy != "CNY":
                raise ValueError("兑换需经过 u：请先把外币换成 u，再从 u 换外币")
            try:
                amount = float(payload.get("amount"))
            except (TypeError, ValueError):
                raise ValueError("兑换金额必须是数字")
            if not (amount > 0):
                raise ValueError("兑换金额必须大于 0")
            r = 账本.exchange_wallet(from_ccy, to_ccy, amount, d)
            fl = "u" if from_ccy == "CNY" else from_ccy
            tl = "u" if to_ccy == "CNY" else to_ccy
            return {"ok": True, "id": r["id_in"],
                    "message": f"兑换完成：{r['amount_from']} {fl} → "
                               f"{r['amount_to']} {tl}（{r['u']}u）",
                    "result": r}
        if action in ("投资", "取出", "入金", "出金", "模拟出金"):
            raise ValueError("纯模拟版本不提供真实入金/出金；虚拟兑换请用「兑换币种」")
        if action == "买入":
            账本.ensure_sim_account()
            u = float(payload["u"])
            if not (u > 0 and u <= 账本.MAX_TRADE_U):
                raise ValueError("买入金额必须大于 0 且不超过 1,000,000u")
            sym = str(payload["symbol"])
            if sym not in 账本._pool_map():
                raise ValueError(f"未知标的：{sym}")
            tid, qty, px, rate = 账本.buy(sym, u, d, note=note)
            ccy = 账本.MARKET_CCY.get(账本._pool_map()[sym]["市场"], "CNY")
            return {"ok": True, "id": tid,
                    "message": f"模拟买入 {sym}：{u:.2f}u → {qty:.4f} 份 @ {px:.3f}"
                               f"（扣 {ccy}，汇率 {rate:.4f}）"}
        if action == "卖出":
            qty = float(payload["qty"])
            if not (qty > 0):
                raise ValueError("卖出数量必须大于 0")
            sym = str(payload["symbol"])
            if sym not in 账本._pool_map():
                raise ValueError(f"未知标的：{sym}")
            tid, u_amt, px, rate = 账本.sell(sym, qty, d, note=note)
            ccy = 账本.MARKET_CCY.get(账本._pool_map()[sym]["市场"], "CNY")
            ccy_amt = u_amt / rate if rate else u_amt
            return {"ok": True, "id": tid,
                    "message": f"模拟卖出 {sym}：{qty:.4f} 份 @ {px:.3f} → "
                               f"{ccy_amt:.2f} {ccy}（{u_amt:.2f}u）"}
        raise ValueError(f"未知动作：{action}")
    except (KeyError, ValueError, TypeError) as e:
        return {"error": str(e)}
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        return {"error": f"模拟成交失败：{e}"}


class Handler(BaseHTTPRequestHandler):
    server_version = "TongZhuShun/1.0"

    def log_message(self, fmt, *args):  # 安静一点
        sys.stderr.write("[%s] %s\n" % (datetime.datetime.now().strftime("%H:%M:%S"), fmt % args))

    def _send(self, status, body, ctype="application/json; charset=utf-8", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _text(self, text, status=200):
        self._send(status, text.encode("utf-8"), "text/html; charset=utf-8")

    def _client_ip(self):
        if os.environ.get("JW_TRUST_PROXY") != "1":
            return (self.client_address[0] or "").strip()
        h = self.headers
        ip = (h.get("CF-Connecting-IP")
              or (h.get("X-Forwarded-For") or "").split(",")[0].strip()
              or self.client_address[0])
        return (ip or "").strip()

    def _beian_blocked(self):
        """备案开关：开关打开时，只拦外网访问；本机 127.0.0.1 照常开发调试。"""
        if not os.path.exists(BEIAN_FLAG):
            return False
        return self._client_ip() not in ("127.0.0.1", "::1")

    def _token(self):
        c = self.headers.get("Cookie") or ""
        for part in c.split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE_NAME:
                return v
        return None

    def _me(self):
        try:
            return 账号.user_by_token(self._token())
        except Exception:  # noqa: BLE001
            return None

    def _cookie(self, token, clear=False):
        secure = "; Secure" if (os.environ.get("JW_COOKIE_SECURE") == "1"
                                or (self.headers.get("X-Forwarded-Proto") or "").lower() == "https") else ""
        if clear:
            return {"Set-Cookie": f"{COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{secure}"}
        return {"Set-Cookie": f"{COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800{secure}"}

    def do_GET(self):
        try:
            if self._beian_blocked():
                return self._text(BEIAN_PAGE)
            用户库.set_user(None)
            u = urlparse(self.path)
            qs = parse_qs(u.query)
            one = lambda k, d="": (qs.get(k) or [d])[0]
            if u.path == "/robots.txt":
                return self._send(200, ROBOTS_TXT, "text/plain; charset=utf-8")
            if u.path in ("/favicon.svg", "/favicon.ico"):
                return self._send(200, FAVICON_SVG, "image/svg+xml")
            if u.path == "/board":
                board_path = os.path.join(BASE, "输出", "看板.html")
                if os.path.isfile(board_path):
                    with open(board_path, "r", encoding="utf-8") as f:
                        html = f.read().replace('src="图表/', 'src="/charts/')
                    return self._text(html)
                return self._send(404, b"not found", "text/plain; charset=utf-8")
            if u.path == "/models":
                return self._text(MODEL_PAGE)
            if u.path == "/kline":
                return self._text(KLINE_PAGE)
            if u.path.startswith("/charts/"):
                chart_dir = os.path.realpath(os.path.join(BASE, "输出", "图表"))
                target = os.path.realpath(os.path.join(
                    chart_dir,
                    unquote(u.path[len("/charts/"):], encoding="utf-8", errors="replace"),
                ))
                if target.startswith(chart_dir) and os.path.isfile(target):
                    with open(target, "rb") as f:
                        return self._send(200, f.read(), "image/png")
                return self._send(404, b"not found", "text/plain; charset=utf-8")
            if u.path in ("/", "/index.html"):
                return self._text(with_head(HOME_PAGE, "/"))
            if u.path in ("/trade", "/trade/"):
                return self._text(with_head(PAGE, "/trade"))
            if u.path in ("/learn", "/learn/"):
                return self._text(with_head(LEARN_PAGE, "/learn"))
            if u.path == "/login":
                return self._text(with_head(LOGIN_PAGE, "/login"))
            if u.path == "/api/health":
                return self._send(*_json({"ok": True, "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}))
            if u.path == "/api/auth/me":
                me = self._me()
                if not me:
                    return self._send(*_json({"error": "未登录"}, 401))
                return self._send(*_json(me))
            PUBLIC_API = ("/api/market", "/api/quotes", "/api/range",
                          "/api/breadth",
                          "/api/lab", "/api/lab/compare",
                          "/api/models/summary",
                          "/api/learn/catalog", "/api/learn/lesson")
            if u.path.startswith("/api/") and not self._me() and u.path not in PUBLIC_API:
                return self._send(*_json({"error": "未登录"}, 401))
            _me = self._me()
            if _me:
                用户库.set_user(_me["id"])
            if u.path == "/api/learn/catalog":
                return self._send(*_json(学习.catalog(_me["id"] if _me else None)))
            if u.path == "/api/learn/lesson":
                try:
                    data = 学习.get_lesson(one("id"), bool(_me), _me["id"] if _me else None)
                except LookupError as e:
                    return self._send(*_json({"error": str(e)}, 404))
                except PermissionError as e:
                    return self._send(*_json({"error": str(e), "login": "/login?next=/learn"}, 401))
                return self._send(*_json(data))
            if u.path == "/api/market":
                return self._send(*_json(api_market()))
            if u.path == "/api/breadth":
                return self._send(*_json(api_breadth(one("days", "60"))))
            if u.path == "/api/leaders":
                return self._send(*_json(api_leaders(one("kind", "gain"), one("limit", "10"))))
            if u.path == "/api/overview":
                return self._send(*_json(api_overview()))
            if u.path == "/api/request-symbol/mine":
                return self._send(*_json(api_my_requests(_me)))
            if u.path == "/api/quotes":
                return self._send(*_json(api_quotes()))
            if u.path == "/api/range":
                syms = [s for s in one("symbols").split(",") if s]
                return self._send(*_json(api_range(syms, one("start"), one("end"))))
            if u.path == "/api/sim":
                return self._send(*_json(api_sim(one("months", "3"), one("rebal"), one("start_u"))))
            if u.path == "/api/lab":
                kv = {k: (v[0] if v else "") for k, v in qs.items()}
                r = api_lab(kv)
                return self._send(*_json(r, 200 if r.get("ok") else 400))
            if u.path == "/api/lab/compare":
                return self._send(*_json(api_lab_compare(one("market", "A股"))))
            if u.path == "/api/models/summary":
                try:
                    import 模型
                    return self._send(*_json(模型.model_summary()))
                except Exception as e:
                    return self._send(*_json({"error": "模型计算失败：%s" % e}, 500))
            if u.path == "/api/trades":
                try:
                    limit = int(one("limit", "20") or 20)
                except (TypeError, ValueError):
                    limit = 20
                return self._send(*_json({"trades": 账本.list_trades(limit)}))
            if u.path == "/api/paper":
                return self._send(*_json(api_paper()))
            return self._send(404, b"not found", "text/plain; charset=utf-8")
        except Exception as e:  # noqa: BLE001
            _audit("接口异常 " + repr(e))
            try:
                import traceback as _tb
                with open(os.path.join(BASE, "输出", "服务错误.log"), "a", encoding="utf-8") as f:
                    f.write("---- " + datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S") + "\n")
                    f.write(_tb.format_exc() + "\n")
            except Exception:
                pass
            return self._send(500, b"internal error", "text/plain")

    def do_POST(self):
        try:
            if self._beian_blocked():
                return self._send(*_json({"error": "备案办理中，暂不开放"}, 503))
            用户库.set_user(None)
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except (json.JSONDecodeError, UnicodeDecodeError):
                return self._send(*_json({"error": "请求体必须是合法 JSON"}, 400))
            if u.path == "/api/auth/login":
                _em = (payload.get("email") or "").strip().lower()
                _ip = self._client_ip()
                if 账号.login_blocked(_em, _ip):
                    _audit(f"登录被限流 {_em} ip={_ip}")
                    return self._send(*_json({"error": "尝试次数太多，请 10 分钟后再试"}, 429))
                try:
                    token, _fixed = 账号.login(payload.get("email", ""), payload.get("password", ""))
                    _audit(f"登录成功 {_em}" + (f"（自动纠正为 {_fixed}）" if _fixed else "") + f" ip={_ip}")
                    账号.clear_login_fail(_em, _ip)
                except ValueError as e:
                    _audit(f"登录失败 {_em}：{e}")
                    账号.note_login_fail(_em, _ip)
                    return self._send(*_json({"error": str(e)}, 400))
                me = 账号.user_by_token(token)
                用户库.set_user(me["id"])
                账本.ensure_sim_account()
                return self._send(*_json({"ok": True, "email": me["email"], "plan": me["plan"],
                                          "fixed_email": _fixed}),
                                  headers=self._cookie(token))
            if u.path == "/api/auth/login_fail_placeholder":
                pass
            if u.path == "/api/auth/register":
                _ip = self._client_ip()
                if 账号.register_blocked(_ip):
                    _audit(f"注册被限流 ip={_ip}")
                    return self._send(*_json({"error": "注册太频繁，请稍后再试"}, 429))
                账号.note_register(_ip)
                try:
                    uid = 账号.register(payload.get("email", ""), payload.get("password", ""))
                    token, _fixed = 账号.login(payload.get("email", ""), payload.get("password", ""))
                except ValueError as e:
                    return self._send(*_json({"error": str(e)}, 400))
                me = 账号.user_by_token(token)
                用户库.set_user(uid)
                账本.ensure_sim_account()
                return self._send(*_json({"ok": True, "email": me["email"], "plan": me["plan"]}),
                                  headers=self._cookie(token))
            if u.path == "/api/auth/logout":
                账号.logout(self._token())
                return self._send(*_json({"ok": True}), headers=self._cookie(None, clear=True))
            me = self._me()
            if not me:
                return self._send(*_json({"error": "未登录"}, 401))
            用户库.set_user(me["id"])
            if u.path == "/api/request-symbol":
                try:
                    r = api_request_symbol(me, payload.get("symbol"), payload.get("name"), payload.get("reason"))
                except ValueError as e:
                    return self._send(*_json({"error": str(e)}, 400))
                return self._send(*_json(r))
            if u.path == "/api/learn/progress":
                try:
                    r = 学习.mark_progress(me["id"], payload.get("lesson_id"),
                                          payload.get("status") or "in_progress")
                except PermissionError as e:
                    return self._send(*_json({"error": str(e)}, 401))
                except LookupError as e:
                    return self._send(*_json({"error": str(e)}, 404))
                except ValueError as e:
                    return self._send(*_json({"error": str(e)}, 400))
                return self._send(*_json(r))
            if u.path == "/api/learn/quiz":
                try:
                    r = 学习.submit_quiz(me["id"], payload.get("lesson_id"), payload.get("answers"))
                except PermissionError as e:
                    return self._send(*_json({"error": str(e)}, 401))
                except LookupError as e:
                    return self._send(*_json({"error": str(e)}, 404))
                except ValueError as e:
                    return self._send(*_json({"error": str(e)}, 400))
                return self._send(*_json(r))
            if u.path == "/api/trade":
                return self._send(*_json(api_trade(payload, is_dev=bool(me.get("is_dev")))))
            if u.path == "/api/paper/init":
                try:
                    start_u = float(payload.get("start_u", 1000))
                except (TypeError, ValueError):
                    return self._send(*_json({"error": "初始资金必须是数字"}, 400))
                if not (0 < start_u <= 1000000):
                    return self._send(*_json({"error": "初始资金必须在 0 到 1,000,000u 之间"}, 400))
                return self._send(*_json(api_paper_init(start_u)))
            if u.path == "/api/paper/step":
                return self._send(*_json(api_paper_step()))
            return self._send(404, b"not found", "text/plain")
        except Exception as e:  # noqa: BLE001
            _audit("接口异常 " + repr(e))
            try:
                import traceback as _tb
                with open(os.path.join(BASE, "输出", "服务错误.log"), "a", encoding="utf-8") as f:
                    f.write("---- " + datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S") + "\n")
                    f.write(_tb.format_exc() + "\n")
            except Exception:
                pass
            return self._send(500, b"internal error", "text/plain")


def main():
    汇率.rates()
    汇率.save_history()
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"代码与回测练习已启动：http://{HOST}:{PORT}/")

    # 自动值守：全天盯着标的申请（自动审核+抓取入池），并在收盘后更新日线
    try:
        import threading

        import 自动值守 as _duty

        def _duty_loop():
            while True:
                try:
                    _duty.run_forever()
                except Exception:
                    import traceback
                    _duty.log("值守线程异常退出，10 秒后自动重启：\n" + traceback.format_exc())
                    time.sleep(10)

        threading.Thread(target=_duty_loop, name="auto-duty", daemon=True).start()
        print("自动值守线程已启动（日志：输出/值守.log）")
    except Exception as _e:
        print(f"自动值守未启动：{_e}")

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("bye")
    return 0


if __name__ == "__main__":
    sys.exit(main())

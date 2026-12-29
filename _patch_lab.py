# -*- coding: utf-8 -*-
"""一次性脚本：把「策略实验室」面板（骨架 + 加载提示 + 基本渲染）插进 服务.py 的 PAGE。"""
import io

P = "服务.py"
s = io.open(P, encoding="utf-8").read()

CSS = """
.lab{display:grid;grid-template-columns:300px minmax(0,1fr);gap:22px;margin-top:14px}
@media(max-width:900px){.lab{grid-template-columns:1fr}}
.labctl{background:#11151d;border:1px solid #1f2733;border-radius:16px;padding:16px 18px}
.labctl label{display:block;font-size:13px;color:#94a3b8;margin:12px 0 0}
.labctl label b{color:#e5e7eb;float:right;font-weight:600}
.labctl input[type=range]{width:100%;accent-color:#0a84ff;margin-top:6px}
.labctl select,.labctl input[type=date]{width:100%;margin-top:6px;background:#0d1219;color:#e5e7eb;border:1px solid #1f2733;border-radius:10px;padding:8px 10px;font-size:14px}
.labload{display:flex;align-items:center;gap:10px;background:#11151d;border:1px solid #1f2733;border-radius:12px;padding:10px 14px;color:#93a3b8;font-size:14px;margin-bottom:12px}
.spin{width:14px;height:14px;border-radius:50%;border:2px solid #2a3444;border-top-color:#0a84ff;display:inline-block;animation:sp .8s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
.ghost{background:#1a2331 !important;color:#cbd5e1 !important}
#labTrades td,#labTrades th{font-size:13px}
.labtips{font-size:12px;color:#6b7686;margin-top:10px;line-height:1.6}
"""

HTML = """  <section class="panel" id="labPanel">
    <h2>策略实验室 <span class="muted">改参数立刻回测 · 只读本地行情</span></h2>
    <div class="lab">
      <div class="labctl">
        <label>市场<select id="labMarket"><option value="A股">A股 ETF</option><option value="美股">美股</option></select></label>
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
        </div>
        <div class="labtips">默认：20/60 · 持仓 2 只 · 每 20 个交易日调仓 · 佣金最低 5 元。<br>回测用「前一日收盘出信号、当日开盘成交」，避免未来函数。</div>
      </div>
      <div class="labbody">
        <div id="labLoading" class="labload" hidden><span class="spin"></span> 回测中… 正在读本地行情、逐日撮合</div>
        <div class="muted" id="labMsg">点「开始回测」看结果</div>
        <div class="simgrid" id="labStats"></div>
        <div id="labWrap" class="chartwrap" style="display:none">
          <svg id="labSvg" viewBox="0 0 1000 340"></svg>
          <div id="labTip" class="tip" hidden></div>
        </div>
        <div class="tablewrap" id="labTableWrap" style="margin-top:14px;display:none">
          <table id="labTrades">
            <thead><tr><th>日期</th><th>动作</th><th>标的</th><th>价格</th><th>数量</th><th>金额</th><th>盈亏</th></tr></thead>
            <tbody></tbody>
          </table>
        </div>
      </div>
    </div>
  </section>

"""

JS = """const LAB_DEFAULT = {market:'A股', short:20, long:60, mom:60, top:2, rebal:20, fee:'最低5元', start:'2019-01-01'};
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
  try{
    const r = await q('/api/lab?' + new URLSearchParams(p).toString());
    if(!r.ok){ $('#labMsg').textContent = '回测失败：' + (r.error || '未知原因'); return; }
    renderLab(r, Math.round(performance.now() - t0));
  }catch(e){
    $('#labMsg').textContent = '连不上服务：' + (e.message || e);
  }finally{
    btn.disabled = false;
    $('#labLoading').hidden = true;
  }
}

function renderLab(r, ms){
  const m = r.metrics;
  const col = v => v >= 0 ? '#ff6b6b' : '#30d158';
  const cards = [
    ['总收益', `<span style="color:${col(m.total)}">${pct(m.total)}</span>`],
    ['年化', `<span style="color:${col(m.annual)}">${pct(m.annual)}</span>`],
    ['最大回撤', `<span style="color:#30d158">${pct(m.dd)}</span>`],
    ['夏普', m.sharpe.toFixed(2)],
    ['成交笔数', m.trades],
    ['胜率', (m.win_rate*100).toFixed(1) + '%'],
    ['等权买入持有', pct(m.bench_total)],
    ['超额', `<span style="color:${col(m.excess)}">${(m.excess*100>=0?'+':'') + (m.excess*100).toFixed(1)}pp</span>`]
  ];
  $('#labStats').innerHTML = cards.map(([k,v])=>`<div class="simcard"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
  $('#labMsg').textContent = `${m.market} · ${m.short}/${m.long} · 动量 ${m.mom} · 持仓 ${m.top} · 每 ${m.rebal} 日调仓 · ${m.start} ~ ${m.end} · 耗时 ${ms}ms`;
  $('#labWrap').style.display = '';
  drawLabCurve(r.curve);
  const rows = (r.trades || []).slice(-20).reverse();
  $('#labTableWrap').style.display = '';
  $('#labTrades tbody').innerHTML = rows.map(t=>{
    const pnl = t.side === '卖出'
      ? `<span style="color:${t.pnl>=0?'#ff6b6b':'#30d158'}">${t.pnl>=0?'+':''}${n2(t.pnl)}</span>`
      : '<span class="muted">-</span>';
    return `<tr><td>${t.date}</td><td>${t.side}</td><td>${t.name}</td><td>${t.price.toFixed(3)}</td><td>${t.shares}</td><td>${n2(t.amount)}</td><td>${pnl}</td></tr>`;
  }).join('') || '<tr><td colspan="7" class="muted">这段区间没有成交（策略一直空仓）</td></tr>';
}

function drawLabCurve(c){
  const svg = $('#labSvg');
  const W = 1000, H = 340, L = 54, R = 16, T = 16, B = 30;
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
    grid += `<text x="${L-8}" y="${(y+4).toFixed(1)}" fill="#6b7686" font-size="11" text-anchor="end">${v.toFixed(2)}</text>`;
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
  hit.onmousemove = ev => {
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
  hit.onmouseleave = () => { tip.hidden = true; line.setAttribute('visibility', 'hidden'); };
}

"""

assert CSS not in s and "labPanel" not in s, "已经插入过"
s = s.replace(".simgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-top:14px}",
              ".simgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-top:14px}" + CSS, 1)

anchor_html = '  <section class="panel">\n    <h2>纸面跟踪'
assert anchor_html in s
s = s.replace(anchor_html, HTML + anchor_html, 1)

anchor_js = "async function runSim(){"
assert anchor_js in s
s = s.replace(anchor_js, JS + anchor_js, 1)

anchor_bind = "  $('#btnSim').onclick = runSim;"
assert anchor_bind in s
s = s.replace(anchor_bind,
              "  $('#btnSim').onclick = runSim;\n"
              "  ['#labShort','#labLong','#labMom','#labTop','#labRebal'].forEach(sel=>{\n"
              "    const e = $(sel); if(e) e.oninput = labSync;\n"
              "  });\n"
              "  $('#btnLabRun').onclick = runLab;\n"
              "  $('#btnLabReset').onclick = labReset;\n"
              "  labSync();", 1)

io.open(P, "w", encoding="utf-8").write(s)
print("inserted lab skeleton ok")

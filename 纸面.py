# -*- coding: utf-8 -*-
"""纸面跟踪：用真实历史行情 + 真实交易规则（整手/佣金/滑点）模拟一个只记账不真下单的账户。

每天由 每日信号.ps1 自动调用 `纸面.py step`：
  1. 取当天收盘后的信号（snapshot: trend/mom60）
  2. 目标持仓 = 多头里 60 日动量前 2，等权
  3. 次日开盘价成交（A股 100 股整手，佣金万三最低 5 元；美股整股免佣）
  4. 记入 paper_trade，按日写 paper_equity（含等权买入持有基准）

CLI:
  python 纸面.py init [本金u] [起始日]   新建/重置纸面账户
  python 纸面.py step                    向前推进一步（可重复调用）
  python 纸面.py show                    打印账户摘要
  python 纸面.py reset                   清空纸面账户
"""
import json
import math
import os
import sys
import datetime as dt

import pandas as pd

import 历史库
import 用户库

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(BASE, "配置.json")
LIVE_NAME = "纸面-实盘跟踪"


def load_cfg():
    with open(CFG, "r", encoding="utf-8") as f:
        return json.load(f)


def ensure_tables(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS paper_account(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT UNIQUE,
      start_date TEXT NOT NULL,
      start_u REAL NOT NULL,
      cash_u REAL NOT NULL,
      rebal INTEGER DEFAULT 20,
      status TEXT DEFAULT 'active',
      created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS paper_trade(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      account_id INTEGER NOT NULL,
      date TEXT NOT NULL,
      symbol TEXT NOT NULL,
      name TEXT,
      action TEXT NOT NULL,
      price REAL,
      qty REAL,
      u_amount REAL,
      fee REAL,
      note TEXT
    );
    CREATE TABLE IF NOT EXISTS paper_equity(
      account_id INTEGER NOT NULL,
      date TEXT NOT NULL,
      total_u REAL,
      cash_u REAL,
      pos_u REAL,
      benchmark_u REAL,
      PRIMARY KEY(account_id, date)
    );
    """)
    conn.commit()


def _pool(cfg):
    out = []
    for it in cfg["股票池"]:
        out.append({"symbol": it["代码"], "name": it.get("名称", it["代码"]),
                    "market": it.get("市场", "")})
    return out


def _load(cfg):
    """返回 dates / open[sym][date] / close / trend / mom。"""
    syms = [x["symbol"] for x in _pool(cfg)]
    k = 历史库.query_kline(symbols=syms)
    s = 历史库.query_snapshot(symbols=syms)
    if k.empty or s.empty:
        raise SystemExit("历史库里没有数据，先跑 入库.py")
    k["date"] = k["date"].dt.strftime("%Y-%m-%d")
    s["date"] = s["date"].dt.strftime("%Y-%m-%d")
    # 三地交易所分别休市：用交易日并集，收盘/信号向前填充，开仓仍只允许真实开盘日。
    pooled = [set(g["date"]) for _, g in k.groupby("symbol")]
    dates = sorted(set.union(*pooled)) if pooled else []
    pool = _pool(cfg)
    market = {x["symbol"]: x["market"] for x in pool}
    fx = cfg.get("汇率", {})
    rate = {"A股": 1.0, "港股": float(fx.get("HKDCNY", 0.85)),
            "美股": float(fx.get("USDCNY", 7.1))}
    opn, cls, trend, mom = {}, {}, {}, {}
    for sym, g in k.groupby("symbol"):
        mult = rate.get(market.get(sym, "A股"), 1.0)
        actual = g.set_index("date").sort_index().reindex(dates)
        opn[sym] = {d: float(px) * mult for d, px in actual["open"].items()
                    if pd.notna(px)}
        cls[sym] = {d: float(px) * mult
                    for d, px in actual["close"].ffill().items() if pd.notna(px)}
    for sym, g in s.groupby("symbol"):
        actual = g.set_index("date").sort_index().reindex(dates)
        trend[sym] = {d: int(v) for d, v in actual["trend"].fillna(0).items()}
        mom[sym] = {d: float(v) for d, v in actual["mom60"].items()
                    if pd.notna(v)}
    return dates, opn, cls, trend, mom


def _fee(sym, amount, market, cfg):
    fee_cfg = cfg.get("费用", {})
    if market == "美股":
        return amount * float(fee_cfg.get("美股佣金率", 0))
    if market == "港股":
        hkd = float(cfg.get("汇率", {}).get("HKDCNY", 0.85))
        local = amount / hkd if hkd else amount
        fee_local = max(float(fee_cfg.get("港股最低佣金", 3)),
                        local * float(fee_cfg.get("港股佣金率", 0.0003)))
        fee_local += local * (float(fee_cfg.get("港股印花税率", 0.001))
                              + float(fee_cfg.get("港股其他费率", 0.0001)))
        return fee_local * hkd
    return max(float(fee_cfg.get("A股最低佣金", 5)),
               amount * float(fee_cfg.get("A股佣金率", 0.0003)))


def _lot(sym, market, cfg):
    if market == "美股":
        return 1
    if market == "港股":
        item = next((x for x in cfg["股票池"] if x["代码"] == sym), {})
        return max(1, int(item.get("每手", 100)))
    return 100


def _target(day, pool, trend, mom, k=2):
    cand = []
    for it in pool:
        t = trend.get(it["symbol"], {}).get(day)
        m = mom.get(it["symbol"], {}).get(day)
        if t == 1 and m is not None and math.isfinite(m):
            cand.append((m, it["symbol"], it["name"], it["market"]))
    cand.sort(reverse=True)
    return [(c[1], c[2], c[3]) for c in cand[:k]]


def _equity(cash, pos, day, cls):
    v = cash
    for sym, qty in pos.items():
        px = cls.get(sym, {}).get(day)
        if px:
            v += qty * px
    return v


def _save_equity(conn, acc_id, day, total, cash, pos_u, bench):
    conn.execute("INSERT OR REPLACE INTO paper_equity(account_id,date,total_u,cash_u,pos_u,benchmark_u) VALUES(?,?,?,?,?,?)",
                 (acc_id, day, round(total, 4), round(cash, 4), round(pos_u, 4),
                  None if bench is None else round(bench, 4)))


def _bench_curve(dates, pool, opn, cls, base_u):
    """等权买入持有基准：起始日开盘等权买入全池（允许碎股，仅作对照）。"""
    nav = {}
    for it in pool:
        sym = it["symbol"]
        first_day = next((d for d in dates if d in opn.get(sym, {})), None)
        px = opn.get(sym, {}).get(first_day)
        if px:
            nav[sym] = base_u / len(pool) / px
    start_day = dates[0]
    first_value = sum(sh * cls.get(sym, {}).get(start_day, 0) for sym, sh in nav.items())
    scale = base_u / first_value if first_value else 1.0
    for sym in nav:
        nav[sym] *= scale
    return {d: sum(sh * cls.get(sym, {}).get(d, 0) for sym, sh in nav.items()) for d in dates}


def get_account(conn, name=LIVE_NAME):
    r = conn.execute("SELECT * FROM paper_account WHERE name=?", (name,)).fetchone()
    return dict(r) if r else None


def init_account(start_u=1000.0, start_date=None, name=LIVE_NAME, rebal=20):
    conn = 用户库.connect()
    ensure_tables(conn)
    cfg = load_cfg()
    dates, opn, cls, trend, mom = _load(cfg)
    plan = cfg.get("跟踪计划", {})
    start_date = start_date or plan.get("开始日期") or dates[-1]
    old = get_account(conn, name)
    if old:
        conn.execute("DELETE FROM paper_trade WHERE account_id=?", (old["id"],))
        conn.execute("DELETE FROM paper_equity WHERE account_id=?", (old["id"],))
        conn.execute("DELETE FROM paper_account WHERE id=?", (old["id"],))
    cur = conn.execute("INSERT INTO paper_account(name,start_date,start_u,cash_u,rebal,status,created_at) VALUES(?,?,?,?,?, 'active', ?)",
                       (name, start_date, start_u, start_u, rebal, dt.datetime.now().isoformat(timespec="seconds")))
    acc_id = cur.lastrowid
    bdays = [d for d in dates if d >= start_date] or dates
    bench = _bench_curve(bdays, _pool(cfg), opn, cls, start_u)
    _save_equity(conn, acc_id, start_date, start_u, start_u, 0.0, bench.get(start_date))
    conn.commit()
    conn.close()
    print(f"纸面账户已建：{name}  本金 {start_u:.2f}u  起始 {start_date}  id={acc_id}")


def reset(name=LIVE_NAME):
    conn = 用户库.connect()
    ensure_tables(conn)
    acc = get_account(conn, name)
    if acc:
        conn.execute("DELETE FROM paper_trade WHERE account_id=?", (acc["id"],))
        conn.execute("DELETE FROM paper_equity WHERE account_id=?", (acc["id"],))
        conn.execute("DELETE FROM paper_account WHERE id=?", (acc["id"],))
        conn.commit()
    conn.close()
    print("纸面账户已清空")


def step(name=LIVE_NAME, verbose=True):
    conn = 用户库.connect()
    ensure_tables(conn)
    conn.execute("BEGIN IMMEDIATE")
    acc = get_account(conn, name)
    if not acc:
        conn.close()
        if verbose:
            print("没有纸面账户，先跑：python 纸面.py init 1000")
        return
    cfg = load_cfg()
    dates, opn, cls, trend, mom = _load(cfg)
    pool = _pool(cfg)
    market = {x["symbol"]: x["market"] for x in pool}
    name_map = {x["symbol"]: x["name"] for x in pool}
    hold_n = int(cfg.get("策略", {}).get("持仓数", 2))
    slip = float(cfg.get("费用", {}).get("滑点", 0.0005))

    start = acc["start_date"]
    end = cfg.get("跟踪计划", {}).get("结束日期")
    days = [d for d in dates if d >= start and (not end or d <= end)]
    if len(days) < 2:
        conn.close()
        if verbose:
            print(f"最新交易日 {days[-1] if days else '-'}，等下一个开盘才能成交，暂不推进")
        return

    # 从最后一条成交/权益日之后继续
    last_eq = conn.execute("SELECT MAX(date) FROM paper_equity WHERE account_id=?", (acc["id"],)).fetchone()[0]
    cash = acc["cash_u"]
    pos = {}
    for r in conn.execute("""SELECT symbol, SUM(CASE WHEN action='买入' THEN qty ELSE -qty END) q
                             FROM paper_trade WHERE account_id=? GROUP BY symbol""", (acc["id"],)):
        if abs(r["q"]) > 1e-9:
            pos[r["symbol"]] = r["q"]
    if last_eq is None:
        last_eq = start
    bench = _bench_curve(days, pool, opn, cls, acc["start_u"])

    trades = 0
    for i in range(len(days) - 1):
        d, nxt = days[i], days[i + 1]
        if d < last_eq:
            continue
        # 当天收盘后出信号，次日开盘成交
        idx = i
        risk_exit = [s for s in pos if trend.get(s, {}).get(d) != 1]
        if idx % int(acc["rebal"] or 20) == 0:
            tgt = _target(d, pool, trend, mom, hold_n)
        elif risk_exit:
            # 非调仓日：只有持仓转空才砍掉，不追新标的
            tgt = [(s, name_map.get(s, s), market.get(s, ""))
                   for s in pos if s not in risk_exit]
        else:
            tgt = [(s, "", "") for s in pos]
        tset = {t[0] for t in tgt}
        held = set(pos)
        if tset == held and held:
            # 无变化：只更新净值
            tot = _equity(cash, pos, d, cls)
            _save_equity(conn, acc["id"], d, tot, cash, tot - cash, bench.get(d))
            continue
        # 目标权重：按信号日收盘权益等权
        eq = _equity(cash, pos, d, cls)
        min_trade = max(10.0, eq * 0.005)
        per = eq / len(tset) if tset else 0.0
        want = {}
        for sym, nm, mk in tgt:
            raw_px = opn[sym].get(nxt)
            if not raw_px:
                continue
            px = raw_px * (1 + slip)
            lot = _lot(sym, mk, cfg)
            if lot > 1 or not cfg.get("允许碎股", False):
                want[sym] = int(per / px / lot) * lot
            else:
                want[sym] = round(per / px, 4)
        # 先卖：调出的清仓，调低权重的减仓
        for sym in list(pos):
            raw_px = opn[sym].get(nxt)
            if not raw_px:
                continue
            px = raw_px * (1 - slip)
            target_qty = want.get(sym, 0.0)
            if pos[sym] <= target_qty + 1e-9:
                continue
            sell_qty = pos[sym] - target_qty
            amt = sell_qty * px
            if target_qty > 0 and amt < min_trade:
                continue
            fee = _fee(sym, amt, market.get(sym, ""), cfg)
            cash += amt - fee
            conn.execute("INSERT INTO paper_trade(account_id,date,symbol,name,action,price,qty,u_amount,fee,note) VALUES(?,?,?,?,?,?,?,?,?,?)",
                         (acc["id"], nxt, sym, name_map.get(sym, sym), "卖出", px, sell_qty, round(amt, 4), round(fee, 4),
                          "调出" if target_qty == 0 else "减仓"))
            trades += 1
            if target_qty == 0:
                del pos[sym]
            else:
                pos[sym] = target_qty
        # 再买：新进或加仓
        for sym, nm, mk in tgt:
            raw_px = opn[sym].get(nxt)
            if not raw_px or sym not in want:
                continue
            px = raw_px * (1 + slip)
            delta = want[sym] - pos.get(sym, 0.0)
            if delta <= 1e-9:
                continue
            amt = delta * px
            if amt < min_trade:
                continue
            fee = _fee(sym, amt, market.get(sym, ""), cfg)
            if amt + fee > cash and cash > 0:
                lot = _lot(sym, mk, cfg)
                delta = (int(cash / px / lot) * lot) if lot > 1 else round(cash / px, 4)
                amt = delta * px
                fee = _fee(sym, amt, market.get(sym, ""), cfg)
                while delta > 0 and amt + fee > cash + 1e-9:
                    delta -= lot if lot > 1 else min(delta, 0.0001)
                    amt = delta * px
                    fee = _fee(sym, amt, market.get(sym, ""), cfg)
            if delta <= 0 or amt + fee > cash + 1e-9:
                continue
            cash -= amt + fee
            pos[sym] = pos.get(sym, 0.0) + delta
            conn.execute("INSERT INTO paper_trade(account_id,date,symbol,name,action,price,qty,u_amount,fee,note) VALUES(?,?,?,?,?,?,?,?,?,?)",
                         (acc["id"], nxt, sym, nm, "买入", px, delta, round(amt, 4), round(fee, 4),
                          "新进" if sym not in held else "加仓"))
            trades += 1
        tot = _equity(cash, pos, nxt, cls)
        _save_equity(conn, acc["id"], nxt, tot, cash, tot - cash, bench.get(nxt))
        last_eq = nxt

    conn.execute("UPDATE paper_account SET cash_u=? WHERE id=?", (round(cash, 4), acc["id"]))
    conn.commit()
    conn.close()
    if verbose:
        print(f"推进完成：成交 {trades} 笔，最新权益日 {last_eq}，现金 {cash:.2f}u")


def summary(name=LIVE_NAME):
    conn = 用户库.connect()
    ensure_tables(conn)
    acc = get_account(conn, name)
    if not acc:
        print("无纸面账户"); return
    eq = conn.execute("SELECT * FROM paper_equity WHERE account_id=? ORDER BY date", (acc["id"],)).fetchall()
    tr = conn.execute("SELECT * FROM paper_trade WHERE account_id=? ORDER BY date,id", (acc["id"],)).fetchall()
    if not eq:
        print("暂无净值"); return
    last = eq[-1]
    ret = last["total_u"] / acc["start_u"] - 1
    b = last["benchmark_u"]
    bret = (b / acc["start_u"] - 1) if b else None
    print(f"账户 {name}  本金 {acc['start_u']:.2f}u  起始 {acc['start_date']}")
    print(f"最新 {last['date']}  总资产 {last['total_u']:.2f}u  收益 {ret:+.2%}  现金 {last['cash_u']:.2f}u")
    if bret is not None:
        print(f"等权买入持有基准 {b:.2f}u  收益 {bret:+.2%}  超额 {ret - bret:+.2%}")
    print(f"成交 {len(tr)} 笔：")
    for r in tr[-12:]:
        print(f"  {r['date']} {r['action']} {r['symbol']} {r['qty']:.4f} @ {r['price']:.3f}  金额 {r['u_amount']:.2f}u  费 {r['fee']:.2f}")
    conn.close()


def step_all(verbose=True):
    """把每个有用户库的账户各推进一步（定时任务用）。"""
    for uid, _size in 用户库.users_with_db():
        用户库.set_user(uid)
        if verbose:
            print(f"== 用户 {uid}")
        try:
            step(verbose=verbose)
        except Exception as e:  # noqa: BLE001
            print(f"   跳过：{e}")
    else:
        用户库.set_user(None)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "step"
    if cmd == "stepall":
        step_all()
        sys.exit(0)
    if cmd == "init":
        u = float(sys.argv[2]) if len(sys.argv) > 2 else 1000.0
        d = sys.argv[3] if len(sys.argv) > 3 else None
        init_account(u, d)
    elif cmd == "reset":
        reset()
    elif cmd == "show":
        summary()
    else:
        step()

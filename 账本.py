# -*- coding: utf-8 -*-
"""纯模拟练习账本（纸面模拟，不涉及真实账户）。

口径：
  u = 虚拟记账单位，1 u = 1 元；只用于模拟成交与估值。
  * 币种钱包：CNY / USD / HKD 三个虚拟余额，可在「模拟练习 → 兑换币种」按实时汇率互转。
  * 买入/卖出：按标的最近收盘价成交；买入从标的币种钱包扣款，卖出回标的币种钱包。
  * 模拟入金：仅开发者发放虚拟额度；不提供真实入金、出金、提现。
  * 不构成投资建议，不承诺收益。

用法：
  python 账本.py 买入 --标的 510300 --u 100
  python 账本.py 卖出 --标的 NVDA --数量 0.1
  python 账本.py 兑换 --从 CNY --到 USD --金额 1000
  python 账本.py 列表
  python 账本.py 汇总
"""
import os
import sys
import json
import math
import datetime

import 汇率 as fx
import 用户库
from 历史库 import connect, init_db, query_snapshot, query_kline

BASE = os.path.dirname(os.path.abspath(__file__))

# 纯模拟：初始虚拟额度、单笔上限
SIM_START_U = 100000.0
MAX_TRADE_U = 1000000.0

# 兼容旧数据/旧接口的汇率常量（纯模拟不再用于真实入金）
INVEST_RATES = {"USD": 6.6645, "HKD": 0.8499, "CNY": 1.0}
MARKET_CCY = {"A股": "CNY", "美股": "USD", "港股": "HKD"}
CCY_CN = {"CNY": "人民币", "USD": "美元", "HKD": "港币"}
WALLET_CCYS = ("CNY", "USD", "HKD")


def load_cfg():
    with open(os.path.join(BASE, "配置.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _pool_map():
    return {it["代码"]: it for it in load_cfg()["股票池"]}


def prev_trading_date(symbol, on_date):
    """该标的 <= on_date 的最后一个交易日。"""
    conn = connect()
    try:
        row = conn.execute(
            "SELECT MAX(date) FROM kline WHERE symbol=? AND date<=?",
            (symbol, on_date)).fetchone()
        return row[0] if row and row[0] else None
    finally:
        conn.close()


def snapshot_of(symbol, date):
    conn = connect()
    try:
        r = conn.execute(
            "SELECT * FROM snapshot WHERE symbol=? AND date=?", (symbol, date)).fetchone()
        return dict(r) if r else {}
    finally:
        conn.close()


def kline_of(symbol, date):
    conn = connect()
    try:
        r = conn.execute(
            "SELECT * FROM kline WHERE symbol=? AND date=?", (symbol, date)).fetchone()
        return dict(r) if r else {}
    finally:
        conn.close()


def _fx_time():
    return fx.snapshot()["time"]


def _ensure_fx(trade_date):
    """确保当日汇率在 fx_rate 里有行（外键/备份用）。"""
    fx.save_history()


def add_trade(action, trade_date, currency, amount_u, symbol=None, price=None,
              qty=None, ref_date=None, fx_rate=None, note="", fx_time=None):
    """写一行模拟练习。amount_u 为虚拟 u 金额；amount_ccy = amount_u / fx_rate。"""
    try:
        amount_u = float(amount_u)
    except (TypeError, ValueError):
        raise ValueError("金额必须是数字")
    if not math.isfinite(amount_u) or amount_u <= 0:
        raise ValueError("金额必须大于 0")
    if amount_u > MAX_TRADE_U:
        raise ValueError("单笔金额不能超过 1,000,000u")
    conn = 用户库.connect()
    try:
        ref_date = ref_date or trade_date
        if symbol:
            rd = prev_trading_date(symbol, trade_date)
            if not rd:
                raise ValueError(f"{symbol} 在 {trade_date} 之前没有行情")
            ref_date = rd
            snap = snapshot_of(symbol, rd)
            kl = kline_of(symbol, rd)
            if price is None:
                price = kl.get("close")
        else:
            snap, kl = {}, {}

        rate = float(fx_rate) if fx_rate else float(
            fx.rate_to_u(currency) if action == "取出" else INVEST_RATES.get(currency, 1.0))
        amount_ccy = amount_u / rate if rate else amount_u
        conn.execute(
            """INSERT INTO trade (ts, trade_date, action, symbol, ref_date, currency,
               fx_rate, amount_u, amount_ccy, cny_value, price, qty,
               chg_1d, chg_1w, chg_1m, mom60, trend, fx_time, note)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (_now(), trade_date, action, symbol, ref_date, currency, rate, amount_u,
             amount_ccy, amount_u, price, qty,
             snap.get("chg_1d"), snap.get("chg_1w"), snap.get("chg_1m"),
             snap.get("mom60"), snap.get("trend"),
             fx_time or _fx_time(), note))
        conn.commit()
        tid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        return tid
    finally:
        conn.close()


# ---------------------------------------------------------------- 业务动作
def invest(u_amount, currency="USD", trade_date=None, note=""):
    """纯模拟版本不提供真实投资/入金。"""
    raise ValueError("纯模拟版本不提供投资/入金；资金不可充值")


def withdraw(u_amount, currency="USD", trade_date=None, note=""):
    """纯模拟版本不提供真实取出/出金。"""
    raise ValueError("纯模拟版本不提供取出/出金；资金不可提现")


def exchange(u_amount, currency="USD", direction="in", mode="fixed",
             trade_date=None, note=""):
    """兼容旧接口：纯模拟关闭真实出入金；虚拟币种兑换请用 exchange_wallet。"""
    raise ValueError("纯模拟版本不提供真实出入金；虚拟币种兑换请用「模拟练习 → 兑换币种」")


def exchange_wallet(from_ccy, to_ccy, amount_from, trade_date=None, note=""):
    """虚拟币种兑换：从 from_ccy 钱包扣 amount_from，按实时汇率换成 to_ccy 入账。

    只写模拟流水，不涉及真实账户。返回兑换明细（含两条流水 id）。
    """
    from_ccy = str(from_ccy or "").upper()
    to_ccy = str(to_ccy or "").upper()
    if from_ccy not in WALLET_CCYS or to_ccy not in WALLET_CCYS:
        raise ValueError("币种只能是 CNY / USD / HKD")
    if from_ccy == to_ccy:
        raise ValueError("从/到币种不能相同")
    try:
        amount_from = float(amount_from)
    except (TypeError, ValueError):
        raise ValueError("兑换金额必须是数字")
    if not math.isfinite(amount_from) or amount_from <= 0:
        raise ValueError("兑换金额必须大于 0")
    d = trade_date or datetime.date.today().isoformat()
    ensure_sim_account()
    _ensure_fx(d)
    fx.rates(force=True)
    rates = fx.rates()
    rate_from = float(rates.get(from_ccy, INVEST_RATES.get(from_ccy, 1.0)))
    rate_to = float(rates.get(to_ccy, INVEST_RATES.get(to_ccy, 1.0)))
    if not (rate_from > 0 and rate_to > 0):
        raise ValueError("汇率无效，稍后再试")
    u_amount = amount_from * rate_from
    if u_amount > MAX_TRADE_U:
        raise ValueError("单笔兑换金额不能超过 1,000,000u")
    wallet = summary().get("cash_by_currency") or {}
    bal = float(wallet.get(from_ccy) or 0.0)
    if amount_from > bal + 1e-6:
        from_label = "u" if from_ccy == "CNY" else CCY_CN.get(from_ccy, from_ccy)
        raise ValueError(
            f"{from_label}余额不足：当前 {bal:.2f} {from_label}，"
            f"需 {amount_from:.2f} {from_label}")
    amount_to = u_amount / rate_to
    note_text = note or (
        f"虚拟兑换 {amount_from:.2f} {from_ccy} → {amount_to:.4f} {to_ccy}"
        f"（1 {from_ccy}={rate_from:.4f}u，1 {to_ccy}={rate_to:.4f}u）")
    tid_out = add_trade("兑换出", d, from_ccy, u_amount, fx_rate=rate_from, note=note_text)
    tid_in = add_trade("兑换入", d, to_ccy, u_amount, fx_rate=rate_to, note=note_text)
    return {"ok": True, "id_out": tid_out, "id_in": tid_in,
            "from": from_ccy, "to": to_ccy,
            "amount_from": round(amount_from, 4), "amount_to": round(amount_to, 4),
            "u": round(u_amount, 2), "rate_from": round(rate_from, 4),
            "rate_to": round(rate_to, 4)}


def buy(symbol, u_amount, trade_date=None, price=None, note=""):
    """模拟买入：u 金额按汇率换成标的计价币，按收盘价折算数量。"""
    d = trade_date or datetime.date.today().isoformat()
    u_amount = float(u_amount)
    if not math.isfinite(u_amount) or not (0 < u_amount <= MAX_TRADE_U):
        raise ValueError("买入金额必须大于 0 且不超过 1,000,000u")
    it = _pool_map().get(symbol)
    if not it:
        raise ValueError(f"未知标的：{symbol}")
    ensure_sim_account()
    _ensure_fx(d)
    fx.rates(force=True)
    ccy = MARKET_CCY.get(it["市场"], "CNY")
    rate = fx.rate_to_u(ccy)
    wallet = summary().get("cash_by_currency") or {}
    balance = float(wallet.get(ccy) or 0.0)
    need = u_amount / rate
    if need > balance + 1e-6:
        raise ValueError(f"{CCY_CN.get(ccy, ccy)}余额不足：当前 {balance:.2f} {ccy}，"
                         f"需 {need:.2f} {ccy}；请先在「模拟练习 → 兑换币种」里兑换")
    rd = prev_trading_date(symbol, d)
    if not rd:
        raise ValueError(f"{symbol} 在 {d} 之前没有行情")
    px = float(price or kline_of(symbol, rd)["close"])
    if not math.isfinite(px) or px <= 0:
        raise ValueError("成交价格无效")
    qty = u_amount / rate / px
    tid = add_trade("买入", d, ccy, u_amount, symbol=symbol, price=px,
                    qty=qty, fx_rate=rate, note=note or f"模拟买入 {symbol} {qty:.4f} 份")
    return tid, qty, px, rate


def sell(symbol, qty, trade_date=None, price=None, note="", settle=None):
    """模拟卖出：按数量 × 价格 × 汇率记成 u；默认到账标的币种钱包。"""
    d = trade_date or datetime.date.today().isoformat()
    qty = float(qty)
    if not math.isfinite(qty) or qty <= 0:
        raise ValueError("卖出数量必须大于 0")
    it = _pool_map().get(symbol)
    if not it:
        raise ValueError(f"未知标的：{symbol}")
    _ensure_fx(d)
    fx.rates(force=True)
    ccy = MARKET_CCY.get(it["市场"], "CNY")
    rate = fx.rate_to_u(ccy)
    rd = prev_trading_date(symbol, d)
    if not rd:
        raise ValueError(f"{symbol} 在 {d} 之前没有行情")
    px = float(price or kline_of(symbol, rd)["close"])
    if not math.isfinite(px) or px <= 0:
        raise ValueError("成交价格无效")
    conn = 用户库.connect()
    try:
        held = conn.execute(
            "SELECT COALESCE(SUM(CASE WHEN action='买入' THEN qty "
            "WHEN action='卖出' THEN -qty ELSE 0 END),0) FROM trade WHERE symbol=?",
            (symbol,)).fetchone()[0]
    finally:
        conn.close()
    if qty > float(held) + 1e-9:
        raise ValueError(f"持仓不足：{symbol} 当前 {float(held):.4f} 份，卖不了 {qty}")
    u_amount = qty * px * rate
    settle = (settle or ccy).upper()
    if settle not in WALLET_CCYS:
        raise ValueError("到账币种只能是 CNY / USD / HKD")
    s_rate = 1.0 if settle == "CNY" else fx.rate_to_u(settle)
    ccy_amt = u_amount / s_rate
    tid = add_trade("卖出", d, settle, u_amount, symbol=symbol, price=px,
                    qty=qty, fx_rate=s_rate,
                    note=note or f"模拟卖出 {symbol} {qty:.2f} 份（{u_amount:.2f}u），"
                                 f"到账{CCY_CN.get(settle, settle)} {ccy_amt:.2f}（{settle}）")
    return tid, u_amount, px, rate


def ensure_sim_account(start_u=SIM_START_U):
    """首次进入模拟账户时发放一次性虚拟额度；已有流水则跳过。"""
    conn = 用户库.connect()
    try:
        n = conn.execute("SELECT COUNT(*) FROM trade").fetchone()[0]
        if n:
            return False
    finally:
        conn.close()
    start_u = float(start_u)
    if not math.isfinite(start_u) or not (0 < start_u <= MAX_TRADE_U):
        raise ValueError("初始模拟额度必须在 0 到 1,000,000u 之间")
    add_trade("模拟入金", datetime.date.today().isoformat(), "CNY", start_u,
              fx_rate=1.0, note="初始模拟额度（不可充值/提现）")
    return True


# ---------------------------------------------------------------- 查询
def list_trades(limit=50):
    conn = 用户库.connect()
    try:
        rows = conn.execute(
            "SELECT * FROM trade ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def trades_between(start, end, symbol=None):
    conn = 用户库.connect()
    try:
        sql = "SELECT * FROM trade WHERE trade_date BETWEEN ? AND ?"
        args = [start, end]
        if symbol:
            sql += " AND symbol=?"
            args.append(symbol)
        sql += " ORDER BY trade_date, id"
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def summary(conn=None):
    """按币种汇总钱包：CNY/USD/HKD 余额 + 持仓 + 折算 u。"""
    own = conn is None
    conn = conn or 用户库.connect()
    try:
        start_row = conn.execute(
            "SELECT MAX(id) FROM trade WHERE action='钱包初始化'").fetchone()
        start_id = int(start_row[0] or 0) if start_row else 0

        rows = conn.execute(
            "SELECT currency, action, COUNT(*) n, ROUND(SUM(amount_u),2) total_u "
            "FROM trade GROUP BY currency, action ORDER BY currency, action").fetchall()

        cash = {c: 0.0 for c in WALLET_CCYS}
        for r in conn.execute(
                "SELECT currency, "
                "SUM(CASE WHEN action IN ('投资','兑换入','模拟入金','卖出','钱包初始化') "
                "         THEN amount_ccy "
                "         WHEN action IN ('取出','兑换出','模拟出金','买入') "
                "         THEN -amount_ccy ELSE 0 END) net "
                "FROM trade WHERE id >= ? GROUP BY currency", (start_id,)).fetchall():
            c = r["currency"]
            if c not in cash:
                cash[c] = 0.0
            cash[c] = round(float(r["net"] or 0.0), 4)

        cash_u = {c: 0.0 for c in WALLET_CCYS}
        for r in conn.execute(
                "SELECT currency, "
                "SUM(CASE WHEN action IN ('投资','兑换入','模拟入金','卖出','钱包初始化') "
                "         THEN amount_u "
                "         WHEN action IN ('取出','兑换出','模拟出金','买入') "
                "         THEN -amount_u ELSE 0 END) net "
                "FROM trade WHERE id >= ? GROUP BY currency", (start_id,)).fetchall():
            c = r["currency"]
            if c not in cash_u:
                cash_u[c] = 0.0
            cash_u[c] = round(float(r["net"] or 0.0), 2)

        pos = {}
        for r in conn.execute(
                "SELECT symbol, "
                "SUM(CASE WHEN action='买入' THEN qty WHEN action='卖出' THEN -qty END) qty "
                "FROM trade WHERE symbol IS NOT NULL GROUP BY symbol").fetchall():
            if r["qty"]:
                pos[r["symbol"]] = r["qty"]

        try:
            rates = fx.rates()
        except Exception:
            rates = dict(INVEST_RATES)
        total = 0.0
        for c, amt in cash.items():
            total += amt * float(rates.get(c, INVEST_RATES.get(c, 1.0)))
        return {"rows": [dict(r) for r in rows], "cash_u": cash_u, "positions": pos,
                "cash_total_u": round(total, 2), "cash_by_currency": cash,
                "wallet_start_id": start_id}
    finally:
        if own:
            conn.close()


def migrate_wallet(uid=None):
    """给已有流水但还没有币种钱包的账户加期初余额（一次性）。

    旧口径的现金 = 投资/兑换入/模拟入金 + 卖出 − 取出/兑换出/模拟出金 − 买入；
    迁移后旧流水不再计入钱包，持仓继续保留，避免重复计算。
    """
    conn = 用户库.connect(uid)
    try:
        row = conn.execute(
            "SELECT id FROM trade WHERE action='钱包初始化' ORDER BY id DESC LIMIT 1").fetchone()
        if row:
            return {"ok": True, "skipped": True, "reason": "already", "id": int(row[0])}
        n = conn.execute("SELECT COUNT(*) FROM trade").fetchone()[0]
        if not n:
            return {"ok": True, "skipped": True, "reason": "empty"}
        old_cash = conn.execute(
            "SELECT COALESCE(SUM(CASE action "
            "WHEN '投资' THEN amount_u WHEN '兑换入' THEN amount_u "
            "WHEN '模拟入金' THEN amount_u WHEN '卖出' THEN amount_u "
            "WHEN '取出' THEN -amount_u WHEN '兑换出' THEN -amount_u "
            "WHEN '模拟出金' THEN -amount_u WHEN '买入' THEN -amount_u "
            "ELSE 0 END), 0) FROM trade").fetchone()[0]
        old_cash = round(float(old_cash), 2)
        if old_cash < 0:
            return {"ok": False, "error": f"历史现金为负（{old_cash:.2f}u），请先核对流水"}
        ts = _now()
        today = datetime.date.today().isoformat()
        cur = conn.execute(
            "INSERT INTO trade (ts, trade_date, action, currency, fx_rate, amount_u, "
            "amount_ccy, cny_value, note) VALUES (?,?,?,?,?,?,?,?,?)",
            (ts, today, "钱包初始化", "CNY", 1.0, old_cash, old_cash, old_cash,
             f"币种钱包初始化：历史现金 {old_cash:.2f}u 转为 CNY 余额；"
             f"此前的买卖/出入金流水不再计入钱包，持仓保留"))
        conn.commit()
        return {"ok": True, "skipped": False, "uid": uid,
                "opening_u": old_cash, "id": cur.lastrowid}
    finally:
        conn.close()


def main():
    argv = sys.argv[1:]
    if not argv:
        print(__doc__)
        return 0
    cmd = argv[0]

    def arg(name, default=None):
        if name in argv:
            return argv[argv.index(name) + 1]
        return default

    if cmd in ("投资", "取出", "入金", "出金"):
        print("纯模拟版本不提供真实入金/出金；虚拟兑换请用「兑换」")
        return 2
    if cmd == "模拟入金":
        added = ensure_sim_account(float(arg("--u", SIM_START_U)))
        print("已发放初始模拟额度" if added else "账户已有流水，跳过")
    elif cmd == "兑换":
        r = exchange_wallet(arg("--从", "CNY"), arg("--到", "USD"), float(arg("--金额")))
        print(f"兑换完成：{r['amount_from']} {r['from']} → {r['amount_to']} {r['to']}"
              f"（{r['u']}u，汇率 {r['rate_from']} / {r['rate_to']}）")
    elif cmd == "买入":
        tid, qty, px, rate = buy(arg("--标的"), float(arg("--u")), arg("--日期"),
                                 float(arg("--价格")) if arg("--价格") else None)
        print(f"买入入账 #{tid}: {arg('--标的')} {qty:.4f} 份 @ {px} × 汇率 {rate:.4f}")
    elif cmd == "卖出":
        tid, u_amt, px, rate = sell(arg("--标的"), float(arg("--数量")), arg("--日期"),
                                    float(arg("--价格")) if arg("--价格") else None)
        print(f"卖出入账 #{tid}: {arg('--标的')} × {px} ≈ {u_amt:.2f}u")
    elif cmd == "列表":
        for t in list_trades():
            print(f"#{t['id']:<3} {t['trade_date']} {t['action']:<4} {str(t['symbol'] or '-'):<7} "
                  f"{t['amount_u']:>9.2f}u  {t['currency']} fx={t['fx_rate']:.4f} "
                  f"→ {t['amount_ccy']:.4f}  {t['note']}")
    elif cmd == "汇总":
        s = summary()
        print("按币种动作汇总：")
        for r in s["rows"]:
            print(f"  {r['currency']:<4} {r['action']:<4} {r['n']:>2} 笔  {r['total_u']:>10.2f}u")
        print("钱包余额：", {k: round(v or 0, 4) for k, v in s["cash_by_currency"].items()})
        print("钱包折 u：", s["cash_total_u"])
        print("持仓：", {k: round(v, 4) for k, v in s["positions"].items()})
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

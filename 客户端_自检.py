# -*- coding: utf-8 -*-
"""客户端自检：用和客户端同一套 Api 走一遍模拟版的全部功能。

覆盖：登录、概览、今日行情、模拟买入/卖出、拒绝入金/兑换、纸面账户、净值曲线数据。
用临时用户跑，结束后删除临时账号与用户库。
开发者登录可选：设置 JW_EMAIL / JW_PASSWORD 才测。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import 客户端 as C  # noqa: E402
import 账号  # noqa: E402
import 用户库  # noqa: E402

BASE = "http://127.0.0.1:8899"
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def main():
    api = C.Api(BASE)

    h = api.get("/api/health")
    check("健康检查", h.get("ok") is True, str(h))

    dev_email = (os.environ.get("JW_EMAIL") or "").strip()
    dev_pwd = os.environ.get("JW_PASSWORD") or ""
    if dev_email and dev_pwd:
        r = api.login(dev_email, dev_pwd)
        check("登录（开发者）", r.get("ok") is True, str(r.get("plan")))
    else:
        print("SKIP 开发者登录：未设置 JW_EMAIL/JW_PASSWORD")

    # ---- 临时用户：完整模拟闭环 ----
    email = f"ci{int(time.time())}@test.com"
    reg = api.post("/api/auth/register", {"email": email, "password": "test123456"})
    check("注册临时用户", reg.get("ok") is True, email)
    api2 = C.Api(BASE)
    lg = api2.login(email, "test123456")
    check("临时用户登录", lg.get("ok") is True)
    api = api2

    ov = api.overview()
    v = ov.get("valuation") or {}
    check("概览字段", "total_u" in v and "cash_total_u" in v, f"total={v.get('total_u')}")
    check("股票池非空", bool(ov.get("symbols")), f"{len(ov.get('symbols') or [])} 只")
    check("新用户初始模拟额度 100000u",
          float(v.get("total_u") or 0) == 100000.0, f"total={v.get('total_u')}")

    qt = api.quotes()
    check("今日行情 5 条", len(qt.get("quotes") or []) == 5, str(len(qt.get("quotes") or [])))

    pp = api.paper()
    check("纸面账户接口", ("ok" in pp), "有账户" if pp.get("ok") else "无账户（可用按钮创建）")
    if pp.get("ok"):
        check("纸面字段", all(k in pp for k in ("start_u", "total_u", "ret", "bench_ret", "equity")),
              f"equity={len(pp.get('equity') or [])} 点")

    t1 = api2.trade({"action": "投资", "u": 200, "currency": "USD"})
    check("投资/入金被拒", "不提供" in (t1.get("error") or ""), t1.get("error", ""))

    t2 = api2.trade({"action": "买入", "symbol": "510300", "u": 100})
    check("买入 510300", t2.get("ok") is True, t2.get("message", ""))

    ov3 = api2.overview()
    pos = (ov3.get("valuation") or {}).get("positions") or []
    check("买入后出现持仓", len(pos) == 1, str(pos)[:120])
    qty = float(pos[0]["qty"]) if pos else 0

    t3 = api2.trade({"action": "卖出", "symbol": "510300", "qty": round(qty / 2, 4),
                     "settle": "CNY", "date": C.today()})
    check("卖出一半", t3.get("ok") is True, t3.get("message", "")[:60])

    t4 = api2.trade({"action": "卖出", "symbol": "510300", "qty": 9999, "settle": "CNY",
                     "date": C.today()})
    check("超卖被拒", "持仓不足" in (t4.get("error") or ""), t4.get("error", ""))

    t5 = api2.trade({"action": "兑换", "u": 50, "currency": "USD", "direction": "in",
                     "mode": "fixed"})
    check("兑换/出入金被拒", "不提供" in (t5.get("error") or ""), t5.get("error", ""))

    t6 = api2.trade({"action": "买入", "symbol": "510300", "u": 999999})
    check("超现金被拒", "余额不足" in (t6.get("error") or ""), t6.get("error", ""))

    t7 = api2.trade({"action": "买入", "symbol": "510300", "u": -100})
    check("负数金额被拒", "大于 0" in (t7.get("error") or ""), t7.get("error", ""))

    t8 = api2.trade({"action": "买入", "symbol": "510300", "u": 1000001})
    check("超单笔上限被拒", "不超过" in (t8.get("error") or ""), t8.get("error", ""))

    pit = api2.post("/api/paper/init", {"start_u": 1000})
    check("创建纸面账户", pit.get("ok") is True)
    pst = api2.post("/api/paper/step")
    check("推进纸面账户（无新交易日应提示）",
          ("ok" in pst) or ("msg" in pst), str(pst.get("msg") or "")[:60])
    pp2 = api2.paper()
    check("纸面净值数据", pp2.get("ok") is True and "equity" in pp2,
          f"equity={len(pp2.get('equity') or [])} 点")

    # ---- 清理 ----
    conn = 账号.connect()
    row = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
    if row:
        uid = int(row["id"])
        conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM users WHERE id=?", (uid,))
        conn.commit()
        p = 用户库.db_path(uid)
        for suf in ("", "-wal", "-shm"):
            try:
                os.remove(p + suf)
            except FileNotFoundError:
                pass
    conn.close()
    check("清理临时用户", True, email)

    ok = sum(1 for _, c, _ in RESULTS if c)
    print(f"\n== {ok}/{len(RESULTS)} 通过 ==")
    return 0 if ok == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())

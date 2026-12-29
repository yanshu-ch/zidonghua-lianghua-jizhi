# -*- coding: utf-8 -*-
"""打印股票池全部标的的今日实时行情与市场状态。"""
import datetime
import sys

import 盯盘
import 汇率

cfg = 盯盘.load_cfg()
pool = cfg["股票池"]
codes = [盯盘.qt_code(it) for it in pool]
q = 盯盘.realtime(codes)
now = datetime.datetime.now()
print("现在:", now.strftime("%Y-%m-%d %H:%M:%S"), "（北京时间）")
print()
hdr = f"{'标的':<14}{'现价':>10}{'昨收':>10}{'涨跌':>9}{'今开':>10}{'最高':>10}{'最低':>10}  行情时间"
print(hdr)
print("-" * len(hdr))
for it in pool:
    c = 盯盘.qt_code(it)
    r = q.get(c) or q.get(c.replace("sh", "").replace("sz", "")) or {}
    if not r:
        print(f"{it['名称']}({it['代码']})  无数据")
        continue
    px, prev = r["price"], r["prev"]
    chg = (px / prev - 1) * 100 if prev else 0
    print(f"{it['名称']}({it['代码']})".ljust(14) +
          f"{px:>10.3f}{prev:>10.3f}{chg:>8.2f}%{r['open']:>10.3f}{r['high']:>10.3f}{r['low']:>10.3f}  {r['time']}")

print()
rates = 汇率.rates()
print(f"汇率：1 USD = {rates['USD']:.4f}u，1 HKD = {rates['HKD']:.4f}u")
for it in pool:
    r = q.get(盯盘.qt_code(it)) or {}
    if not r:
        continue
    ccy = {"A股": "u", "港股": " HKD", "美股": " USD"}.get(it["市场"], "u")
    rate_u = {"A股": 1.0, "港股": rates.get("HKD", 0.85),
              "美股": rates.get("USD", 7.1)}.get(it["市场"], 1.0)
    print(f"  {it['名称']}: {r['price']:.3f}{ccy} = {r['price']*rate_u:,.2f}u")

print()
wd = now.weekday()
hm = now.hour * 60 + now.minute
a_open = wd < 5 and (9 * 60 + 30 <= hm < 11 * 60 + 30 or 13 * 60 <= hm < 15 * 60)
a_call = wd < 5 and (9 * 60 + 15 <= hm < 9 * 60 + 25)
a_state = "集合竞价" if a_call else ("交易中" if a_open else "未开盘/休市")
us_open = (wd == 4 and hm >= 22 * 60 + 30) or (wd < 4 and hm < 5 * 60) or (wd == 5 and hm < 5 * 60)
print(f"A股：{a_state}（09:30 开盘，11:30-13:00 午休，15:00 收盘）")
print(f"美股：{'交易中' if us_open else '已收盘'}（冬令时 22:30-05:00，NVDA 盘中凌晨 5 点收盘）")

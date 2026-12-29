# -*- coding: utf-8 -*-
"""清空 trade 表（测试/演示数据），保留表结构。"""
import sys
from 历史库 import connect

conn = connect()
conn.execute("DELETE FROM trade")
conn.execute("DELETE FROM sqlite_sequence WHERE name='trade'")
conn.commit()
n = conn.execute("SELECT COUNT(*) FROM trade").fetchone()[0]
conn.close()
print("trade rows:", n)

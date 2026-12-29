# -*- coding: utf-8 -*-
"""两个静态页面里「见微」的替换（服务.py 从 页面\\首页.html / 学堂.html 读取正文）。

顺序：先处理带间隔号的组合，再处理全称，最后兜底。
执行前已备份到 .\备份（未包含在仓库）
"""
import io
import os

TARGETS = [
    r"./页面\首页.html",
    r"./页面\学堂.html",
]

RULES = [
    ("见微 · 市场学堂", "市场学堂"),
    ("见微 · 个人学习项目", "个人学习项目"),
    ("见微 · 策略回测练习台", "策略回测练习台"),
    ("见微技术笔记", "代码与回测练习"),
    ("关于见微", "关于本站"),
    ("见微", "代码与回测"),
]


def main():
    for path in TARGETS:
        if not os.path.exists(path):
            print("跳过（不存在）:", path)
            continue
        with io.open(path, "r", encoding="utf-8") as f:
            text = f.read()
        before = text.count("见微")
        for old, new in RULES:
            text = text.replace(old, new)
        after = text.count("见微")
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print("%-12s 见微 %d -> %d" % (os.path.basename(path), before, after))


if __name__ == "__main__":
    main()

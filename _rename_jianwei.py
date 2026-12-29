# -*- coding: utf-8 -*-
"""把站内「见微」品牌字样改成「代码与回测练习」（备案名）。

背景：2026-11-30 上午阿里云备案审核来电，说网站名称里含有真人姓名，
要求改名。用户已在备案后台把网站名改成「代码与回测练习」。
站内文案必须跟着改，否则管局核验时会以"网站名称与备案信息不一致"退回。

执行前已备份到 .\备份（未包含在仓库）
本脚本只做精确字符串替换，替换完打印剩余「见微」数量（应为 0）。
"""
import io
import os
import sys

SERVICE = r"./服务.py"
STUDY = r"./学习.py"
STUDY_EXT = r"./学习_扩展.py"
PUBLIC = r"./公开站\公开站.py"

# (文件, 原文, 新文) —— 顺序有意义，长的先替换
RULES_SERVICE = [
    ('"""见微 · 回测练习台：本地网页服务', '"""代码与回测练习：本地网页服务'),
    ('<title>见微技术笔记 · 备案办理中</title>', '<title>代码与回测练习 · 备案办理中</title>'),
    ('<h1>见微技术笔记</h1>', '<h1>代码与回测练习</h1>'),
    ('"/": ("见微技术笔记：个人学习站。', '"/": ("代码与回测练习：个人学习站。'),
    ('"/learn": ("见微 · 市场学堂：', '"/learn": ("市场学堂：'),
    ('"/trade": ("见微 · 回测练习台：', '"/trade": ("回测练习台：'),
    ('"登录见微技术笔记，继续你的回测练习。"', '"登录代码与回测练习，继续你的回测练习。"'),
    ('else "见微技术笔记"', 'else "代码与回测练习"'),
    ('content="见微技术笔记"', 'content="代码与回测练习"'),
    ('<title>见微 · 回测练习台</title>', '<title>回测练习台</title>'),
    ('<div class="brand">见微 <span>回测练习台</span></div>',
     '<div class="brand">代码与回测 <span>回测练习台</span></div>'),
    ('<b>关于见微</b>', '<b>关于本站</b>'),
    ('`见微 · 策略实验室回测`', '`代码与回测 · 策略实验室`'),
    ('<title>见微 · 登录</title>', '<title>代码与回测 · 登录</title>'),
    ("确认「见微」服务已启动（双击 见微.bat），再刷新重试",
     "确认服务已启动（双击桌面「代码与回测练习」快捷方式），再刷新重试"),
    ('print(f"见微回测练习台已启动', 'print(f"代码与回测练习已启动'),
]

RULES = {
    SERVICE: RULES_SERVICE,
    STUDY: [('"""见微 · 股市学堂：', '"""代码与回测练习 · 股市学堂：')],
    STUDY_EXT: [('"""见微 · 市场学堂：', '"""代码与回测练习 · 市场学堂：')],
    PUBLIC: [
        ('见微技术笔记 · 公开站', '代码与回测练习 · 公开站'),
        ('SITE_NAME = "见微技术笔记"', 'SITE_NAME = "代码与回测练习"'),
        ('<span class="brand">见微 <i>技术笔记</i></span>',
         '<span class="brand">代码与回测 <i>练习笔记</i></span>'),
        ('print("见微技术笔记 · 公开站")', 'print("代码与回测练习 · 公开站")'),
    ],
}


def main():
    total = 0
    for path, rules in RULES.items():
        if not os.path.exists(path):
            print("跳过（不存在）:", path)
            continue
        with io.open(path, "r", encoding="utf-8") as f:
            text = f.read()
        before = text.count("见微")
        for old, new in rules:
            cnt = text.count(old)
            if cnt == 0:
                print("  [警告] 未找到片段:", old[:40])
                continue
            text = text.replace(old, new)
            total += cnt
        after = text.count("见微")
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print("%-14s 见微 %d -> %d" % (os.path.basename(path), before, after))
    print("共替换片段数:", total)


if __name__ == "__main__":
    main()

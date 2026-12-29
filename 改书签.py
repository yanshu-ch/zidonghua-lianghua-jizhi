# -*- coding: utf-8 -*-
"""把 Edge 收藏栏里的“同竹顺”书签改成模拟研究台地址 http://127.0.0.1:8899/。"""
import glob
import json
import os
import shutil
import sys

EDGE = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "User Data")


def patch(path):
    if not os.path.isfile(path):
        return 0
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    n = 0

    def walk(node):
        nonlocal n
        if isinstance(node, dict):
            if node.get("name") == "同竹顺" and node.get("type") == "url":
                node["url"] = "http://127.0.0.1:8899/"
                n += 1
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    if n:
        shutil.copy2(path, path + ".bak_dsh2")
        data.pop("checksum", None)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    return n


total = 0
for p in glob.glob(os.path.join(EDGE, "*", "Bookmarks")):
    c = patch(p)
    total += c
    print(os.path.basename(os.path.dirname(p)), "patched:", c)
print("total:", total)
sys.exit(0 if total else 1)

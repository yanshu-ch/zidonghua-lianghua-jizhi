#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
代码与回测练习 · 公开站
====================

定位：**纯技术学习笔记**。只有文字和代码片段。
站内不包含市场数据、账户操作、分析工具或任何形式的计算服务。
这是为了和本机的练习模块彻底分离——后者只在本机运行，不上公网。

技术栈：只用 Python 标准库（http.server / pathlib / re），无第三方依赖。
启动：python 公开站.py [端口] [监听地址]
      默认 8900 / 127.0.0.1；部署到服务器时用 0.0.0.0
"""

import os
import re
import sys
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

BASE = Path(__file__).resolve().parent
ART_DIR = BASE / "文章"
PAGE_DIR = BASE / "页面"

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("JW_PORT", "8900"))
HOST = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("JW_HOST", "127.0.0.1")

SITE_NAME = "代码与回测练习"
SITE_DESC = "记录 Python、数据处理和网页开发的学习过程"
ICP_NO = "京ICP备00000000号"          # 备案通过后替换
POLICE_NO = ""                        # 公安联网备案号，通过后填
CONTACT = "sfdxcc50@gmail.com"       # 换成真实邮箱

# ---------------------------------------------------------------- markdown

def _inline(s: str) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2" rel="noopener">\1</a>', s)
    return s


def md_to_html(text: str) -> str:
    """极简 markdown：标题 / 段落 / 列表 / 引用 / 代码块 / 分隔线。"""
    out, buf, i = [], [], 0
    lines = text.splitlines()

    def flush():
        if buf:
            out.append("<p>" + "<br>".join(_inline(x) for x in buf) + "</p>")
            buf.clear()

    while i < len(lines):
        ln = lines[i]
        if ln.startswith("```"):
            flush()
            i += 1
            code = []
            while i < len(lines) and not lines[i].startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
            continue
        if ln.startswith("### "):
            flush(); out.append("<h3>" + _inline(ln[4:]) + "</h3>")
        elif ln.startswith("## "):
            flush(); out.append("<h2>" + _inline(ln[3:]) + "</h2>")
        elif ln.startswith("# "):
            flush(); out.append("<h1>" + _inline(ln[2:]) + "</h1>")
        elif ln.startswith("> "):
            flush(); out.append("<blockquote>" + _inline(ln[2:]) + "</blockquote>")
        elif re.match(r"^- ", ln):
            flush()
            items = []
            while i < len(lines) and re.match(r"^- ", lines[i]):
                items.append("<li>" + _inline(lines[i][2:]) + "</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue
        elif ln.strip() == "---":
            flush(); out.append("<hr>")
        elif ln.strip() == "":
            flush()
        else:
            buf.append(ln)
        i += 1
    flush()
    return "\n".join(out)


# ---------------------------------------------------------------- notes

def load_notes():
    notes = []
    if not ART_DIR.exists():
        return notes
    for p in ART_DIR.glob("*.md"):
        text = p.read_text(encoding="utf-8", errors="replace")
        title, date, tags = p.stem, "", []
        m = re.match(r"^(\d{4}-\d{2}-\d{2})-(.+)$", p.stem)
        if m:
            date, title = m.group(1), m.group(2)
        for ln in text.splitlines()[:8]:
            if ln.startswith("# ") and not title:
                title = ln[2:].strip()
            if ln.startswith("标签："):
                tags = [t.strip() for t in ln[3:].split(",") if t.strip()]
        if title == p.stem:
            for ln in text.splitlines():
                if ln.startswith("# "):
                    title = ln[2:].strip()
                    break
        # 正文里去掉开头的 # 标题行和「标签：」行（已在页头显示）
        keep = []
        dropped_h1 = False
        for ln in text.splitlines():
            if not dropped_h1 and ln.startswith("# "):
                dropped_h1 = True
                continue
            if ln.startswith("标签："):
                continue
            keep.append(ln)
        body = "\n".join(keep).lstrip("\n")

        notes.append({"slug": p.stem, "title": title, "date": date,
                      "tags": tags, "body": body, "path": p})
    notes.sort(key=lambda n: (n["date"], n["slug"]), reverse=True)
    return notes


_cache = {"stamp": None, "notes": []}


def notes():
    """按文章目录的文件时间戳缓存：增删改文章后自动重载，不需要重启进程。"""
    try:
        stamp_parts = []
        if ART_DIR.exists():
            stamp_parts.append(ART_DIR.stat().st_mtime)
            for p in ART_DIR.glob("*.md"):
                st = p.stat()
                stamp_parts.append(st.st_mtime)
                stamp_parts.append(st.st_size)
        stamp = tuple(stamp_parts)
    except OSError:
        stamp = ()
    if stamp != _cache["stamp"]:
        _cache["notes"] = load_notes()
        _cache["stamp"] = stamp
    return _cache["notes"]


def get_note(slug: str):
    for n in notes():
        if n["slug"] == slug:
            return n
    return None


# ---------------------------------------------------------------- layout

CSS = """
:root{--bg:#0d1117;--card:#161b22;--line:#21262d;--fg:#e6edf3;
      --dim:#8b949e;--green:#3fb950;--blue:#58a6ff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
     font:16px/1.75 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
a{color:var(--blue);text-decoration:none}
a:hover{text-decoration:underline}
header{border-bottom:1px solid var(--line);padding:14px 24px;
       display:flex;align-items:center;gap:22px;flex-wrap:wrap}
header .brand{font-weight:700;font-size:17px;color:var(--fg)}
header .brand i{color:var(--green);font-style:normal}
header nav{display:flex;gap:18px;font-size:15px}
header nav a{color:var(--dim)}
header nav a.on{color:var(--fg)}
main{max-width:760px;margin:0 auto;padding:40px 24px 80px}
h1{font-size:30px;line-height:1.35;margin:0 0 8px}
h2{font-size:21px;margin:38px 0 12px;padding-bottom:8px;
   border-bottom:1px solid var(--line)}
h3{font-size:17px;margin:26px 0 8px}
p{margin:14px 0}
code{background:#1f242c;padding:2px 6px;border-radius:4px;
     font-family:Consolas,Monaco,monospace;font-size:14px;color:#a5d6ff}
pre{background:#161b22;border:1px solid var(--line);border-radius:8px;
    padding:14px 16px;overflow-x:auto;margin:16px 0}
pre code{background:none;padding:0;color:#c9d1d9}
blockquote{margin:16px 0;padding:2px 16px;border-left:3px solid var(--green);color:var(--dim)}
ul{padding-left:22px}
li{margin:6px 0}
hr{border:0;border-top:1px solid var(--line);margin:32px 0}
.meta{color:var(--dim);font-size:14px;margin-bottom:28px}
.tag{display:inline-block;background:#1f2937;color:var(--dim);border-radius:999px;
     padding:1px 10px;font-size:12px;margin-right:6px}
.card{border:1px solid var(--line);border-radius:10px;padding:18px 20px;margin:14px 0;
      background:var(--card);display:block}
.card:hover{border-color:#30363d;text-decoration:none}
.card h3{margin:0 0 6px;font-size:17px;color:var(--fg)}
.card .d{color:var(--dim);font-size:13px}
.lead{color:var(--dim);font-size:17px}
footer{border-top:1px solid var(--line);margin-top:60px;padding:26px 24px 40px;
       color:var(--dim);font-size:13px;text-align:center;line-height:2}
footer a{color:var(--dim)}
"""


def layout(title: str, body: str, active: str = "", desc: str = "") -> str:
    nav = [("/", "首页"), ("/notes", "笔记"), ("/about", "关于")]
    links = "".join(
        '<a href="%s"%s>%s</a>' % (u, ' class="on"' if active == u else "", t)
        for u, t in nav
    )
    police = (" · " + POLICE_NO) if POLICE_NO else ""
    return f"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)} · {SITE_NAME}</title>
<meta name="description" content="{html.escape(desc or SITE_DESC)}">
<style>{CSS}</style>
</head><body>
<header>
  <span class="brand">代码与回测 <i>练习笔记</i></span>
  <nav>{links}</nav>
</header>
<main>{body}</main>
<footer>
  <div>{SITE_NAME} · 个人技术学习站点</div>
  <div>{html.escape(ICP_NO)}{police}</div>
  <div>联系：{html.escape(CONTACT)}</div>
</footer>
</body></html>"""


def page_home() -> str:
    intro = f"""
<p class="lead">{html.escape(SITE_DESC)}。</p>
<p>这个站点只放两类东西：<strong>写过的代码</strong>，和<strong>踩过的坑</strong>。
没有产品，没有服务，也不提供任何建议。</p>
<h2>最近更新</h2>
"""
    items = notes()[:8]
    if not items:
        intro += '<p class="lead">（还没有笔记）</p>'
    for n in items:
        tags = "".join('<span class="tag">%s</span>' % html.escape(t) for t in n["tags"][:3])
        intro += ('<a class="card" href="/note/%s"><h3>%s</h3>'
                  '<div class="d">%s　%s</div></a>') % (
            n["slug"], html.escape(n["title"]), html.escape(n["date"]), tags)
    return layout("首页", intro, active="/")


def page_notes() -> str:
    body = "<h1>全部笔记</h1><div class=\"meta\">共 %d 篇</div>" % len(notes())
    for n in notes():
        tags = "".join('<span class="tag">%s</span>' % html.escape(t) for t in n["tags"][:3])
        body += ('<a class="card" href="/note/%s"><h3>%s</h3>'
                 '<div class="d">%s　%s</div></a>') % (
            n["slug"], html.escape(n["title"]), html.escape(n["date"]), tags)
    return layout("笔记", body, active="/notes")


def page_note(n) -> str:
    tags = "".join('<span class="tag">%s</span>' % html.escape(t) for t in n["tags"])
    body = "<h1>%s</h1><div class=\"meta\">%s　%s</div>%s" % (
        html.escape(n["title"]), html.escape(n["date"]), tags, md_to_html(n["body"]))
    body += '<hr><p><a href="/notes">← 返回全部笔记</a></p>'
    return layout(n["title"], body, desc=n["title"])


def page_about() -> str:
    body = """
<h1>关于本站</h1>
<p class="lead">一个初中生的技术学习笔记。</p>
<h2>这是什么</h2>
<p>我在这里记录学习 Python、数据结构和网页开发的过程。每篇笔记都是我真写过、
真跑通过的代码，包括失败的版本。</p>
<h2>这也不是什么</h2>
<ul>
<li>不是教学机构，不卖课</li>
<li>不提供任何专业建议（法律、医疗、财务等专业问题都不提供）</li>
<li>不收集、不出售任何用户信息</li>
<li>没有广告，没有付费内容</li>
</ul>
<h2>关于内容</h2>
<p>笔记里的代码片段以学习和交流为目的。转载注明出处即可。</p>
<h2>联系</h2>
<p>有问题或发现错误，欢迎邮件：<strong>%s</strong></p>
""" % html.escape(CONTACT)
    return layout("关于", body, active="/about")


def page_simple(title: str, text: str) -> str:
    return layout(title, "<h1>%s</h1>%s" % (html.escape(title), md_to_html(text)))


def page_404() -> str:
    body = '<h1>页面不存在</h1><p class="lead">这个地址没有内容。</p><p><a href="/">回首页</a></p>'
    return layout("404", body)


# ---------------------------------------------------------------- server

class Handler(BaseHTTPRequestHandler):
    server_version = "JianweiNote/1.0"

    def _send(self, code: int, body: str, ctype: str = "text/html; charset=utf-8"):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        p = unquote(self.path.split("?")[0].rstrip("/") or "/")

        if p == "/":
            return self._send(200, page_home())
        if p == "/notes":
            return self._send(200, page_notes())
        if p.startswith("/note/"):
            n = get_note(p[6:])
            if n:
                return self._send(200, page_note(n))
            return self._send(404, page_404())
        if p == "/about":
            return self._send(200, page_about())
        if p == "/privacy":
            return self._send(200, page_simple("隐私说明", PRIVACY_MD))
        if p == "/terms":
            return self._send(200, page_simple("使用条款", TERMS_MD))
        if p == "/robots.txt":
            return self._send(200, "User-agent: *\nAllow: /\n", "text/plain; charset=utf-8")
        if p.startswith("/附件/"):
            f = (BASE / p.lstrip("/")).resolve()
            if str(f).startswith(str(BASE)) and f.is_file():
                data = f.read_bytes()
                ctype = "image/png" if f.suffix.lower() == ".png" else "application/octet-stream"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
        return self._send(404, page_404())

    def do_POST(self):
        self._send(405, "Method Not Allowed", "text/plain; charset=utf-8")

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))


PRIVACY_MD = """
本站不设置账号系统，不收集任何个人信息。

## 不收集什么
- 没有登录，没有注册，不需要手机号或邮箱
- 没有 Cookie 追踪，没有第三方统计代码
- 没有广告联盟

## 服务器日志
站点服务器会记录标准访问日志（IP、时间、请求路径），仅用于排查故障和防止攻击，
不做用户画像，不与任何第三方共享。

## 外部链接
文中链接指向的第三方站点有自己的隐私政策，本站不对其负责。

## 变更
本页更新时会在此处标注日期。
"""

TERMS_MD = """
本站是一个个人技术学习笔记站点，内容仅供学习交流。

## 内容性质
- 所有文章为个人学习记录，可能存在错误，不构成任何专业建议
- 代码示例请自行测试后再用于生产环境
- 转载注明出处即可，无需授权

## 禁止行为
- 不要利用本站内容从事任何违法活动
- 不要对本站发起自动化攻击或高频抓取

## 免责
因使用本站内容产生的任何后果，由使用者自行承担。
"""


def main():
    for d in (ART_DIR, PAGE_DIR):
        d.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print("代码与回测练习 · 公开站")
    print("监听 http://%s:%d/" % (HOST, PORT))
    print("笔记 %d 篇" % len(notes()))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("已停止")


if __name__ == "__main__":
    main()

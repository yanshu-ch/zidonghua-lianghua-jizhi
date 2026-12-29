# -*- coding: utf-8 -*-
"""代码与回测 · 桌面客户端（Tkinter）

和网页版共用同一个本地服务（默认 http://127.0.0.1:8899），功能对齐：
概览、今日行情、模拟买入/卖出、纸面账户、净值曲线。

用法：
    python 客户端.py
    python 客户端.py --base http://127.0.0.1:8899 --email you@example.com
"""
import argparse
import datetime
import http.cookiejar
import json
import subprocess
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
from tkinter import ttk

import ctypes

try:  # 让 Tk 和截图都用真实像素，避免 DPI 缩放错位
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import matplotlib

matplotlib.use("TkAgg")
matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

BG = "#0b0e14"
CARD = "#11151d"
BORDER = "#1f2733"
TXT = "#e5e7eb"
MUT = "#8b95a5"
ACC = "#0a84ff"
UP = "#ff6b6b"
DOWN = "#30d158"


def today():
    return datetime.date.today().isoformat()


class Api:
    """极简 HTTP 客户端，带 cookie，和网页版同一个后端。"""

    def __init__(self, base="http://127.0.0.1:8899"):
        self.base = base.rstrip("/")
        self.cj = http.cookiejar.CookieJar()
        self._started = False
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cj))

    def _req(self, path, payload=None):
        url = self.base + path
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with self.opener.open(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                return json.loads(body)
            except Exception:
                return {"error": body or f"HTTP {e.code}"}
        except urllib.error.URLError as e:
            if not self._started:  # 服务没开：尝试拉起一次
                self._started = True
                try:
                    subprocess.Popen(["wscript.exe", "//nologo", r"./启动服务.vbs"])
                    time.sleep(6)
                    return self._req(path, payload)
                except Exception:
                    pass
            return {"error": f"连不上服务（{e.reason}）：确认「代码与回测」服务已启动"}

    def get(self, path):
        return self._req(path)

    def post(self, path, payload=None):
        return self._req(path, payload or {})

    # ---- 业务 ----
    def login(self, email, password):
        return self.post("/api/auth/login", {"email": email, "password": password})

    def overview(self):
        return self.get("/api/overview")

    def quotes(self):
        return self.get("/api/quotes")

    def paper(self):
        return self.get("/api/paper")

    def paper_init(self, start_u=1000.0):
        return self.post("/api/paper/init", {"start_u": start_u})

    def paper_step(self):
        return self.post("/api/paper/step")

    def trade(self, payload):
        return self.post("/api/trade", payload)


class Card(tk.Frame):
    def __init__(self, master, title):
        super().__init__(master, bg=CARD, highlightbackground=BORDER,
                         highlightthickness=1, bd=0)
        self.k = tk.Label(self, text=title, bg=CARD, fg=MUT, font=("Microsoft YaHei UI", 10))
        self.k.pack(anchor="w", padx=16, pady=(14, 2))
        self.v = tk.Label(self, text="—", bg=CARD, fg=TXT, font=("Microsoft YaHei UI", 20, "bold"))
        self.v.pack(anchor="w", padx=16, pady=(0, 6))
        self.s = tk.Label(self, text="", bg=CARD, fg=MUT, font=("Microsoft YaHei UI", 9))
        self.s.pack(anchor="w", padx=16, pady=(0, 14))

    def set(self, value, sub=""):
        self.v.config(text=value)
        self.s.config(text=sub)


class App(tk.Tk):
    def __init__(self, api, auto_email=None, auto_pwd=None, start_tab=None, shot=None):
        super().__init__()
        self.api = api
        self.start_tab = start_tab
        self.shot = shot
        self.me = None
        self.symbols = []
        self.quotes = []
        self.paper = None
        self.title("代码与回测 · 客户端")
        self.geometry("1180x780+140+70")
        self.minsize(1080, 700)
        self.configure(bg=BG)
        self._style()
        self._build_login()
        if auto_email and auto_pwd:
            self.email_var.set(auto_email)
            self.pwd_var.set(auto_pwd)
            self.after(300, self.do_login)

    # ---------- 样式 ----------
    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("Treeview", background=CARD, fieldbackground=CARD,
                     foreground=TXT, rowheight=26, borderwidth=0,
                     font=("Microsoft YaHei UI", 10))
        st.configure("Treeview.Heading", background="#161b24", foreground=MUT,
                     relief="flat", font=("Microsoft YaHei UI", 9))
        st.map("Treeview", background=[("selected", "#1d3a5f")],
               foreground=[("selected", TXT)])
        st.configure("TNotebook", background=BG, borderwidth=0)
        st.configure("TCombobox", fieldbackground="#0d1219", background="#161b24",
                     foreground=TXT, arrowcolor=TXT, bordercolor=BORDER,
                     lightcolor=BORDER, darkcolor=BORDER, selectbackground="#0d1219",
                     selectforeground=TXT, padding=4)
        st.map("TCombobox", fieldbackground=[("readonly", "#0d1219")],
               foreground=[("readonly", TXT)], arrowcolor=[("readonly", TXT)])
        st.configure("TNotebook.Tab", background="#161b24", foreground=MUT,
                     padding=[16, 8], font=("Microsoft YaHei UI", 10))
        st.map("TNotebook.Tab", background=[("selected", "#1d2430")],
               foreground=[("selected", TXT)])

    def _btn(self, master, text, cmd, primary=True, width=14):
        return tk.Button(master, text=text, command=cmd,
                         bg=ACC if primary else "#1d2430",
                         fg="white" if primary else TXT,
                         activebackground="#0060d0" if primary else "#252d3a",
                         activeforeground="white", relief="flat", bd=0,
                         font=("Microsoft YaHei UI", 10, "bold" if primary else "normal"),
                         cursor="hand2", padx=14, pady=7, width=width)

    # ---------- 登录 ----------
    def _build_login(self):
        self.login = tk.Frame(self, bg=BG)
        self.login.pack(fill="both", expand=True)
        box = tk.Frame(self.login, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        box.place(relx=0.5, rely=0.46, anchor="center", width=420, height=380)
        tk.Label(box, text="代码与回测", bg=CARD, fg=TXT,
                 font=("Microsoft YaHei UI", 26, "bold")).pack(anchor="w", padx=34, pady=(30, 0))
        tk.Label(box, text="桌面客户端 · 和网页版同一个账本", bg=CARD, fg=MUT,
                 font=("Microsoft YaHei UI", 10)).pack(anchor="w", padx=34, pady=(4, 18))
        tk.Label(box, text="邮箱", bg=CARD, fg=MUT,
                 font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=34)
        self.email_var = tk.StringVar()
        tk.Entry(box, textvariable=self.email_var, bg="#0d1219", fg=TXT,
                 insertbackground=TXT, relief="flat",
                 font=("Microsoft YaHei UI", 11)).pack(fill="x", padx=34, pady=(4, 12), ipady=7)
        tk.Label(box, text="密码", bg=CARD, fg=MUT,
                 font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=34)
        self.pwd_var = tk.StringVar()
        self.pwd_entry = tk.Entry(box, textvariable=self.pwd_var, show="*", bg="#0d1219",
                                  fg=TXT, insertbackground=TXT, relief="flat",
                                  font=("Microsoft YaHei UI", 11))
        self.pwd_entry.pack(fill="x", padx=34, pady=(4, 6), ipady=7)
        self.pwd_entry.bind("<Return>", lambda e: self.do_login())
        self.eye = tk.Button(box, text="显示", command=self.toggle_pwd, bg="#1d2430",
                             fg=MUT, relief="flat", bd=0, font=("Microsoft YaHei UI", 8))
        self.eye.place(in_=self.pwd_entry, relx=1.0, rely=0.5, anchor="e", x=-6)
        self.login_msg = tk.Label(box, text="", bg=CARD, fg=UP, font=("Microsoft YaHei UI", 9),
                                  wraplength=350, justify="left")
        self.login_msg.pack(anchor="w", padx=34)
        self.login_btn = self._btn(box, "登 录", self.do_login, width=30)
        self.login_btn.pack(fill="x", padx=34, pady=(10, 8))
        tk.Label(box, text="支持 Gmail / QQ / Outlook / 163 / 126 / iCloud",
                 bg=CARD, fg=MUT, font=("Microsoft YaHei UI", 8)).pack(anchor="w", padx=34)

    def toggle_pwd(self):
        self.pwd_entry.config(show="" if self.pwd_entry.cget("show") else "*")

    def do_login(self):
        email, pwd = self.email_var.get().strip(), self.pwd_var.get()
        if not email or not pwd:
            self.login_msg.config(text="邮箱和密码都要填")
            return
        self.login_btn.config(state="disabled", text="登录中…")

        def work():
            r = self.api.login(email, pwd)
            self.after(0, lambda: self._login_done(r))

        threading.Thread(target=work, daemon=True).start()

    def _login_done(self, r):
        self.login_btn.config(state="normal", text="登 录")
        if not r.get("ok"):
            self.login_msg.config(text=r.get("error") or "登录失败")
            return
        self.me = r
        self.login.destroy()
        self._build_main()
        self.refresh_all()
        if self.shot:
            self.after(5000, lambda: self._capture(self.shot))

    # ---------- 主界面 ----------
    def _build_main(self):
        head = tk.Frame(self, bg="#0d1117", height=62)
        head.pack(fill="x")
        tk.Label(head, text="代码与回测", bg="#0d1117", fg=TXT,
                 font=("Microsoft YaHei UI", 18, "bold")).pack(side="left", padx=(20, 6), pady=12)
        tk.Label(head, text="桌面客户端", bg="#0d1117", fg=MUT,
                 font=("Microsoft YaHei UI", 9)).pack(side="left", pady=(20, 0))
        tk.Label(head, text=r_email(self.me), bg="#0d1117", fg=MUT,
                 font=("Microsoft YaHei UI", 9)).pack(side="left", padx=18, pady=(20, 0))
        self.head_total = tk.Label(head, text="总资产 —", bg="#0d1117", fg=TXT,
                                   font=("Microsoft YaHei UI", 12, "bold"))
        self.head_total.pack(side="right", padx=(0, 14), pady=12)
        b = tk.Button(head, text="刷新", command=self.refresh_all, bg="#1d2430", fg=TXT,
                      relief="flat", bd=0, font=("Microsoft YaHei UI", 9), cursor="hand2",
                      padx=12, pady=5)
        b.pack(side="right", padx=10)
        self.sync = tk.Label(head, text="", bg="#0d1117", fg=MUT,
                             font=("Microsoft YaHei UI", 8))
        self.sync.pack(side="right", padx=(0, 8))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=14, pady=12)
        self.tab_over = tk.Frame(nb, bg=BG)
        self.tab_trade = tk.Frame(nb, bg=BG)
        self.tab_paper = tk.Frame(nb, bg=BG)
        self.tab_curve = tk.Frame(nb, bg=BG)
        nb.add(self.tab_over, text="概览")
        nb.add(self.tab_trade, text="下单")
        nb.add(self.tab_paper, text="纸面账户")
        nb.add(self.tab_curve, text="净值曲线")
        self.nb = nb
        self._build_overview()
        self._build_trade()
        self._build_paper()
        self._build_curve()
        if self.start_tab is not None:
            nb.select(self.start_tab)

    def _build_overview(self):
        f = self.tab_over
        cards = tk.Frame(f, bg=BG)
        cards.pack(fill="x", pady=(2, 10))
        self.c_total = Card(cards, "总资产 (u)")
        self.c_cash = Card(cards, "现金 (u)")
        self.c_pos = Card(cards, "持仓市值 (u)")
        for c in (self.c_total, self.c_cash, self.c_pos):
            c.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.pos_title = tk.Label(f, text="持仓", bg=BG, fg=TXT,
                                  font=("Microsoft YaHei UI", 11, "bold"))
        self.pos_title.pack(anchor="w", pady=(6, 4))
        self.pos_tree = self._tree(f, ("标的", "名称", "份数", "市值u"), (150, 160, 140, 140), 5)
        tk.Label(f, text="今日行情", bg=BG, fg=TXT,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", pady=(14, 4))
        self.q_tree = self._tree(f, ("标的", "现价u", "原币", "涨跌", "今开", "最高", "最低", "行情时间"),
                                 (150, 110, 100, 90, 90, 90, 90, 200), 7)

    def _tree(self, master, cols, widths, height):
        wrap = tk.Frame(master, bg=CARD)
        wrap.pack(fill="x")
        tv = ttk.Treeview(wrap, columns=cols, show="headings", height=height)
        for c, w in zip(cols, widths):
            tv.heading(c, text=c)
            tv.column(c, width=w, anchor="w")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="x", expand=True)
        sb.pack(side="right", fill="y")
        return tv

    def _build_trade(self):
        f = self.tab_trade
        tk.Label(f, text="模拟练习（纯模拟，不涉及真实账户）", bg=BG, fg=TXT,
                 font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w", pady=(4, 10))
        self.trade_msg = tk.Label(f, text="", bg=BG, fg=MUT, wraplength=980, justify="left",
                                  font=("Microsoft YaHei UI", 10))
        self.trade_msg.pack(anchor="w", pady=(0, 10))

        row = tk.Frame(f, bg=BG)
        row.pack(fill="x")
        self._trade_buy(row)
        self._trade_sell(row)

    def _box(self, master, title):
        b = tk.Frame(master, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        b.pack(side="left", fill="both", expand=True, padx=(0, 12), pady=2)
        tk.Label(b, text=title, bg=CARD, fg=TXT,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", padx=16, pady=(12, 8))
        return b

    def _field(self, master, label, kind="entry", values=None, default=None, label_w=8):
        row = tk.Frame(master, bg=CARD)
        row.pack(fill="x", padx=16, pady=4)
        tk.Label(row, text=label, bg=CARD, fg=MUT, width=label_w, anchor="w",
                 font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(0, 8))
        if kind == "entry":
            w = tk.Entry(row, bg="#0d1219", fg=TXT, insertbackground=TXT, relief="flat",
                         highlightbackground=BORDER, highlightcolor=ACC, highlightthickness=1,
                         font=("Microsoft YaHei UI", 10))
        else:
            w = ttk.Combobox(row, values=values or [], state="readonly",
                             font=("Microsoft YaHei UI", 10))
            if default is not None:
                w.current(default)
        w.pack(side="left", fill="x", expand=True)
        return w

    def _trade_buy(self, master):
        b = self._box(master, "① 模拟买入")
        self.buy_sym = self._field(b, "标的", "combo", ["—"], 0)
        self.buy_amt = self._field(b, "金额 u")
        self._btn(b, "买入", self.do_buy, width=12).pack(anchor="e", padx=16, pady=10)

    def _trade_sell(self, master):
        b = self._box(master, "② 模拟卖出")
        self.sell_sym = self._field(b, "标的", "combo", ["—"], 0)
        self.sell_qty = self._field(b, "数量（份）")
        self._btn(b, "卖出", self.do_sell, width=12).pack(anchor="e", padx=16, pady=10)

    def _build_paper(self):
        f = self.tab_paper
        tk.Label(f, text="纸面账户", bg=BG, fg=TXT,
                 font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w", pady=(4, 8))
        self.paper_stats = tk.Frame(f, bg=BG)
        self.paper_stats.pack(fill="x")
        self.paper_msg = tk.Label(f, text="", bg=BG, fg=MUT, font=("Microsoft YaHei UI", 9))
        self.paper_msg.pack(anchor="w", pady=(6, 8))
        btns = tk.Frame(f, bg=BG)
        btns.pack(anchor="w", pady=(0, 10))
        self.btn_paper_init = self._btn(btns, "创建纸面账户（1000u）", self.do_paper_init, width=22)
        self.btn_paper_step = self._btn(btns, "立即推进一步", self.do_paper_step, width=16)
        self.btn_paper_init.pack_forget()
        self.btn_paper_step.pack(side="left", padx=(0, 10))
        tk.Label(f, text="成交记录", bg=BG, fg=TXT,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", pady=(4, 4))
        self.paper_tree = self._tree(f, ("日期", "动作", "标的", "价格", "数量", "金额u", "费用", "备注"),
                                     (100, 70, 150, 90, 110, 100, 80, 260), 9)

    def _build_curve(self):
        f = self.tab_curve
        bar = tk.Frame(f, bg=BG)
        bar.pack(fill="x", pady=(2, 6))
        tk.Label(bar, text="纸面账户净值曲线", bg=BG, fg=TXT,
                 font=("Microsoft YaHei UI", 12, "bold")).pack(side="left")
        tk.Label(bar, text="蓝线＝纸面净值 · 灰虚线＝等权买入持有", bg=BG, fg=MUT,
                 font=("Microsoft YaHei UI", 9)).pack(side="left", padx=14)
        self._btn(bar, "刷新", self.refresh_all, primary=False, width=8).pack(side="right")
        self.curve_msg = tk.Label(f, text="", bg=BG, fg=MUT, font=("Microsoft YaHei UI", 9))
        self.curve_msg.pack(anchor="w", pady=(2, 6))
        self.fig = Figure(figsize=(9.6, 4.4), dpi=100, facecolor=BG)
        self.ax = self.fig.add_subplot(111)
        self.ax.set_facecolor(BG)
        self.canvas = FigureCanvasTkAgg(self.fig, master=f)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self._draw_empty("加载中…")

    def _capture(self, path):
        self.deiconify()
        self.lift()
        self.attributes("-topmost", True)
        self.update()
        self.after(1500, lambda: self._grab(path))

    def _grab(self, path):
        try:
            import ctypes
            from ctypes import wintypes
            from PIL import ImageGrab
            self.update()
            hwnd = ctypes.windll.user32.GetAncestor(self.winfo_id(), 2)  # GA_ROOT
            rc = wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rc))
            x, y, w, h = rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top
            img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
            if img.getbbox() is None:
                img = ImageGrab.grab().crop((x, y, x + w, y + h))
            img.save(path)
            print("shot ->", path)
        finally:
            self.destroy()

    # ---------- 数据刷新 ----------
    def refresh_all(self):
        def work():
            ov = self.api.overview()
            qt = self.api.quotes()
            pp = self.api.paper()
            self.after(0, lambda: self._apply(ov, qt, pp))

        threading.Thread(target=work, daemon=True).start()

    def _apply(self, ov, qt, pp):
        if ov.get("error") == "未登录":
            return
        v = ov.get("valuation") or {}
        total = float(v.get("total_u") or 0)
        cash = float(v.get("cash_total_u") or 0)
        pos = float(v.get("pos_total_u") or 0)
        self.c_total.set(f"{total:,.2f} u", r_fx(total, ov.get("fx") or {}))
        self.c_cash.set(f"{cash:,.2f} u", "模拟额度（不可充值/提现）")
        self.c_pos.set(f"{pos:,.2f} u", f"{len(v.get('positions') or [])} 支持仓")
        self.head_total.config(text=f"总资产 {total:,.2f} u")
        self.sync.config(text=f"更新 {datetime.datetime.now():%H:%M:%S}")

        self.symbols = ov.get("symbols") or []
        names = [f"{s.get('symbol')} {s.get('name')}" for s in self.symbols]
        for cb in (self.buy_sym, self.sell_sym):
            cur = cb.get()
            cb.config(values=names or ["—"])
            if cur not in names:
                cb.current(0)

        self.pos_tree.delete(*self.pos_tree.get_children())
        for p in (v.get("positions") or []):
            self.pos_tree.insert("", "end", values=(
                p.get("symbol"), p.get("name") or "",
                f"{float(p.get('qty') or 0):.4f}",
                f"{float(p.get('value_u') or p.get('u') or 0):,.2f}"))

        self.quotes = (qt or {}).get("quotes") or []
        self.q_tree.delete(*self.q_tree.get_children())
        for q in self.quotes:
            chg = float(q.get("chg") or 0) * 100
            self.q_tree.insert("", "end", values=(
                f"{q.get('symbol')} {q.get('name') or ''}",
                f"{float(q.get('price_u') or 0):,.2f}",
                f"{float(q.get('price') or 0):,.3f} {q.get('currency') or ''}",
                f"{chg:+.2f}%",
                f"{float(q.get('open') or 0):,.3f}",
                f"{float(q.get('high') or 0):,.3f}",
                f"{float(q.get('low') or 0):,.3f}",
                q.get("time") or ""))

        self._apply_paper(pp)

    def _apply_paper(self, pp):
        self.paper = pp
        if pp.get("ok") is False:
            self._clear_paper_stats("还没有纸面账户")
            self.paper_msg.config(text="纸面跟踪是独立的模拟账户，不花真钱；点「创建纸面账户」开始")
            self.btn_paper_init.pack(side="left", padx=(0, 10))
            self.btn_paper_step.pack_forget()
            self.paper_tree.delete(*self.paper_tree.get_children())
            self._draw_empty("还没有纸面账户")
            return
        self.btn_paper_init.pack_forget()
        self.btn_paper_step.pack(side="left", padx=(0, 10))
        trades = pp.get("trades") or []
        stats = [
            ("虚拟本金", f"{float(pp.get('start_u') or 0):,.2f}u"),
            ("最新权益", f"{float(pp.get('total_u') or 0):,.2f}u"),
            ("纸面收益", f"{float(pp.get('ret') or 0)*100:+.2f}%"),
            ("等权基准", f"{float(pp.get('bench_ret') or 0)*100:+.2f}%"),
            ("超额", f"{(float(pp.get('ret') or 0)-float(pp.get('bench_ret') or 0))*100:+.2f}%"),
            ("现金", f"{float(pp.get('cash_u') or 0):,.2f}u"),
            ("成交笔数", f"{len(trades)} 笔"),
        ]
        self._clear_paper_stats()
        for i, (k, val) in enumerate(stats):
            cell = tk.Frame(self.paper_stats, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            cell.grid(row=0, column=i, padx=(0, 8), sticky="nsew")
            self.paper_stats.columnconfigure(i, weight=1)
            tk.Label(cell, text=k, bg=CARD, fg=MUT, font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=12, pady=(8, 0))
            tk.Label(cell, text=val, bg=CARD, fg=TXT, font=("Microsoft YaHei UI", 13, "bold")).pack(anchor="w", padx=12, pady=(0, 8))
        self.paper_msg.config(text=f"{pp.get('start_date')} 起 · 每 {pp.get('rebal')} 个交易日调仓 · 最近权益日 {pp.get('last_date')}")
        self.paper_tree.delete(*self.paper_tree.get_children())
        for t in reversed(trades):
            self.paper_tree.insert("", "end", values=(
                t.get("date"), t.get("action"), f"{t.get('symbol')} {t.get('name') or ''}",
                f"{float(t.get('price') or 0):.3f}", f"{float(t.get('qty') or 0):.4f}",
                f"{float(t.get('u_amount') or 0):,.2f}", f"{float(t.get('fee') or 0):.2f}",
                t.get("note") or ""))
        self._draw_curve(pp.get("equity") or [])

    def _clear_paper_stats(self, text=None):
        for w in self.paper_stats.winfo_children():
            w.destroy()
        if text:
            tk.Label(self.paper_stats, text=text, bg=CARD, fg=MUT,
                     font=("Microsoft YaHei UI", 11)).pack(anchor="w", padx=12, pady=12)

    # ---------- 图表 ----------
    def _draw_empty(self, msg):
        self.ax.clear()
        self.ax.set_facecolor(BG)
        self.ax.text(0.5, 0.5, msg, color=MUT, ha="center", va="center",
                     fontsize=11, transform=self.ax.transAxes)
        self.ax.set_axis_off()
        self.canvas.draw_idle()

    def _draw_curve(self, eq):
        if len(eq) < 2:
            self.curve_msg.config(text="净值点还不够：等下一个交易日自动推进后出现曲线")
            self._draw_empty("还没有足够的净值点")
            return
        xs = list(range(len(eq)))
        tot = [float(r.get("total_u") or 0) for r in eq]
        ben = [float(r.get("benchmark_u") or 0) for r in eq]
        self.ax.clear()
        self.ax.set_facecolor(BG)
        self.ax.plot(xs, ben, color="#94a3b8", lw=1.4, ls="--", label="等权买入持有")
        self.ax.plot(xs, tot, color="#4da3ff", lw=2.2, label="纸面净值")
        dates = [str(r.get("date")) for r in eq]
        n = len(xs)
        ticks = sorted(set([0, n // 4, n // 2, n * 3 // 4, n - 1]))
        self.ax.set_xticks(ticks)
        self.ax.set_xticklabels([dates[i] for i in ticks], fontsize=9, color=MUT)
        self.ax.tick_params(colors=MUT, labelsize=9)
        for sp in self.ax.spines.values():
            sp.set_color(BORDER)
        self.ax.grid(color="#1d2430", lw=0.8, ls="--")
        self.ax.legend(facecolor=CARD, edgecolor=BORDER, labelcolor=TXT, fontsize=9, loc="upper left")
        self.ax.set_ylabel("u", color=MUT)
        last = eq[-1]
        self.curve_msg.config(text=f"最新 {last.get('date')} · 纸面 {tot[-1]:,.2f}u · 基准 {ben[-1]:,.2f}u")
        self.canvas.draw_idle()

    # ---------- 操作 ----------
    def _do_post(self, fn, ok_msg):
        def work():
            try:
                r = fn()
            except Exception as e:  # noqa: BLE001
                r = {"error": str(e)}
            self.after(0, lambda: self._post_done(r, ok_msg))

        threading.Thread(target=work, daemon=True).start()

    def _post_done(self, r, ok_msg):
        if r.get("ok"):
            self.trade_msg.config(text=f"{ok_msg}：{r.get('message') or '成功'}", fg=DOWN)
        else:
            self.trade_msg.config(text=f"失败：{r.get('error') or r.get('msg') or '未知错误'}", fg=UP)
        self.refresh_all()

    def _num(self, s):
        try:
            return float(str(s).strip())
        except Exception:
            return None

    def do_buy(self):
        u = self._num(self.buy_amt.get())
        sym = (self.buy_sym.get() or "").split(" ")[0]
        if u is None or u <= 0 or not sym or sym == "—":
            self.trade_msg.config(text="标的和金额都要填对", fg=UP)
            return
        payload = {"action": "买入", "symbol": sym, "u": u}
        self._do_post(lambda: self.api.trade(payload), "模拟买入成功")

    def do_sell(self):
        qty = self._num(self.sell_qty.get())
        sym = (self.sell_sym.get() or "").split(" ")[0]
        if qty is None or qty <= 0 or not sym or sym == "—":
            self.trade_msg.config(text="标的和数量都要填对", fg=UP)
            return
        payload = {"action": "卖出", "symbol": sym, "qty": qty}
        self._do_post(lambda: self.api.trade(payload), "模拟卖出成功")

    def do_paper_init(self):
        self._do_post(lambda: self.api.paper_init(1000), "纸面账户已创建")

    def do_paper_step(self):
        self._do_post(lambda: self.api.paper_step(), "推进结果")


def r_email(me):
    plan = me.get("plan_name") or {"free": "免费版", "pro": "Pro"}.get(me.get("plan"), me.get("plan") or "")
    return f"{me.get('email')} · {plan}"


def r_fx(total_u, fx):
    usd = (fx or {}).get("USD") or 0
    hkd = (fx or {}).get("HKD") or 0
    if not usd:
        return ""
    try:
        return f"≈ ${total_u/usd:,.2f} / HK${total_u/hkd:,.2f}"
    except Exception:
        return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8899")
    ap.add_argument("--email", default=None)
    ap.add_argument("--password", default=None)
    ap.add_argument("--tab", default=None, choices=["over", "trade", "paper", "curve"])
    ap.add_argument("--shot", default=None)
    a = ap.parse_args()
    tab = {"over": 0, "trade": 1, "paper": 2, "curve": 3}.get(a.tab or "", None)
    app = App(Api(a.base), a.email, a.password, start_tab=tab, shot=a.shot)
    app.mainloop()


if __name__ == "__main__":
    main()

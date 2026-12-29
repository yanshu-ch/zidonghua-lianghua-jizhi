# -*- coding: utf-8 -*-
"""代码与回测 · 账号系统：注册 / 登录 / 套餐。

单文件 SQLite（数据/账号.db），不依赖第三方库。
- 密码：hashlib.scrypt + 每用户随机盐，永不存明文
- 会话：随机 token 存 sessions 表，7 天过期，放 HttpOnly Cookie
- 套餐：free / pro，plan_expire 到期自动视为 free（读取时判断）

命令行：
  python 账号.py add <邮箱> <密码>        # 建号
  python 账号.py plan <邮箱> pro 365      # 加 Pro 365 天
  python 账号.py list                     # 看所有账号

开发者账号可用 `python 账号.py dev <邮箱> <密码>` 本地创建；公开页面不自动生成账号。
"""
import datetime
import hashlib
import re
import os
import secrets
import sqlite3
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "数据")
DB_PATH = os.path.join(DATA, "账号.db")

SESSION_DAYS = 7
PLANS = {"free": "免费版", "pro": "Pro"}


def connect():
    os.makedirs(DATA, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(conn=None):
    conn = conn or connect()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            pass_salt TEXT NOT NULL,
            pass_hash TEXT NOT NULL,
            plan TEXT NOT NULL DEFAULT 'free',
            plan_expire TEXT,
            is_dev INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions(
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            expire_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
        CREATE TABLE IF NOT EXISTS login_fail(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            email TEXT,
            ip TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_login_fail_ts ON login_fail(ts);
        """
    )
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    if "is_dev" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN is_dev INTEGER NOT NULL DEFAULT 0")
    if "disabled" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0")
    conn.commit()
    return conn


def _now():
    return datetime.datetime.now()


def _iso(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _hash(password, salt_hex):
    salt = bytes.fromhex(salt_hex)
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1).hex()


EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def normalize_email(email):
    """统一小写去空格；顺手接受全角＠和常见的中文输入法误输入。"""
    e = (email or "").strip().lower().replace("＠", "@").replace("。", ".")
    return e


def register(email, password):
    email = normalize_email(email)
    if not EMAIL_RE.match(email):
        raise ValueError("邮箱格式不对，比如 xxx@gmail.com / xxx@qq.com / xxx@outlook.com")
    if len(password or "") < 6:
        raise ValueError("密码至少 6 位")
    conn = connect()
    init_db(conn)
    if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
        conn.close()
        raise ValueError("这个邮箱已经注册过了")
    salt = secrets.token_hex(16)
    conn.execute(
        "INSERT INTO users(email,pass_salt,pass_hash,plan,created_at) VALUES(?,?,?,'free',?)",
        (email, salt, _hash(password, salt), _iso(_now())),
    )
    conn.commit()
    uid = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()["id"]
    conn.close()
    return uid


def login(email, password):
    """登录；邮箱里的 1→l、0→o 这类形近误输入会自动纠正（返回纠正后的邮箱）。"""
    email = normalize_email(email).replace(" ", "")
    conn = connect()
    init_db(conn)
    row = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    fixed = ""
    if not row and any(ch in email for ch in "10"):
        cand = email.replace("1", "l").replace("0", "o")
        if cand != email:
            row = conn.execute("SELECT * FROM users WHERE email=?", (cand,)).fetchone()
            if row:
                fixed = cand
    if row and int(row["disabled"] or 0):
        conn.close()
        raise ValueError("该账号已停用")
    if not row or _hash(password or "", row["pass_salt"]) != row["pass_hash"]:
        conn.close()
        raise ValueError("邮箱或密码不对")
    token = secrets.token_urlsafe(32)
    now = _now()
    conn.execute(
        "INSERT INTO sessions(token,user_id,created_at,expire_at) VALUES(?,?,?,?)",
        (token, row["id"], _iso(now), _iso(now + datetime.timedelta(days=SESSION_DAYS))),
    )
    conn.execute("DELETE FROM sessions WHERE expire_at < ?", (_iso(now),))
    conn.commit()
    conn.close()
    return token, fixed


RATE_WINDOW_SEC = 600
RATE_MAX_FAILS = 5
REG_WINDOW_SEC = 3600
REG_MAX = 10


def _count_recent(email, ip, window_sec):
    conn = connect()
    init_db(conn)
    since = _iso(_now() - datetime.timedelta(seconds=window_sec))
    n = conn.execute(
        "SELECT COUNT(*) c FROM login_fail WHERE ts>=? AND (email=? OR (ip<>'' AND ip=?))",
        (since, email or "", ip or ""),
    ).fetchone()["c"]
    conn.close()
    return int(n)


def note_login_fail(email, ip=""):
    conn = connect()
    init_db(conn)
    conn.execute("INSERT INTO login_fail(ts,email,ip) VALUES(?,?,?)",
                 (_iso(_now()), (email or "").lower(), ip or ""))
    conn.execute("DELETE FROM login_fail WHERE ts < ?",
                 (_iso(_now() - datetime.timedelta(days=2)),))
    conn.commit()
    conn.close()


def login_blocked(email, ip=""):
    return _count_recent((email or "").lower(), ip, RATE_WINDOW_SEC) >= RATE_MAX_FAILS


def clear_login_fail(email, ip=""):
    conn = connect()
    init_db(conn)
    conn.execute("DELETE FROM login_fail WHERE email=? OR (ip<>'' AND ip=?)",
                 ((email or "").lower(), ip or ""))
    conn.commit()
    conn.close()


def register_blocked(ip=""):
    return _count_recent("#reg", ip, REG_WINDOW_SEC) >= REG_MAX


def note_register(ip=""):
    note_login_fail("#reg", ip)


def set_disabled(email, disabled=True):
    conn = connect()
    init_db(conn)
    conn.execute("UPDATE users SET disabled=? WHERE email=?",
                 (1 if disabled else 0, normalize_email(email)))
    conn.commit()
    conn.close()


def logout(token):
    if not token:
        return
    conn = connect()
    init_db(conn)
    conn.execute("DELETE FROM sessions WHERE token=?", (token,))
    conn.commit()
    conn.close()


def user_by_token(token):
    """返回 dict(email, plan, plan_expire, is_pro) 或 None。"""
    if not token:
        return None
    conn = connect()
    init_db(conn)
    row = conn.execute(
        "SELECT u.*, s.expire_at FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?",
        (token,),
    ).fetchone()
    conn.close()
    if not row:
        return None
    if row["expire_at"] < _iso(_now()):
        return None
    is_dev = bool(row["is_dev"])
    expire = row["plan_expire"]
    permanent = is_dev or ((row["plan"] == "pro") and not expire)
    is_pro = permanent or ((row["plan"] == "pro") and expire >= _iso(_now()))
    return {
        "id": row["id"],
        "email": row["email"],
        "plan": "pro" if is_pro else "free",
        "plan_name": "开发者 · 永久 Pro" if is_dev else ("Pro" if is_pro else "免费版"),
        "plan_expire": None if permanent else (expire if is_pro else None),
        "is_pro": is_pro,
        "is_dev": is_dev,
        "permanent": permanent,
    }


def set_plan(email, plan="pro", days=365):
    """给账号开套餐（days=0 表示永久）。"""
    conn = connect()
    init_db(conn)
    row = conn.execute("SELECT * FROM users WHERE email=?", ((email or "").strip().lower(),)).fetchone()
    if not row:
        conn.close()
        raise ValueError("没有这个账号")
    if row["is_dev"]:
        conn.close()
        return  # 开发者号永远是永久 Pro，不接受改套餐
    if plan == "free":
        conn.execute("UPDATE users SET plan='free', plan_expire=NULL WHERE id=?", (row["id"],))
    else:
        base = _now()
        cur = row["plan_expire"]
        if row["plan"] == "pro" and cur:
            try:
                base = max(base, datetime.datetime.strptime(cur, "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                pass
        expire = None if not days else _iso(base + datetime.timedelta(days=int(days)))
        conn.execute("UPDATE users SET plan='pro', plan_expire=? WHERE id=?", (expire, row["id"]))
    conn.commit()
    conn.close()


def mark_dev(email, dev=True):
    """把账号标成开发者（永久 Pro，不受套餐到期影响）。"""
    conn = connect()
    init_db(conn)
    row = conn.execute("SELECT * FROM users WHERE email=?", ((email or "").strip().lower(),)).fetchone()
    if not row:
        conn.close()
        raise ValueError("没有这个账号")
    if dev:
        conn.execute("UPDATE users SET is_dev=1, plan='pro', plan_expire=NULL WHERE id=?", (row["id"],))
    else:
        conn.execute("UPDATE users SET is_dev=0 WHERE id=?", (row["id"],))
    conn.commit()
    conn.close()


def list_users():
    conn = connect()
    init_db(conn)
    rows = conn.execute("SELECT id,email,plan,plan_expire,created_at FROM users ORDER BY id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    cmd = argv[1]
    try:
        if cmd == "add" and len(argv) >= 4:
            uid = register(argv[2], argv[3])
            print(f"已建号 #{uid}：{argv[2]}")
        elif cmd == "plan" and len(argv) >= 4:
            days = int(argv[4]) if len(argv) >= 5 else 365
            set_plan(argv[2], argv[3], days)
            print(f"{argv[2]} → {argv[3]} {days} 天")
        elif cmd == "dev" and len(argv) >= 3:
            mark_dev(argv[2], True)
            print(f"{argv[2]} → 开发者（永久 Pro）")
        elif cmd == "disable" and len(argv) >= 3:
            set_disabled(argv[2], True)
            print(f"{argv[2]} → 已停用")
        elif cmd == "enable" and len(argv) >= 3:
            set_disabled(argv[2], False)
            print(f"{argv[2]} → 已启用")
        elif cmd == "list":
            for u in list_users():
                print(u)
        else:
            print(__doc__)
            return 1
    except ValueError as e:
        print("错误：", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

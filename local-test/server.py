"""衡策 · 本地测试版网站（只用 Python 标准库，Windows / macOS / Linux 均可直接运行）。

启动：python server.py      然后浏览器打开 http://127.0.0.1:8765
配置：config.local.ini（管理员邮箱、可选的模型密钥），或同名环境变量。
只监听本机 127.0.0.1，不对外暴露。
"""
from __future__ import annotations

import configparser
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from hengce_core import gap as gapmod  # noqa: E402
from hengce_core.rag import KnowledgeIndex, question_type  # noqa: E402

CST = timezone(timedelta(hours=8))  # 北京时间（固定偏移，Windows 无需 tzdata）
TRIAL_DAYS = 7
PLANS = {
    "free": {"label": "免费试用", "daily": 30},
    "pro": {"label": "专业版", "daily": 300},
}
SESSION_DAYS = 14
BANNED = (("工小财", "衡策"), ("中国工商银行", "某国有大行"), ("工商银行", "某国有大行"), ("工行", "某国有大行"), ("ICBC", "某国有大行"), ("icbc", "某国有大行"))

# ---------------------------------------------------------------- config

def load_config() -> dict:
    cp = configparser.ConfigParser()
    cp.read(ROOT / "config.local.ini", encoding="utf-8")

    def get(section, key, env, default=""):
        return (os.environ.get(env) or cp.get(section, key, fallback=default) or default).strip()

    admins = get("admin", "emails", "HENGCE_ADMIN_EMAILS")
    llm_key = get("llm", "api_key", "ZHIPU_API_KEY") or os.environ.get("OPENAI_API_KEY", "").strip()
    base = get("llm", "base_url", "LLM_BASE_URL", "https://open.bigmodel.cn/api/paas/v4")
    if not os.environ.get("ZHIPU_API_KEY") and not cp.get("llm", "api_key", fallback="") and os.environ.get("OPENAI_API_KEY"):
        base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
    return {
        "admins": {e.strip().lower() for e in re.split(r"[,;\s]+", admins) if e.strip()},
        "llm_key": "" if get("llm", "enabled", "HENGCE_LLM", "on").lower() in ("off", "0", "false", "no") else llm_key,
        "llm_base": base.rstrip("/"),
        "llm_model": get("llm", "model", "LLM_MODEL", "glm-5.3-flash"),
        "port": int(os.environ.get("PORT") or get("server", "port", "HENGCE_PORT", "8765")),
        "host": (os.environ.get("HENGCE_HOST") or ("0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")).strip(),
        "db": get("server", "db", "HENGCE_DB", str(ROOT / "data" / "hengce.db")),
    }


CFG = load_config()
KB = KnowledgeIndex(ROOT / "kb" / "md")
MANIFEST = json.loads((ROOT / "kb" / "manifest.json").read_text(encoding="utf-8"))
PRODUCTS = {m["product_name"]: m for m in MANIFEST}
FREE_PRODUCTS = set(PRODUCTS)  # 免费版：只开放这 30 款
WEB = ROOT / "web"

# ---------------------------------------------------------------- db

_local = threading.local()
_write_lock = threading.Lock()


def db() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        Path(CFG["db"]).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(CFG["db"], timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        _local.conn = conn
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, pw_salt TEXT NOT NULL, pw_hash TEXT NOT NULL,
  method TEXT NOT NULL DEFAULT 'email', plan TEXT NOT NULL DEFAULT 'free', plan_until TEXT,
  created_at TEXT NOT NULL, trial_ends TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL, ts TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS usage_day ON usage(user_id, day);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, day TEXT NOT NULL, visitor TEXT, user_id INTEGER,
  kind TEXT NOT NULL, name TEXT NOT NULL, detail TEXT);
CREATE INDEX IF NOT EXISTS events_day ON events(day);
CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, user_id INTEGER, amount_cny INTEGER NOT NULL, period TEXT, ts TEXT NOT NULL);
"""


def now() -> datetime:
    return datetime.now(CST)


def today() -> str:
    return now().strftime("%Y-%m-%d")


def hash_pw(password: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 240_000)
    return salt.hex(), digest.hex()


def event(visitor, user_id, kind, name, detail=""):
    db().execute("INSERT INTO events(ts,day,visitor,user_id,kind,name,detail) VALUES(?,?,?,?,?,?,?)",
                 (now().isoformat(timespec="seconds"), today(), visitor, user_id, kind, name, detail[:120]))


def clean(text: str) -> str:
    for bad, good in BANNED:
        text = text.replace(bad, good)
    return text

# ---------------------------------------------------------------- llm

def llm_answer(question: str, hits) -> str | None:
    if not CFG["llm_key"]:
        return None
    ctx = "\n\n".join(f"[{i}] 《{p.product}》{p.doctype}｜{p.section}\n{p.excerpt(1500)}" for i, (_, p) in enumerate(hits, 1))
    system = ("你是「衡策」保险条款查询助手。只能依据下面编号的条款/说明书段落回答，每个事实后用 [1][2] 标注出处编号；"
              "段落里没有的信息就直接说“资料原文未载明”，不要猜测。用简体中文，条理清楚，300 字以内。"
              "不做投保推荐，不承诺收益，不提任何银行或第三方机构名称。")
    body = {"model": CFG["llm_model"], "temperature": 0.2,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": f"问题：{question}\n\n资料段落：\n{ctx}"}]}
    req = urllib.request.Request(CFG["llm_base"] + "/chat/completions", data=json.dumps(body).encode("utf-8"),
                                 headers={"Authorization": "Bearer " + CFG["llm_key"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.load(resp)
        return (data["choices"][0]["message"]["content"] or "").strip() or None
    except Exception as exc:  # 不打印密钥，只记录错误类型
        print(f"[llm] 调用失败：{type(exc).__name__}，改为直接展示原文段落", file=sys.stderr)
        return None

# ---------------------------------------------------------------- handler

class Handler(BaseHTTPRequestHandler):
    server_version = "HengceLocal/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    # ---- helpers
    def cookies(self) -> cookies.SimpleCookie:
        c = cookies.SimpleCookie()
        try:
            c.load(self.headers.get("Cookie", ""))
        except cookies.CookieError:
            pass
        return c

    def visitor(self) -> str:
        c = self.cookies()
        if "hc_vid" in c and re.fullmatch(r"[0-9a-f]{24}", c["hc_vid"].value):
            return c["hc_vid"].value
        if not hasattr(self, "_new_vid"):
            self._new_vid = secrets.token_hex(12)
        return self._new_vid

    def user(self):
        if hasattr(self, "_user"):
            return self._user
        self._user = None
        c = self.cookies()
        if "hc_sess" in c:
            th = hashlib.sha256(c["hc_sess"].value.encode()).hexdigest()
            row = db().execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>?",
                               (th, now().isoformat())).fetchone()
            self._user = row
        return self._user

    def is_admin(self, u) -> bool:
        return bool(u) and u["email"].lower() in CFG["admins"]

    def send(self, status: int, body: bytes, ctype: str, extra: list[tuple[str, str]] | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        if hasattr(self, "_new_vid"):
            self.send_header("Set-Cookie", f"hc_vid={self._new_vid}; Path=/; Max-Age=31536000; SameSite=Lax; HttpOnly")
        for k, v in extra or []:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, status: int, obj: dict, extra=None):
        self.send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", extra)

    def page(self, name: str, status: int = 200):
        self.send(status, (WEB / name).read_bytes(), "text/html; charset=utf-8")

    def redirect(self, to: str):
        self.send(302, b"", "text/plain", [("Location", to)])

    def body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20000:
            return {}
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return {}

    # ---- routing
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        u = self.user()
        vid = self.visitor()
        uid = u["id"] if u else None
        if path == "/api/meta":
            return self.json(200, {"ok": True, "name": "衡策", "product_count": len(PRODUCTS)})
        if path == "/":
            event(vid, uid, "page", "首页介绍")
            return self.page("index.html")
        if path in ("/login", "/register"):
            event(vid, uid, "page", "注册页" if path == "/register" else "登录页")
            return self.page("login.html")
        if path == "/app":
            if not u:
                return self.redirect("/login?next=/app")
            event(vid, uid, "page", "工作台")
            return self.page("app.html")
        if path == "/admin":
            if not u:
                return self.redirect("/login?next=/admin")
            if not self.is_admin(u):
                return self.page("forbidden.html", 403)
            return self.page("admin.html")
        if path == "/api/me":
            return self.json(200, self.me(u))
        if path == "/api/products":
            if not u:
                return self.json(401, {"ok": False, "error": "login_required", "message": "请先登录。"})
            allowed = self.allowed(u)
            items = [{"name": m["product_name"], "insurer": m["insurer"], "category": m["category"], "id": m["product_id"]}
                     for m in MANIFEST if m["product_name"] in allowed]
            return self.json(200, {"ok": True, "products": items})
        if path == "/api/admin/stats":
            if not u:
                return self.json(401, {"ok": False, "error": "login_required"})
            if not self.is_admin(u):
                return self.json(403, {"ok": False, "error": "forbidden", "message": "仅管理员可查看。"})
            q = parse_qs(urlparse(self.path).query)
            return self.json(200, admin_stats((q.get("range") or ["7d"])[0]))
        if path == "/favicon.ico":
            return self.send(204, b"", "image/x-icon")
        self.send(404, "页面不存在".encode("utf-8"), "text/plain; charset=utf-8")

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/")
        # 简单 CSRF 防护：只接受同源 JSON 请求
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.json(415, {"ok": False, "message": "只接受 JSON 请求"})
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            return self.json(403, {"ok": False, "message": "来源不允许"})
        data = self.body()
        routes = {"/api/register": self.register, "/api/login": self.login, "/api/logout": self.logout,
                  "/api/track": self.track, "/api/chat": self.chat, "/api/advisor-gap": self.advisor_gap}
        fn = routes.get(path)
        if not fn:
            return self.json(404, {"ok": False, "message": "接口不存在"})
        return fn(data)

    # ---- account
    def me(self, u) -> dict:
        if not u:
            return {"logged_in": False}
        st = self.status(u)
        return {"logged_in": True, "email": u["email"], "is_admin": self.is_admin(u), **st}

    def status(self, u) -> dict:
        plan = u["plan"] if u["plan"] in PLANS else "free"
        if plan == "pro" and u["plan_until"] and u["plan_until"] < now().isoformat():
            plan = "free"
        trial_ends = datetime.fromisoformat(u["trial_ends"])
        expired = plan == "free" and now() >= trial_ends
        used = db().execute("SELECT COUNT(*) FROM usage WHERE user_id=? AND day=?", (u["id"], today())).fetchone()[0]
        left_days = max(0, (trial_ends - now()).total_seconds()) / 86400
        return {"plan": plan, "plan_label": PLANS[plan]["label"], "trial_ends": trial_ends.strftime("%Y-%m-%d %H:%M"),
                "trial_days_left": int(left_days + 0.999) if not expired else 0, "trial_expired": expired,
                "used_today": used, "daily_limit": PLANS[plan]["daily"],
                "product_count": len(self.allowed(u))}

    def allowed(self, u) -> set[str]:
        return set(PRODUCTS) if (u and u["plan"] == "pro") else FREE_PRODUCTS

    def start_session(self, user_id: int) -> list[tuple[str, str]]:
        token = secrets.token_urlsafe(32)
        db().execute("INSERT INTO sessions VALUES(?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), user_id,
                                                           (now() + timedelta(days=SESSION_DAYS)).isoformat()))
        return [("Set-Cookie", f"hc_sess={token}; Path=/; Max-Age={SESSION_DAYS * 86400}; SameSite=Lax; HttpOnly")]

    def register(self, d):
        email = str(d.get("email", "")).strip().lower()
        pw = str(d.get("password", ""))
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 120:
            return self.json(400, {"ok": False, "message": "请输入有效的邮箱地址。"})
        if len(pw) < 8 or len(pw) > 128:
            return self.json(400, {"ok": False, "message": "密码至少 8 位。"})
        salt, h = hash_pw(pw)
        created = now()
        with _write_lock:
            try:
                cur = db().execute("INSERT INTO users(email,pw_salt,pw_hash,created_at,trial_ends) VALUES(?,?,?,?,?)",
                                   (email, salt, h, created.isoformat(timespec="seconds"),
                                    (created + timedelta(days=TRIAL_DAYS)).isoformat(timespec="seconds")))
            except sqlite3.IntegrityError:
                return self.json(409, {"ok": False, "message": "这个邮箱已注册，请直接登录。"})
        event(self.visitor(), cur.lastrowid, "funnel", "完成注册")
        return self.json(200, {"ok": True, "message": "注册成功，7 天免费试用已开始。"}, self.start_session(cur.lastrowid))

    def login(self, d):
        email = str(d.get("email", "")).strip().lower()
        row = db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if row:
            _, h = hash_pw(str(d.get("password", "")), bytes.fromhex(row["pw_salt"]))
            if hmac.compare_digest(h, row["pw_hash"]):
                event(self.visitor(), row["id"], "funnel", "登录")
                return self.json(200, {"ok": True}, self.start_session(row["id"]))
        else:
            hash_pw("x" * 8)  # 时间均衡
        return self.json(401, {"ok": False, "message": "邮箱或密码不正确。"})

    def logout(self, d):
        c = self.cookies()
        if "hc_sess" in c:
            db().execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(c["hc_sess"].value.encode()).hexdigest(),))
        return self.json(200, {"ok": True}, [("Set-Cookie", "hc_sess=; Path=/; Max-Age=0; SameSite=Lax; HttpOnly")])

    def track(self, d):
        names = {"pricing_view": "定价区", "pro_click": "付费页（点击开通专业版）", "free_cta": "点击免费注册"}
        name = names.get(str(d.get("name")))
        if name:
            u = self.user()
            event(self.visitor(), u["id"] if u else None, "page", name)
        return self.json(200, {"ok": True})

    # ---- gate: login + trial + daily quota (server side)
    def gate(self, kind: str):
        u = self.user()
        if not u:
            self.json(401, {"ok": False, "error": "login_required", "message": "请先登录或注册后再使用问答和测算。"})
            return None
        with _write_lock:
            st = self.status(u)
            if st["trial_expired"]:
                self.json(403, {"ok": False, "error": "trial_expired",
                                "message": f"7 天免费试用已于 {st['trial_ends']}（北京时间）到期。专业版即将开放，开放后可升级继续使用。"})
                return None
            if st["used_today"] >= st["daily_limit"]:
                self.json(429, {"ok": False, "error": "daily_limit",
                                "message": f"今天的 {st['daily_limit']} 次已用完（问答和测算合计），明天 00:00（北京时间）恢复。",
                                "used_today": st["used_today"], "daily_limit": st["daily_limit"]})
                return None
            db().execute("INSERT INTO usage(user_id,day,kind,ts) VALUES(?,?,?,?)", (u["id"], today(), kind, now().isoformat()))
        return u

    def chat(self, d):
        q = str(d.get("question", "")).strip()[:500]
        if not self.user():
            return self.gate("chat")
        if len(q) < 2:
            return self.json(400, {"ok": False, "message": "请输入问题。"})
        u = self.gate("chat")
        if not u:
            return
        allowed = self.allowed(u)
        res = KB.search(q, top_k=4, allowed=allowed)
        hits = res["hits"]
        passages = []
        for i, (score, p) in enumerate(hits, 1):
            m = PRODUCTS.get(p.product, {})
            url = m.get("manual_url") if p.doctype == "产品说明书" else m.get("clause_url")
            passages.append({"n": i, "product": p.product, "insurer": m.get("insurer", ""), "doctype": p.doctype,
                             "section": p.section, "excerpt": clean(p.excerpt(700)), "url": url or "", "score": round(score, 2)})
        notes = []
        if not res["product"]:
            notes.append(f"没有识别到具体产品名称。{PLANS[u['plan']]['label']}可查询 {len(allowed)} 款产品，可在左侧列表点选产品名后再问。")
        answer = llm_answer(q, hits) if hits else None
        mode = "llm" if answer else "excerpt"
        if not hits:
            answer = "在可查询的产品资料里没有找到相关段落。请换个说法，或在问题里写上完整的产品名称。"
            mode = "none"
        elif not answer:
            answer = "以下是检索到的条款 / 说明书原文段落（未调用模型，直接展示原文）："
        event(self.visitor(), u["id"], "feature", "条款 / 说明书问答", f"{res['product'] or '未识别产品'} · {question_type(q)}")
        st = self.status(u)
        return self.json(200, {"ok": True, "answer": clean(answer), "mode": mode, "product": res["product"],
                               "passages": passages, "notes": notes, "used_today": st["used_today"],
                               "daily_limit": st["daily_limit"],
                               "disclaimer": "内容摘自保险公司公开披露的条款与产品说明书，仅供查询参考，不构成投保建议，以保险合同条款为准。"})

    def advisor_gap(self, d):
        if not self.user():
            return self.gate("gap")
        slots = {}
        for k in gapmod.SLOTS:
            v = d.get("slots", {}).get(k) if isinstance(d.get("slots"), dict) else None
            if v not in (None, ""):
                try:
                    slots[k] = Decimal(str(v))
                except Exception:
                    return self.json(400, {"ok": False, "stage": "validate", "errors": [f"{k} 不是数字"]})
        text = str(d.get("text", ""))[:500]
        if text:
            for k, v in gapmod.extract_slots(text).items():
                slots.setdefault(k, v)
        try:
            age = int(d.get("age") or 0)
        except (TypeError, ValueError):
            age = 0
        if not (18 <= age <= 69):
            return self.json(400, {"ok": False, "stage": "age", "message": "请填写客户当前年龄（18–69 岁）。"})
        missing = gapmod.missing_required(slots)
        if missing:
            return self.json(400, {"ok": False, "stage": "slots", "missing": missing, "message": gapmod.ASK_TEXT})
        warnings = gapmod.validate(slots, age=age)
        blocking = [w for w in warnings if any(t in w for t in ("大于 0", "50–70", "大于当前年龄", "负数"))]
        if blocking:
            return self.json(400, {"ok": False, "stage": "validate", "errors": blocking})
        u = self.gate("gap")
        if not u:
            return
        name = str(d.get("name", "")).strip()[:20] or "客户"
        allowed = self.allowed(u)
        cat = {"life": "寿险", "annuity": "年金", "ci": "重疾", "medical": "医疗", "accident": "意外"}
        prods = {}
        for key, c in cat.items():
            names = [m["product_name"] for m in MANIFEST if m["category"] == c and m["product_name"] in allowed][:3]
            if names:
                prods[key] = "产品库中同类产品（仅供查条款，不构成推荐）：" + "、".join(names)
        result = gapmod.calculate(slots, age=age)
        result["_slots"] = slots
        text_out = gapmod.render_text(name, result, products=prods).replace("推荐产品：产品库中同类产品", "产品库中同类产品")
        result.pop("_slots")
        event(self.visitor(), u["id"], "feature", "保障缺口测算",
              "缺口：" + ("/".join(v["label"] for v in result["items"].values() if v["gap"] > 0) or "无"))
        st = self.status(u)
        return self.json(200, {"ok": True, "result": result, "text": clean(text_out), "warnings": warnings,
                               "used_today": st["used_today"], "daily_limit": st["daily_limit"]})

# ---------------------------------------------------------------- admin

def mask(email: str) -> str:
    local, _, dom = email.partition("@")
    return (local[:2] + "***@" + dom) if local else email


def admin_stats(rng: str) -> dict:
    c = db()
    t = now()
    days = {"today": 1, "7d": 7, "30d": 30}.get(rng)
    since = (t - timedelta(days=days - 1)).strftime("%Y-%m-%d") if days else "0000-00-00"
    nowiso = t.isoformat()
    users = c.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
    admins = CFG["admins"]
    regs_in = sum(1 for u in users if u["created_at"][:10] >= since)
    paid = [u for u in users if u["plan"] == "pro"]
    trial_active = sum(1 for u in users if u["plan"] != "pro" and u["trial_ends"] > nowiso)
    trial_exp = sum(1 for u in users if u["plan"] != "pro" and u["trial_ends"] <= nowiso)
    revenue = c.execute("SELECT COALESCE(SUM(amount_cny),0) FROM payments").fetchone()[0]
    today_s = t.strftime("%Y-%m-%d")
    visitors_today = c.execute("SELECT COUNT(DISTINCT visitor) FROM events WHERE day=? AND kind='page'", (today_s,)).fetchone()[0]

    def distinct(where, *args):
        return c.execute(f"SELECT COUNT(DISTINCT COALESCE(user_id, visitor)) FROM events WHERE day>=? AND {where}", (since, *args)).fetchone()[0]

    funnel = [
        ("访问网站", c.execute("SELECT COUNT(DISTINCT visitor) FROM events WHERE day>=? AND kind='page'", (since,)).fetchone()[0]),
        ("看过定价", distinct("name='定价区'")),
        ("完成注册", regs_in),
        ("用过问答", distinct("name='条款 / 说明书问答'")),
        ("用过测算", distinct("name='保障缺口测算'")),
        ("付费", c.execute("SELECT COUNT(DISTINCT user_id) FROM payments WHERE substr(ts,1,10)>=?", (since,)).fetchone()[0]),
    ]
    pages = [dict(name=r[0], n=r[1]) for r in c.execute(
        "SELECT name, COUNT(*) n FROM events WHERE day>=? AND kind IN ('page','feature') GROUP BY name ORDER BY n DESC", (since,))]
    hot = [dict(name=f"{r[0]} · {r[1] or ''}".strip(" ·"), n=r[2]) for r in c.execute(
        "SELECT name, detail, COUNT(*) n FROM events WHERE day>=? AND kind='feature' GROUP BY name, detail ORDER BY n DESC LIMIT 10", (since,))]
    trend = []
    for i in range(13, -1, -1):
        d = (t - timedelta(days=i)).strftime("%Y-%m-%d")
        trend.append({"day": d[5:].replace("-", "/"),
                      "reg": sum(1 for u in users if u["created_at"][:10] == d),
                      "paid": c.execute("SELECT COUNT(*) FROM payments WHERE substr(ts,1,10)=?", (d,)).fetchone()[0]})
    rows = []
    for u in users[:200]:
        used = c.execute("SELECT COUNT(*) FROM usage WHERE user_id=? AND day=?", (u["id"], today_s)).fetchone()[0]
        last = c.execute("SELECT name FROM events WHERE user_id=? ORDER BY id DESC LIMIT 1", (u["id"],)).fetchone()
        expired = u["plan"] != "pro" and u["trial_ends"] <= nowiso
        total_paid = c.execute("SELECT COALESCE(SUM(amount_cny),0) FROM payments WHERE user_id=?", (u["id"],)).fetchone()[0]
        rows.append({"email": mask(u["email"]), "created": u["created_at"][5:16].replace("-", "/").replace("T", " "),
                     "method": "邮箱" if u["method"] == "email" else u["method"],
                     "plan": "pro" if u["plan"] == "pro" else ("expired" if expired else "free"),
                     "trial_ends": u["trial_ends"][5:10].replace("-", "/"), "used": used,
                     "limit": 0 if expired else PLANS.get(u["plan"], PLANS["free"])["daily"],
                     "last": last[0] if last else "—", "paid": total_paid,
                     "admin": u["email"].lower() in admins})
    return {"ok": True, "range": rng, "generated": t.strftime("%Y-%m-%d %H:%M"),
            "kpi": {"users": len(users), "regs_in_range": regs_in, "visitors_today": visitors_today, "trial_active": trial_active,
                    "trial_expired": trial_exp, "paid": len(paid), "revenue": revenue},
            "funnel": [dict(name=a, n=b) for a, b in funnel], "pages": pages, "hot": hot, "trend": trend, "users": rows}

# ---------------------------------------------------------------- main

def main():
    db().executescript(SCHEMA)
    port = CFG["port"]
    host = CFG["host"]
    srv = ThreadingHTTPServer((host, port), Handler)
    print("=" * 56, flush=True)
    print(f" 衡策 · 测试版已启动： http://{host}:{port}")
    print(f" 知识库：{len(KB.products)} 款产品，{len(KB.passages)} 个条款段落")
    print(f" 回答模式：{'模型生成 + 原文出处' if CFG['llm_key'] else '直接展示检索到的原文段落（未配置模型密钥）'}")
    print(f" 管理员邮箱：{'已配置 ' + str(len(CFG['admins'])) + ' 个' if CFG['admins'] else '未配置（/admin 无人可进）'}")
    print(" 关闭本窗口即可停止。" + ("只在本机可访问。" if host == "127.0.0.1" else "监听所有网卡，供线上部署。"))
    print("=" * 56, flush=True)
    if os.environ.get("HENGCE_OPEN_BROWSER"):
        import webbrowser
        threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{port}/")).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

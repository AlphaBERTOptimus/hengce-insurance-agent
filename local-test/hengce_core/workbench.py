"""专业版工作台里的「获客」本地数据：计划书、分享链接、客户管理、需求大厅、业绩看板。

全部是登录用户自己填写 / 保存的数据，按 user_id 隔离；不对外发送任何消息，不撮合、不对外展示线索。
业绩看板只汇总用户自己录入的数字，不生成任何数字。
"""
from __future__ import annotations

import json
import secrets
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS plans(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, product_id TEXT NOT NULL, title TEXT NOT NULL,
  client_id INTEGER, snapshot TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS plans_user ON plans(user_id);
CREATE TABLE IF NOT EXISTS shares(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, plan_id INTEGER NOT NULL, created_at TEXT NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0, views INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS shares_user ON shares(user_id);
CREATE TABLE IF NOT EXISTS clients(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL, contact TEXT, source TEXT,
  status TEXT NOT NULL DEFAULT '跟进中', deal_premium REAL, note TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS clients_user ON clients(user_id);
CREATE TABLE IF NOT EXISTS needs(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, client_id INTEGER, title TEXT NOT NULL,
  category TEXT, budget TEXT, status TEXT NOT NULL DEFAULT '待跟进', note TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS needs_user ON needs(user_id);
"""
CLIENT_STATUS = ("跟进中", "已成交", "暂缓")
NEED_STATUS = ("待跟进", "方案中", "已完成", "已关闭")
CATEGORIES = ("重疾", "医疗", "寿险", "年金", "意外", "其他")


def _s(v, n=200) -> str:
    return str(v or "").strip()[:n]


# ---- 计划书 / 分享
def save_plan(c: sqlite3.Connection, uid: int, snapshot: dict, title: str, client_id, ts: str) -> int:
    cid = owned_client(c, uid, client_id)
    cur = c.execute("INSERT INTO plans(user_id,product_id,title,client_id,snapshot,created_at) VALUES(?,?,?,?,?,?)",
                    (uid, snapshot["product_id"], _s(title, 60) or snapshot["product_name"][:60], cid,
                     json.dumps(snapshot, ensure_ascii=False), ts))
    return cur.lastrowid


def list_plans(c, uid) -> list:
    out = []
    for r in c.execute("SELECT p.*, cl.name client_name FROM plans p LEFT JOIN clients cl ON cl.id=p.client_id AND cl.user_id=p.user_id "
                       "WHERE p.user_id=? ORDER BY p.id DESC", (uid,)):
        sh = c.execute("SELECT token, views FROM shares WHERE plan_id=? AND user_id=? AND revoked=0 ORDER BY created_at DESC LIMIT 1",
                       (r["id"], uid)).fetchone()
        snap = json.loads(r["snapshot"])
        out.append({"id": r["id"], "title": r["title"], "product_id": r["product_id"], "product_name": snap["product_name"],
                    "condition_text": snap["condition_text"], "client_id": r["client_id"], "client_name": r["client_name"],
                    "created_at": r["created_at"][:16].replace("T", " "),
                    "share_token": sh["token"] if sh else None, "share_views": sh["views"] if sh else 0})
    return out


def delete_plan(c, uid, pid) -> bool:
    n = c.execute("DELETE FROM plans WHERE id=? AND user_id=?", (pid, uid)).rowcount
    c.execute("UPDATE shares SET revoked=1 WHERE plan_id=? AND user_id=?", (pid, uid))
    return n > 0


def share_plan(c, uid, plan_id, ts) -> str | None:
    if not c.execute("SELECT 1 FROM plans WHERE id=? AND user_id=?", (plan_id, uid)).fetchone():
        return None
    row = c.execute("SELECT token FROM shares WHERE plan_id=? AND user_id=? AND revoked=0", (plan_id, uid)).fetchone()
    if row:
        return row["token"]
    tok = secrets.token_urlsafe(16)
    c.execute("INSERT INTO shares(token,user_id,plan_id,created_at) VALUES(?,?,?,?)", (tok, uid, plan_id, ts))
    return tok


def revoke_share(c, uid, plan_id) -> bool:
    return c.execute("UPDATE shares SET revoked=1 WHERE plan_id=? AND user_id=? AND revoked=0", (plan_id, uid)).rowcount > 0


def open_share(c, token):
    row = c.execute("SELECT s.*, p.snapshot, p.title FROM shares s JOIN plans p ON p.id=s.plan_id AND p.user_id=s.user_id "
                    "WHERE s.token=? AND s.revoked=0", (token,)).fetchone()
    if not row:
        return None
    c.execute("UPDATE shares SET views=views+1 WHERE token=?", (token,))
    return {"user_id": row["user_id"], "title": row["title"], "snapshot": json.loads(row["snapshot"])}


# ---- 客户
def owned_client(c, uid, client_id):
    try:
        cid = int(client_id)
    except (TypeError, ValueError):
        return None
    return cid if c.execute("SELECT 1 FROM clients WHERE id=? AND user_id=?", (cid, uid)).fetchone() else None


def upsert_client(c, uid, d: dict, ts):
    name = _s(d.get("name"), 40)
    if not name:
        return None, "请填写客户称呼。"
    status = d.get("status") if d.get("status") in CLIENT_STATUS else "跟进中"
    deal = d.get("deal_premium")
    if deal in (None, ""):
        deal = None
    else:
        try:
            deal = float(deal)
        except (TypeError, ValueError):
            return None, "成交保费请填数字（元）。"
        if deal < 0:
            return None, "成交保费不能是负数。"
    vals = (name, _s(d.get("contact"), 60), _s(d.get("source"), 40), status, deal, _s(d.get("note"), 500), ts)
    cid = owned_client(c, uid, d.get("id"))
    if d.get("id") and not cid:
        return None, "没有这个客户。"
    if cid:
        c.execute("UPDATE clients SET name=?,contact=?,source=?,status=?,deal_premium=?,note=?,updated_at=? WHERE id=? AND user_id=?",
                  vals + (cid, uid))
        return cid, ""
    cur = c.execute("INSERT INTO clients(name,contact,source,status,deal_premium,note,updated_at,user_id,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    vals + (uid, ts))
    return cur.lastrowid, ""


def list_clients(c, uid) -> list:
    return [dict(r) for r in c.execute("SELECT id,name,contact,source,status,deal_premium,note,created_at,updated_at FROM clients "
                                       "WHERE user_id=? ORDER BY updated_at DESC", (uid,))]


def delete_client(c, uid, cid) -> bool:
    n = c.execute("DELETE FROM clients WHERE id=? AND user_id=?", (cid, uid)).rowcount
    c.execute("UPDATE needs SET client_id=NULL WHERE client_id=? AND user_id=?", (cid, uid))
    c.execute("UPDATE plans SET client_id=NULL WHERE client_id=? AND user_id=?", (cid, uid))
    return n > 0


# ---- 需求
def upsert_need(c, uid, d: dict, ts):
    title = _s(d.get("title"), 80)
    if not title:
        return None, "请填写需求内容。"
    status = d.get("status") if d.get("status") in NEED_STATUS else "待跟进"
    cat = d.get("category") if d.get("category") in CATEGORIES else "其他"
    client = owned_client(c, uid, d.get("client_id"))
    vals = (client, title, cat, _s(d.get("budget"), 40), status, _s(d.get("note"), 500), ts)
    nid = d.get("id")
    if nid:
        try:
            nid = int(nid)
        except (TypeError, ValueError):
            return None, "没有这条需求。"
        n = c.execute("UPDATE needs SET client_id=?,title=?,category=?,budget=?,status=?,note=?,updated_at=? WHERE id=? AND user_id=?",
                      vals + (nid, uid)).rowcount
        return (nid, "") if n else (None, "没有这条需求。")
    cur = c.execute("INSERT INTO needs(client_id,title,category,budget,status,note,updated_at,user_id,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    vals + (uid, ts))
    return cur.lastrowid, ""


def list_needs(c, uid) -> list:
    return [dict(r) for r in c.execute("SELECT n.id,n.client_id,cl.name client_name,n.title,n.category,n.budget,n.status,n.note,n.created_at,n.updated_at "
                                       "FROM needs n LEFT JOIN clients cl ON cl.id=n.client_id AND cl.user_id=n.user_id "
                                       "WHERE n.user_id=? ORDER BY n.updated_at DESC", (uid,))]


def delete_need(c, uid, nid) -> bool:
    return c.execute("DELETE FROM needs WHERE id=? AND user_id=?", (nid, uid)).rowcount > 0


# ---- 业绩看板（只汇总自己录入的数据）
def dashboard(c, uid) -> dict:
    one = lambda q, *a: c.execute(q, (uid,) + a).fetchone()[0]
    clients = {s: one("SELECT COUNT(*) FROM clients WHERE user_id=? AND status=?", s) for s in CLIENT_STATUS}
    needs = {s: one("SELECT COUNT(*) FROM needs WHERE user_id=? AND status=?", s) for s in NEED_STATUS}
    deal_sum = one("SELECT COALESCE(SUM(deal_premium),0) FROM clients WHERE user_id=? AND status='已成交'")
    deal_n = one("SELECT COUNT(*) FROM clients WHERE user_id=? AND status='已成交' AND deal_premium IS NOT NULL")
    total_clients = sum(clients.values())
    from datetime import datetime, timedelta, timezone
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    stale = [dict(r) for r in c.execute(
        "SELECT name,status,updated_at FROM clients WHERE user_id=? AND status!='已成交' AND updated_at<? "
        "ORDER BY updated_at ASC LIMIT 10", (uid, cutoff))]
    suggestions = [
        f"「{row['name']}」已超过 30 天没更新（{row['status']}）：发一条年检式跟进，先问家庭变化，再约复核缺口。"
        for row in stale
    ]
    if needs.get("待跟进"):
        suggestions.append(f"有 {needs['待跟进']} 条需求待跟进：先处理最早的一条，面谈提纲按报告自动生成。")
    if total_clients and not clients.get("已成交"):
        suggestions.append("还没有成交记录：先用智能体提问采集给一位意向客户出报告，面谈当场确认下一步。")
    return {
        "followup_suggestions": suggestions,
        "clients_total": total_clients, "clients_by_status": clients,
        "needs_total": sum(needs.values()), "needs_by_status": needs,
        "plans": one("SELECT COUNT(*) FROM plans WHERE user_id=?"),
        "shares_active": one("SELECT COUNT(*) FROM shares WHERE user_id=? AND revoked=0"),
        "share_views": one("SELECT COALESCE(SUM(views),0) FROM shares WHERE user_id=?"),
        "deal_premium_sum": deal_sum, "deal_with_amount": deal_n,
        "conversion": round(clients["已成交"] / total_clients * 100, 1) if total_clients else None,
        "note": "以上全部来自你自己录入的客户、需求和保存的计划书；成交保费是你自己填的金额，本工具不生成任何业绩数字。",
    }

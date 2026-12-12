"""机构账号、贴牌和用量计数。

用量只记次数和日期，不记客户称呼、金额或案例。
"""

from __future__ import annotations

import base64
import html
from datetime import datetime, timedelta

USAGE_KINDS = ("report", "pdf", "nl", "sheet_out", "sheet_in", "clause")


def shown_time(value: str) -> str:
    """2026-12-12T22:25:42+08:00 显示成 2026-12-12 22:25。"""
    text = str(value or "").replace("T", " ")
    return text[:16]


CLIENT_KEYS = frozenset({
    "title", "amount", "answers", "case", "label", "income", "household",
    "goals", "age", "yuan", "members_case", "annual_income",
})

SCHEMA = """
CREATE TABLE IF NOT EXISTS orgs(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  logo TEXT NOT NULL DEFAULT '',
  seat_limit INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS org_members(
  id INTEGER PRIMARY KEY,
  org_id INTEGER NOT NULL,
  email TEXT NOT NULL UNIQUE,
  user_id INTEGER,
  role TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  joined_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS org_members_org ON org_members(org_id);
CREATE INDEX IF NOT EXISTS org_members_user ON org_members(user_id);
CREATE TABLE IF NOT EXISTS usage_counts(
  user_id INTEGER NOT NULL,
  day TEXT NOT NULL,
  kind TEXT NOT NULL,
  count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, day, kind));
CREATE TABLE IF NOT EXISTS user_brands(
  user_id INTEGER PRIMARY KEY,
  firm TEXT NOT NULL DEFAULT '',
  logo TEXT NOT NULL DEFAULT '');
"""


def _logo_data(text: str) -> str:
    if not isinstance(text, str) or ";base64," not in text:
        return ""
    header, encoded = text.split(";base64,", 1)
    if header not in ("data:image/png", "data:image/jpeg"):
        return ""
    try:
        blob = base64.b64decode(encoded, validate=True)
    except Exception:
        return ""
    if not blob or len(blob) > 120 * 1024:
        return ""
    if header.endswith("png") and not blob.startswith(b"\x89PNG\r\n\x1a\n"):
        return ""
    if header.endswith("jpeg") and not blob.startswith(b"\xff\xd8"):
        return ""
    return header + ";base64," + encoded


def logo_bytes(data_url: str) -> bytes | None:
    cleaned = _logo_data(data_url)
    if not cleaned:
        return None
    return base64.b64decode(cleaned.split(";base64,", 1)[1], validate=True)


def grants_pro(conn, user_id: int) -> bool:
    row = conn.execute(
        """SELECT 1 FROM org_members m
           JOIN orgs o ON o.id = m.org_id
           WHERE m.user_id=? AND m.status='active' AND o.status='active'""",
        (user_id,),
    ).fetchone()
    return row is not None


def membership(conn, user_id: int):
    return conn.execute(
        """SELECT m.org_id, m.email, m.role, m.status AS member_status, m.user_id,
                  o.name, o.logo, o.seat_limit, o.status AS org_status
           FROM org_members m JOIN orgs o ON o.id = m.org_id
           WHERE m.user_id=?""",
        (user_id,),
    ).fetchone()


def attach_user(conn, email: str, user_id: int) -> None:
    conn.execute(
        "UPDATE org_members SET user_id=? WHERE email=? AND (user_id IS NULL OR user_id=?)",
        (user_id, email, user_id),
    )


def bump(conn, user_id: int, kind: str, day: str) -> None:
    if kind not in USAGE_KINDS:
        return
    conn.execute(
        "INSERT INTO usage_counts(user_id, day, kind, count) VALUES(?,?,?,1) "
        "ON CONFLICT(user_id, day, kind) DO UPDATE SET count = count + 1",
        (user_id, day, kind),
    )


def seats_used(conn, org_id: int) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM org_members WHERE org_id=?", (org_id,)).fetchone()[0])


def create_org(conn, name: str, seat_limit: int, admin_email: str, created_at: str) -> tuple[dict | None, str]:
    name = " ".join(name.split())
    if not name or len(name) > 40:
        return None, "请填写机构名称，不超过 40 个字。"
    if seat_limit < 1 or seat_limit > 500:
        return None, "名额请填 1 到 500。"
    existing = conn.execute("SELECT org_id FROM org_members WHERE email=?", (admin_email,)).fetchone()
    if existing:
        return None, "这个邮箱已经属于一个机构。"
    cur = conn.execute(
        "INSERT INTO orgs(name, logo, seat_limit, status, created_at) VALUES(?,?,?,?,?)",
        (name, "", seat_limit, "active", created_at),
    )
    org_id = cur.lastrowid
    user = conn.execute("SELECT id FROM users WHERE email=?", (admin_email,)).fetchone()
    conn.execute(
        "INSERT INTO org_members(org_id, email, user_id, role, status, joined_at) VALUES(?,?,?,?,?,?)",
        (org_id, admin_email, user["id"] if user else None, "admin", "active", created_at),
    )
    return {"id": org_id, "name": name, "seat_limit": seat_limit, "status": "active"}, ""


def list_orgs(conn) -> list[dict]:
    rows = conn.execute("SELECT id, name, seat_limit, status, created_at, logo FROM orgs ORDER BY id").fetchall()
    found = []
    for row in rows:
        members = conn.execute(
            "SELECT email, role, status, joined_at FROM org_members WHERE org_id=? ORDER BY id",
            (row["id"],),
        ).fetchall()
        found.append({
            "id": row["id"],
            "name": row["name"],
            "seat_limit": row["seat_limit"],
            "status": row["status"],
            "created_at": row["created_at"],
            "has_logo": bool(row["logo"]),
            "seats_used": len(members),
            "members": [{"email": item["email"], "role": item["role"], "status": item["status"], "joined_at": shown_time(item["joined_at"])} for item in members],
        })
    return found


def update_org_admin(conn, org_id: int, status: str | None, seat_limit: int | None) -> tuple[bool, str]:
    row = conn.execute("SELECT id FROM orgs WHERE id=?", (org_id,)).fetchone()
    if not row:
        return False, "没有这个机构。"
    if status is not None:
        if status not in ("active", "disabled"):
            return False, "请选择启用或停用。"
        conn.execute("UPDATE orgs SET status=? WHERE id=?", (status, org_id))
    if seat_limit is not None:
        if seat_limit < 1 or seat_limit > 500:
            return False, "名额请填 1 到 500。"
        conn.execute("UPDATE orgs SET seat_limit=? WHERE id=?", (seat_limit, org_id))
    return True, "已更新机构。"


def _admin_row(conn, user_id: int):
    return conn.execute(
        """SELECT m.org_id, m.role, m.status AS member_status, o.status AS org_status, o.name, o.seat_limit, o.logo
           FROM org_members m JOIN orgs o ON o.id = m.org_id
           WHERE m.user_id=?""",
        (user_id,),
    ).fetchone()


def reject_foreign(conn, user_id: int, asked) -> str | None:
    """返回拒绝原因。asked 是调用方传来的机构编号，不是自己的就拒绝。"""
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return "只有机构管理员可以打开这一页。"
    if asked is None or asked == "":
        return None
    try:
        other = int(asked)
    except (TypeError, ValueError):
        return "不能查看其他机构。"
    if other != row["org_id"]:
        return "不能查看其他机构。"
    return None


def org_profile(conn, user_id: int) -> dict | None:
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return None
    members = conn.execute(
        "SELECT email, role, status, joined_at, user_id FROM org_members WHERE org_id=? ORDER BY id",
        (row["org_id"],),
    ).fetchall()
    return {
        "id": row["org_id"],
        "name": row["name"],
        "status": row["org_status"],
        "seat_limit": row["seat_limit"],
        "seats_used": len(members),
        "has_logo": bool(row["logo"]),
        "members": [
            {"email": item["email"], "role": item["role"], "status": item["status"], "joined_at": shown_time(item["joined_at"])}
            for item in members
        ],
    }


def save_org_profile(conn, user_id: int, name: str | None, logo: str | None, clear_logo: bool) -> tuple[bool, str]:
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return False, "只有机构管理员可以修改机构资料。"
    if name is not None:
        name = " ".join(name.split())
        if not name or len(name) > 40:
            return False, "请填写机构名称，不超过 40 个字。"
        conn.execute("UPDATE orgs SET name=? WHERE id=?", (name, row["org_id"]))
    if clear_logo:
        conn.execute("UPDATE orgs SET logo='' WHERE id=?", (row["org_id"],))
    elif logo is not None:
        cleaned = _logo_data(logo)
        if logo and not cleaned:
            return False, "标志请用 PNG 或 JPEG，并且小于 120KB。"
        conn.execute("UPDATE orgs SET logo=? WHERE id=?", (cleaned, row["org_id"]))
    return True, "已保存机构资料。"


def invite(conn, user_id: int, email: str, joined_at: str) -> tuple[bool, str]:
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return False, "只有机构管理员可以邀请成员。"
    if row["org_status"] != "active":
        return False, "机构已停用，不能邀请成员。"
    if seats_used(conn, row["org_id"]) >= row["seat_limit"]:
        return False, "名额已满，不能再邀请。"
    taken = conn.execute("SELECT org_id FROM org_members WHERE email=?", (email,)).fetchone()
    if taken:
        return False, "这个邮箱已经属于一个机构。"
    user = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
    conn.execute(
        "INSERT INTO org_members(org_id, email, user_id, role, status, joined_at) VALUES(?,?,?,?,?,?)",
        (row["org_id"], email, user["id"] if user else None, "member", "active", joined_at),
    )
    return True, "已邀请。对方用这个邮箱注册或登录后，会加入机构。"


def member_action(conn, user_id: int, email: str, action: str) -> tuple[bool, str]:
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return False, "只有机构管理员可以管理成员。"
    target = conn.execute(
        "SELECT id, role, email FROM org_members WHERE org_id=? AND email=?",
        (row["org_id"], email),
    ).fetchone()
    if not target:
        return False, "机构里没有这个邮箱。"
    actor = conn.execute("SELECT email FROM users WHERE id=?", (user_id,)).fetchone()
    if action in ("disable", "remove") and actor and target["email"] == actor["email"]:
        others = conn.execute(
            "SELECT COUNT(*) FROM org_members WHERE org_id=? AND role='admin' AND status='active' AND email!=?",
            (row["org_id"], target["email"]),
        ).fetchone()[0]
        if others < 1:
            return False, "请先让另一位管理员接手，再停用或移除自己。"
    if action == "disable":
        conn.execute("UPDATE org_members SET status='disabled' WHERE id=?", (target["id"],))
        return True, "已停用。这位成员不再享有专业版。"
    if action == "enable":
        conn.execute("UPDATE org_members SET status='active' WHERE id=?", (target["id"],))
        return True, "已恢复。这位成员重新享有专业版。"
    if action == "remove":
        conn.execute("DELETE FROM org_members WHERE id=?", (target["id"],))
        return True, "已移除。名额已空出。"
    return False, "请选择停用、恢复或移除。"


def usage_report(conn, user_id: int, span: str, today: datetime) -> dict | None:
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return None
    if span == "week":
        start = (today.date() - timedelta(days=today.weekday())).isoformat()
    elif span == "month":
        start = today.date().replace(day=1).isoformat()
    elif span == "all":
        start = ""
    else:
        return None
    members = conn.execute(
        "SELECT email, role, status, user_id FROM org_members WHERE org_id=? ORDER BY id",
        (row["org_id"],),
    ).fetchall()
    rows = []
    for member in members:
        counts = {kind: 0 for kind in USAGE_KINDS}
        last = ""
        if member["user_id"]:
            if start:
                found = conn.execute(
                    "SELECT kind, SUM(count) AS n, MAX(day) AS last FROM usage_counts WHERE user_id=? AND day>=? GROUP BY kind",
                    (member["user_id"], start),
                ).fetchall()
            else:
                found = conn.execute(
                    "SELECT kind, SUM(count) AS n, MAX(day) AS last FROM usage_counts WHERE user_id=? GROUP BY kind",
                    (member["user_id"],),
                ).fetchall()
            for item in found:
                if item["kind"] in counts:
                    counts[item["kind"]] = int(item["n"] or 0)
                if item["last"] and item["last"] > last:
                    last = item["last"]
        rows.append({
            "email": member["email"],
            "role": member["role"],
            "status": member["status"],
            "report": counts["report"],
            "pdf": counts["pdf"],
            "nl": counts["nl"],
            "sheet_out": counts["sheet_out"],
            "sheet_in": counts["sheet_in"],
            "clause": counts["clause"],
            "last_used": last,
        })
    return {"ok": True, "range": span, "rows": rows}


def save_user_brand(conn, user_id: int, firm: str, logo: str) -> tuple[bool, str]:
    firm = " ".join(firm.split())[:30]
    cleaned = _logo_data(logo) if logo else ""
    if logo and not cleaned:
        return False, "标志请用 PNG 或 JPEG，并且小于 120KB。"
    conn.execute(
        "INSERT INTO user_brands(user_id, firm, logo) VALUES(?,?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET firm=excluded.firm, logo=excluded.logo",
        (user_id, firm, cleaned),
    )
    return True, "已保存。问卷页会使用这个名称和标志。"


def _pack(firm: str, logo: str) -> dict | None:
    blob = logo_bytes(logo) if logo else None
    if not firm and blob is None:
        return None
    return {"firm": firm[:30], "logo": blob}


def brand_pack(conn, user_id: int) -> dict | None:
    row = conn.execute(
        """SELECT o.name, o.logo FROM org_members m
           JOIN orgs o ON o.id = m.org_id
           WHERE m.user_id=? AND m.status='active' AND o.status='active'""",
        (user_id,),
    ).fetchone()
    if row:
        pack = _pack(row["name"], row["logo"])
        if pack:
            return pack
    saved = conn.execute("SELECT firm, logo FROM user_brands WHERE user_id=?", (user_id,)).fetchone()
    if not saved:
        return None
    return _pack(saved["firm"], saved["logo"])


def questionnaire_mark(conn, user_id: int) -> str:
    row = conn.execute(
        """SELECT o.name, o.logo FROM org_members m
           JOIN orgs o ON o.id = m.org_id
           WHERE m.user_id=? AND m.status='active' AND o.status='active'""",
        (user_id,),
    ).fetchone()
    firm, logo = "", ""
    if row:
        firm, logo = row["name"], row["logo"]
    else:
        saved = conn.execute("SELECT firm, logo FROM user_brands WHERE user_id=?", (user_id,)).fetchone()
        if saved:
            firm, logo = saved["firm"], saved["logo"]
    if not firm and not logo:
        return ""
    image = ""
    if logo and _logo_data(logo):
        image = f'<img alt="" src="{html.escape(logo, quote=True)}">'
    title = f"<p>{html.escape(firm)}</p>" if firm else ""
    return f'<div class="q-brand">{image}{title}</div>'

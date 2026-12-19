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
  created_at TEXT NOT NULL,
  contact TEXT NOT NULL DEFAULT '',
  compliance TEXT NOT NULL DEFAULT '',
  expires_at TEXT,
  is_pilot INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS org_members(
  id INTEGER PRIMARY KEY,
  org_id INTEGER NOT NULL,
  email TEXT NOT NULL UNIQUE,
  user_id INTEGER,
  role TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  joined_at TEXT NOT NULL,
  group_id INTEGER);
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
CREATE TABLE IF NOT EXISTS org_groups(
  id INTEGER PRIMARY KEY,
  org_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS org_products(
  id INTEGER PRIMARY KEY,
  org_id INTEGER NOT NULL,
  insurer TEXT NOT NULL DEFAULT '',
  product_name TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL DEFAULT '',
  sum_range TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS report_trail(
  id INTEGER PRIMARY KEY,
  org_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL,
  operator TEXT NOT NULL DEFAULT '',
  appellation TEXT NOT NULL DEFAULT '',
  generated_at TEXT NOT NULL,
  assumption_version TEXT NOT NULL,
  rule_version TEXT NOT NULL,
  input_hash TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS report_trail_org ON report_trail(org_id);
"""

PRODUCT_CATEGORIES = ("寿险", "重疾", "医疗", "意外", "年金")


def migrate(conn) -> None:
    """旧库补上联系方式、合规声明和小组。新库的建表语句里已经有这些列。"""
    org_cols = {row[1] for row in conn.execute("PRAGMA table_info(orgs)")}
    if org_cols and "contact" not in org_cols:
        conn.execute("ALTER TABLE orgs ADD COLUMN contact TEXT NOT NULL DEFAULT ''")
    if org_cols and "compliance" not in org_cols:
        conn.execute("ALTER TABLE orgs ADD COLUMN compliance TEXT NOT NULL DEFAULT ''")
    if org_cols and "expires_at" not in org_cols:
        conn.execute("ALTER TABLE orgs ADD COLUMN expires_at TEXT")
    if org_cols and "is_pilot" not in org_cols:
        conn.execute("ALTER TABLE orgs ADD COLUMN is_pilot INTEGER NOT NULL DEFAULT 0")
    member_cols = {row[1] for row in conn.execute("PRAGMA table_info(org_members)")}
    if member_cols and "group_id" not in member_cols:
        conn.execute("ALTER TABLE org_members ADD COLUMN group_id INTEGER")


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


def grants_pro(conn, user_id: int, now_iso: str | None = None) -> bool:
    """机构启用且未到期才给专业版权益；到期成员自动降级为免费体验。expires_at 为空表示存量机构不限期。"""
    now_iso = now_iso or datetime.now().astimezone().isoformat(timespec="seconds")
    row = conn.execute(
        """SELECT 1 FROM org_members m
           JOIN orgs o ON o.id = m.org_id
           WHERE m.user_id=? AND m.status='active' AND o.status='active'
             AND (o.expires_at IS NULL OR o.expires_at>=?)""",
        (user_id, now_iso),
    ).fetchone()
    return row is not None


def membership(conn, user_id: int):
    return conn.execute(
        """SELECT m.org_id, m.email, m.role, m.status AS member_status, m.user_id, m.group_id,
                  o.name, o.logo, o.seat_limit, o.status AS org_status, o.contact, o.compliance, o.expires_at, o.is_pilot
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


def create_org(conn, name: str, seat_limit: int, admin_email: str, created_at: str,
               days: int | None = None, pilot: bool = False) -> tuple[dict | None, str]:
    name = " ".join(name.split())
    if not name or len(name) > 40:
        return None, "请填写机构名称，不超过 40 个字。"
    if seat_limit < 1 or seat_limit > 500:
        return None, "名额请填 1 到 500。"
    existing = conn.execute("SELECT org_id FROM org_members WHERE email=?", (admin_email,)).fetchone()
    if existing:
        return None, "这个邮箱已经属于一个机构。"
    expires_at = None
    if days:
        expires_at = (datetime.fromisoformat(created_at) + timedelta(days=days)).isoformat(timespec="seconds")
    cur = conn.execute(
        "INSERT INTO orgs(name, logo, seat_limit, status, created_at, expires_at, is_pilot) VALUES(?,?,?,?,?,?,?)",
        (name, "", seat_limit, "active", created_at, expires_at, 1 if pilot else 0),
    )
    org_id = cur.lastrowid
    user = conn.execute("SELECT id FROM users WHERE email=?", (admin_email,)).fetchone()
    conn.execute(
        "INSERT INTO org_members(org_id, email, user_id, role, status, joined_at) VALUES(?,?,?,?,?,?)",
        (org_id, admin_email, user["id"] if user else None, "admin", "active", created_at),
    )
    return {"id": org_id, "name": name, "seat_limit": seat_limit, "status": "active",
            "expires_at": expires_at, "is_pilot": bool(pilot)}, ""


def list_orgs(conn) -> list[dict]:
    rows = conn.execute("SELECT id, name, seat_limit, status, created_at, logo, expires_at, is_pilot FROM orgs ORDER BY id").fetchall()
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
            "expires_at": row["expires_at"],
            "is_pilot": bool(row["is_pilot"]),
            "seats_used": len(members),
            "members": [{"email": item["email"], "role": item["role"], "status": item["status"], "joined_at": shown_time(item["joined_at"])} for item in members],
        })
    return found


def update_org_admin(conn, org_id: int, status: str | None, seat_limit: int | None,
                     extend_days: int | None = None, pilot: bool | None = None,
                     now_iso: str | None = None) -> tuple[bool, str]:
    row = conn.execute("SELECT id, expires_at FROM orgs WHERE id=?", (org_id,)).fetchone()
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
    if extend_days:
        base = datetime.fromisoformat(now_iso) if now_iso else datetime.now().astimezone()
        if row["expires_at"]:
            try:
                existing = datetime.fromisoformat(row["expires_at"])
                if existing > base:
                    base = existing  # 未到期续期叠加
            except ValueError:
                pass
        conn.execute("UPDATE orgs SET expires_at=? WHERE id=?",
                     ((base + timedelta(days=extend_days)).isoformat(timespec="seconds"), org_id))
    if pilot is not None:
        conn.execute("UPDATE orgs SET is_pilot=? WHERE id=?", (1 if pilot else 0, org_id))
    return True, "已更新机构。"


def _admin_row(conn, user_id: int):
    return conn.execute(
        """SELECT m.org_id, m.role, m.status AS member_status, m.group_id,
                  o.status AS org_status, o.name, o.seat_limit, o.logo, o.contact, o.compliance
           FROM org_members m JOIN orgs o ON o.id = m.org_id
           WHERE m.user_id=?""",
        (user_id,),
    ).fetchone()


def _foreign(row, asked) -> str | None:
    if asked is None or asked == "":
        return None
    try:
        other = int(asked)
    except (TypeError, ValueError):
        return "不能查看其他机构。"
    if other != row["org_id"]:
        return "不能查看其他机构。"
    return None


def reject_foreign(conn, user_id: int, asked) -> str | None:
    """返回拒绝原因。改资料、邀请和产品库只对管理员开放。"""
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return "只有机构管理员可以修改这些内容。"
    return _foreign(row, asked)


def reject_reader(conn, user_id: int, asked) -> str | None:
    """管理员和主管可以看本机构。主管后面再按小组收窄。"""
    row = _admin_row(conn, user_id)
    if not row or row["member_status"] != "active" or row["role"] not in ("admin", "supervisor"):
        return "只有机构管理员或主管可以打开这一页。"
    return _foreign(row, asked)


def _member_rows(conn, org_id: int, group_id: int | None = None):
    sql = """SELECT m.email, m.role, m.status, m.joined_at, m.user_id, m.group_id, g.name AS group_name
             FROM org_members m LEFT JOIN org_groups g ON g.id = m.group_id
             WHERE m.org_id=?"""
    args: list = [org_id]
    if group_id is not None:
        sql += " AND m.group_id=?"
        args.append(group_id)
    sql += " ORDER BY m.id"
    return conn.execute(sql, args).fetchall()


def _public_member(item) -> dict:
    return {
        "email": item["email"],
        "role": item["role"],
        "status": item["status"],
        "joined_at": shown_time(item["joined_at"]),
        "group_id": item["group_id"],
        "group_name": item["group_name"] or "",
    }


def org_profile(conn, user_id: int) -> dict | None:
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return None
    members = _member_rows(conn, row["org_id"])
    return {
        "id": row["org_id"],
        "name": row["name"],
        "status": row["org_status"],
        "seat_limit": row["seat_limit"],
        "seats_used": len(members),
        "has_logo": bool(row["logo"]),
        "viewer": "admin",
        "contact": row["contact"] or "",
        "compliance": row["compliance"] or "",
        "members": [_public_member(item) for item in members],
        "products": list_products(conn, row["org_id"]),
        "groups": list_groups(conn, row["org_id"]),
    }


def org_home(conn, user_id: int) -> dict | None:
    row = _admin_row(conn, user_id)
    if not row or row["member_status"] != "active" or row["role"] not in ("admin", "supervisor"):
        return None
    if row["role"] == "admin":
        return org_profile(conn, user_id)
    members = _member_rows(conn, row["org_id"], row["group_id"]) if row["group_id"] else []
    group = None
    if row["group_id"]:
        found = conn.execute("SELECT id, name FROM org_groups WHERE id=? AND org_id=?", (row["group_id"], row["org_id"])).fetchone()
        if found:
            group = {"id": found["id"], "name": found["name"]}
    return {
        "id": row["org_id"],
        "name": row["name"],
        "viewer": "supervisor",
        "has_logo": bool(row["logo"]),
        "contact": row["contact"] or "",
        "compliance": row["compliance"] or "",
        "group": group,
        "members": [_public_member(item) for item in members],
        "products": list_products(conn, row["org_id"]),
        "groups": [group] if group else [],
    }


def _short_text(value: str, limit: int) -> tuple[str | None, str]:
    text = " ".join(value.split())
    if any(ord(ch) < 32 for ch in text):
        return None, "请去掉换行后再保存。"
    if len(text) > limit:
        return None, f"请写在 {limit} 个字以内。"
    return text, ""


def save_org_profile(conn, user_id: int, name: str | None, logo: str | None, clear_logo: bool,
                     contact: str | None = None, compliance: str | None = None) -> tuple[bool, str]:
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
    if contact is not None:
        cleaned_contact, err = _short_text(contact, 80)
        if err and cleaned_contact is None:
            return False, "联系方式" + err
        conn.execute("UPDATE orgs SET contact=? WHERE id=?", (cleaned_contact or "", row["org_id"]))
    if compliance is not None:
        cleaned_note, err = _short_text(compliance, 200)
        if err and cleaned_note is None:
            return False, "合规声明" + err
        conn.execute("UPDATE orgs SET compliance=? WHERE id=?", (cleaned_note or "", row["org_id"]))
    return True, "已保存。成员导出的报告会使用这套封面，成员不能修改。"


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


def _scoped_members(conn, row):
    if row["role"] == "supervisor":
        if not row["group_id"]:
            return []
        return _member_rows(conn, row["org_id"], row["group_id"])
    return _member_rows(conn, row["org_id"])


def usage_report(conn, user_id: int, span: str, today: datetime) -> dict | None:
    row = _admin_row(conn, user_id)
    if not row or row["member_status"] != "active" or row["role"] not in ("admin", "supervisor"):
        return None
    if span == "week":
        start = (today.date() - timedelta(days=today.weekday())).isoformat()
    elif span == "month":
        start = today.date().replace(day=1).isoformat()
    elif span == "all":
        start = ""
    else:
        return None
    members = _scoped_members(conn, row)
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


def _pack(firm: str, logo: str, contact: str = "", compliance: str = "") -> dict | None:
    blob = logo_bytes(logo) if logo else None
    if not firm and blob is None and not contact and not compliance:
        return None
    pack = {"firm": firm[:30], "logo": blob, "contact": (contact or "")[:80], "compliance": (compliance or "")[:200]}
    return pack


def brand_pack(conn, user_id: int) -> dict | None:
    row = conn.execute(
        """SELECT o.name, o.logo, o.contact, o.compliance FROM org_members m
           JOIN orgs o ON o.id = m.org_id
           WHERE m.user_id=? AND m.status='active' AND o.status='active'""",
        (user_id,),
    ).fetchone()
    if row:
        pack = _pack(row["name"], row["logo"], row["contact"] or "", row["compliance"] or "")
        if pack:
            pack["locked"] = True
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


def list_products(conn, org_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT id, insurer, product_name, category, sum_range, note FROM org_products WHERE org_id=? ORDER BY id",
        (org_id,),
    ).fetchall()
    return [
        {
            "id": item["id"],
            "insurer": item["insurer"],
            "product_name": item["product_name"],
            "category": item["category"],
            "sum_range": item["sum_range"],
            "note": item["note"],
        }
        for item in rows
    ]


def library_for_user(conn, user_id: int) -> list[dict]:
    row = membership(conn, user_id)
    if not row or row["member_status"] != "active" or row["org_status"] != "active":
        return []
    return [
        {
            "insurer": item["insurer"],
            "product_name": item["product_name"],
            "category": item["category"],
            "sum_range": item["sum_range"],
            "note": item["note"],
        }
        for item in list_products(conn, row["org_id"])
    ]


def add_product(conn, user_id: int, insurer: str, product_name: str, category: str, sum_range: str, note: str) -> tuple[bool, str]:
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return False, "只有机构管理员可以维护产品库。"
    name, err = _short_text(product_name, 40)
    if not name:
        return False, "请填写产品名称。" if not err else "产品名称" + err
    company, err = _short_text(insurer, 40)
    if company is None:
        return False, "保险公司" + err
    band, err = _short_text(sum_range, 40)
    if band is None:
        return False, "保额区间" + err
    remark, err = _short_text(note, 80)
    if remark is None:
        return False, "备注" + err
    if category not in PRODUCT_CATEGORIES:
        return False, "请选择寿险、重疾、医疗、意外或年金。"
    count = conn.execute("SELECT COUNT(*) FROM org_products WHERE org_id=?", (row["org_id"],)).fetchone()[0]
    if count >= 40:
        return False, "产品库最多 40 条。请先删掉不用的，再添加。"
    conn.execute(
        "INSERT INTO org_products(org_id, insurer, product_name, category, sum_range, note) VALUES(?,?,?,?,?,?)",
        (row["org_id"], company, name, category, band, remark),
    )
    return True, "已加入机构产品库。没填的项目会显示为未录入。"


def remove_product(conn, user_id: int, product_id: int) -> tuple[bool, str]:
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return False, "只有机构管理员可以维护产品库。"
    cur = conn.execute("DELETE FROM org_products WHERE id=? AND org_id=?", (product_id, row["org_id"]))
    if cur.rowcount != 1:
        return False, "产品库里没有这一条。"
    return True, "已从机构产品库删除。"


def list_groups(conn, org_id: int) -> list[dict]:
    groups = conn.execute("SELECT id, name FROM org_groups WHERE org_id=? ORDER BY id", (org_id,)).fetchall()
    found = []
    for group in groups:
        lead = conn.execute(
            "SELECT email FROM org_members WHERE org_id=? AND group_id=? AND role='supervisor' ORDER BY id",
            (org_id, group["id"]),
        ).fetchone()
        found.append({"id": group["id"], "name": group["name"], "supervisor": lead["email"] if lead else ""})
    return found


def create_group(conn, user_id: int, name: str, created_at: str) -> tuple[bool, str]:
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return False, "只有机构管理员可以建立小组。"
    cleaned, err = _short_text(name, 20)
    if not cleaned:
        return False, "请填写小组名称。" if not err else "小组名称" + err
    taken = conn.execute("SELECT 1 FROM org_groups WHERE org_id=? AND name=?", (row["org_id"], cleaned)).fetchone()
    if taken:
        return False, "已经有同名小组。"
    count = conn.execute("SELECT COUNT(*) FROM org_groups WHERE org_id=?", (row["org_id"],)).fetchone()[0]
    if count >= 20:
        return False, "小组最多 20 个。"
    conn.execute("INSERT INTO org_groups(org_id, name, created_at) VALUES(?,?,?)", (row["org_id"], cleaned, created_at))
    return True, "已建立小组。接下来可以指定主管。"


def assign_member(conn, user_id: int, email: str, group_id: int | None, role: str) -> tuple[bool, str]:
    row = _admin_row(conn, user_id)
    if not row or row["role"] != "admin" or row["member_status"] != "active":
        return False, "只有机构管理员可以指定主管。"
    if role not in ("member", "supervisor"):
        return False, "请选择主管或成员。"
    target = conn.execute(
        "SELECT id, role, email FROM org_members WHERE org_id=? AND email=?",
        (row["org_id"], email),
    ).fetchone()
    if not target:
        return False, "机构里没有这个邮箱。"
    if target["role"] == "admin":
        return False, "管理员不编入小组，仍然可以查看全部。"
    if role == "supervisor" and not group_id:
        return False, "请先选择小组，再指定主管。"
    if group_id:
        group = conn.execute("SELECT id FROM org_groups WHERE id=? AND org_id=?", (group_id, row["org_id"])).fetchone()
        if not group:
            return False, "没有这个小组。"
    else:
        group_id = None
    if role == "supervisor":
        conn.execute(
            "UPDATE org_members SET role='member' WHERE org_id=? AND group_id=? AND role='supervisor' AND email!=?",
            (row["org_id"], group_id, email),
        )
    conn.execute("UPDATE org_members SET role=?, group_id=? WHERE id=?", (role, group_id, target["id"]))
    if role == "supervisor":
        return True, "已指定主管。主管只能看本小组的用量，看不到客户内容。"
    return True, "已保存。这位同事按成员使用，只管理自己的案例。"


def monthly_counts(conn, user_id: int, month: str) -> tuple[str, list[dict]] | None:
    row = _admin_row(conn, user_id)
    if not row or row["member_status"] != "active" or row["role"] not in ("admin", "supervisor"):
        return None
    start = month + "-01"
    end = month + "-31"
    rows = []
    for member in _scoped_members(conn, row):
        counts = {"clause": 0, "pdf": 0, "sheet_in": 0}
        if member["user_id"]:
            found = conn.execute(
                "SELECT kind, SUM(count) AS n FROM usage_counts WHERE user_id=? AND day>=? AND day<=? GROUP BY kind",
                (member["user_id"], start, end),
            ).fetchall()
            for item in found:
                if item["kind"] in counts:
                    counts[item["kind"]] = int(item["n"] or 0)
        rows.append({
            "email": member["email"],
            "questions": counts["clause"],
            "reports": counts["pdf"],
            "imports": counts["sheet_in"],
        })
    return row["name"], rows


def record_trail(conn, user_id: int, operator: str, appellation: str, generated_at: str,
                 assumption_version: str, rule_version: str, input_hash: str) -> None:
    row = membership(conn, user_id)
    if not row or row["member_status"] != "active" or row["org_status"] != "active":
        return
    who = " ".join(str(operator or "").split())[:20]
    call = " ".join(str(appellation or "").split())[:40]
    if any(ord(ch) < 32 for ch in who + call):
        who, call = "", ""
    conn.execute(
        """INSERT INTO report_trail(org_id, user_id, operator, appellation, generated_at, assumption_version, rule_version, input_hash)
           VALUES(?,?,?,?,?,?,?,?)""",
        (row["org_id"], user_id, who or "", call or "", generated_at, assumption_version, rule_version, input_hash),
    )


def trail_list(conn, user_id: int) -> list[dict] | None:
    row = _admin_row(conn, user_id)
    if not row or row["member_status"] != "active" or row["role"] not in ("admin", "supervisor"):
        return None
    if row["role"] == "supervisor":
        if not row["group_id"]:
            return []
        people = conn.execute(
            "SELECT user_id FROM org_members WHERE org_id=? AND group_id=? AND user_id IS NOT NULL",
            (row["org_id"], row["group_id"]),
        ).fetchall()
        ids = [item["user_id"] for item in people]
        if not ids:
            return []
        marks = ",".join("?" for _ in ids)
        found = conn.execute(
            f"""SELECT operator, appellation, generated_at, assumption_version, rule_version, input_hash
                FROM report_trail WHERE org_id=? AND user_id IN ({marks}) ORDER BY id DESC LIMIT 80""",
            (row["org_id"], *ids),
        ).fetchall()
    else:
        found = conn.execute(
            """SELECT operator, appellation, generated_at, assumption_version, rule_version, input_hash
               FROM report_trail WHERE org_id=? ORDER BY id DESC LIMIT 80""",
            (row["org_id"],),
        ).fetchall()
    return [
        {
            "operator": item["operator"],
            "appellation": item["appellation"],
            "generated_at": shown_time(item["generated_at"]),
            "assumption_version": item["assumption_version"],
            "rule_version": item["rule_version"],
            "input_hash": item["input_hash"],
        }
        for item in found
    ]

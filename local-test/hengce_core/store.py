"""Sqlite path and HMAC secret for the demo site.

Accounts, bookings and applications live in one sqlite file. On a host with a
persistent disk, point ``HENGCE_DB`` at that file. ``DATABASE_URL`` may be a
``sqlite:`` URL and is used only when ``HENGCE_DB`` is not set. Other schemes
(for example Postgres) are recognized and not connected, so a driver can be
added here later without hunting through the server.

Session cookies and captcha tokens are HMAC-signed. ``HENGCE_SECRET`` is the
key. It is not a database. Set it in the environment when the disk is wiped on
restart; otherwise a key file is written next to the sqlite file and disappears
with that disk.
"""
from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse


def environ_value(name: str) -> str:
    """Prefer ``ZHIQUAN_*``. If it is unset, use the older ``HENGCE_*`` name."""
    if name.startswith("HENGCE_"):
        newer = os.environ.get("ZHIQUAN_" + name[len("HENGCE_"):])
        if newer is not None and str(newer).strip():
            return str(newer).strip()
    found = os.environ.get(name)
    if found is not None and str(found).strip():
        return str(found).strip()
    return ""


def resolve_sqlite_path(default: str, ini_value: str = "") -> str:
    """Pick the sqlite file. ``ZHIQUAN_DB`` wins, then ``HENGCE_DB``, then a sqlite ``DATABASE_URL``."""
    explicit = environ_value("HENGCE_DB")
    if explicit:
        return explicit
    url = (os.environ.get("DATABASE_URL") or "").strip()
    parsed = sqlite_file_from_url(url)
    if parsed:
        return parsed
    if url:
        print("[store] DATABASE_URL is set but only sqlite URLs are used today. "
              "Point ZHIQUAN_DB or HENGCE_DB at a sqlite file on a mounted disk, or add a driver "
              "for this URL in hengce_core/store.py.", file=sys.stderr)
    ini = (ini_value or "").strip()
    chosen = ini or default
    path = Path(chosen)
    if path.name == "zhiquan.db" and not path.exists():
        legacy = path.with_name("hengce.db")
        if legacy.is_file():
            return str(legacy)
    return chosen


def sqlite_file_from_url(url: str) -> str:
    """Return a filesystem path for sqlite URLs, or ``""`` when it is not sqlite."""
    if not url or not url.lower().startswith("sqlite:"):
        return ""
    if url.lower() in {"sqlite://", "sqlite:///:memory:", "sqlite::memory:"}:
        return ""
    # sqlite:////abs/path  and  sqlite:///rel  and  sqlite://path
    rest = url.split(":", 1)[1]
    if rest.startswith("///"):
        path = unquote(rest[3:])
    elif rest.startswith("//"):
        parsed = urlparse(url)
        path = unquote(parsed.path or "")
    else:
        path = unquote(rest)
    if not path or path == ":memory:":
        return ""
    return path


def resolve_secret(db_file: str) -> str:
    """HMAC key for session cookies and captcha tokens.

    ``HENGCE_SECRET`` survives a process restart without a disk. If it is unset,
    the key is stored beside the sqlite file so a process-only restart on the
    same disk keeps signatures valid.
    """
    env = environ_value("HENGCE_SECRET")
    if env:
        return env
    folder = Path(db_file).expanduser().parent
    new_path = folder / "zhiquan.secret"
    old_path = folder / "hengce.secret"
    try:
        for path in (new_path, old_path):
            if path.is_file():
                text = path.read_text(encoding="utf-8").strip()
                if text:
                    return text
        new_path.parent.mkdir(parents=True, exist_ok=True)
        text = secrets.token_hex(32)
        new_path.write_text(text + "\n", encoding="utf-8")
        os.chmod(new_path, 0o600)
        return text
    except OSError:
        print("[store] could not store the HMAC secret. Set ZHIQUAN_SECRET or HENGCE_SECRET so "
              "signed sessions and captcha tokens survive a restart.", file=sys.stderr)
        return secrets.token_hex(32)

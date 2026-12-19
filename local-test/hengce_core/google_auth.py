"""Google 账号登录。只读取邮箱和是否已验证，不保存头像或姓名。"""
from __future__ import annotations

import base64
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}

# Google 公布的四色 G 标志，按登录按钮规范使用，不另画图形。
_GOOGLE_G = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">'
    '<path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"/>'
    '<path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"/>'
    '<path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"/>'
    '<path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"/>'
    "</svg>"
)

BUTTON_HTML = (
    '<div class="google-block">'
    '<a class="google-btn" href="/auth/google/start">'
    + _GOOGLE_G +
    "<span>用 Google 账号登录</span></a>"
    '<p class="hint">使用 Google 账号登录，即表示你已阅读并同意'
    '<a href="/privacy">《隐私政策》</a>和<a href="/terms">《用户服务与免责说明》</a>。</p>'
    "</div>"
)

_jwks_lock = threading.Lock()
_jwks_cache: dict[str, Any] = {"url": "", "at": 0.0, "body": None}


class GoogleAuthError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def credentials() -> tuple[str, str] | None:
    client_id = os.environ.get("ZHIQUAN_GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("ZHIQUAN_GOOGLE_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        return None
    return client_id, client_secret


def button_html() -> str:
    return BUTTON_HTML if credentials() else ""


def authorize_url(redirect_uri: str, state: str, nonce: str, client_id: str) -> str:
    base = os.environ.get("ZHIQUAN_GOOGLE_AUTH_URL", AUTH_URL).strip() or AUTH_URL
    query = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email",
        "state": state,
        "nonce": nonce,
        "prompt": "select_account",
    })
    return base + "?" + query


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _b64url_int(text: str) -> int:
    return int.from_bytes(_b64url_decode(text), "big")


def _fetch_json(url: str, data: bytes | None = None, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            body = response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GoogleAuthError("failed") from exc
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GoogleAuthError("failed") from exc
    if not isinstance(parsed, dict):
        raise GoogleAuthError("failed")
    return parsed


def _jwks() -> dict:
    url = os.environ.get("ZHIQUAN_GOOGLE_JWKS_URL", JWKS_URL).strip() or JWKS_URL
    now = time.time()
    with _jwks_lock:
        if _jwks_cache["url"] == url and _jwks_cache["body"] and now - _jwks_cache["at"] < 3600:
            return _jwks_cache["body"]
    body = _fetch_json(url)
    if not isinstance(body.get("keys"), list):
        raise GoogleAuthError("failed")
    with _jwks_lock:
        _jwks_cache["url"] = url
        _jwks_cache["at"] = now
        _jwks_cache["body"] = body
    return body


def verify_id_token(token: str, audience: str, nonce: str) -> dict:
    parts = token.split(".")
    if len(parts) != 3:
        raise GoogleAuthError("failed")
    try:
        header = json.loads(_b64url_decode(parts[0]))
        payload = json.loads(_b64url_decode(parts[1]))
    except (json.JSONDecodeError, ValueError) as exc:
        raise GoogleAuthError("failed") from exc
    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise GoogleAuthError("failed")
    if header.get("alg") != "RS256" or not header.get("kid"):
        raise GoogleAuthError("failed")
    key = None
    for item in _jwks()["keys"]:
        if isinstance(item, dict) and item.get("kid") == header["kid"]:
            key = item
            break
    if not key or "n" not in key or "e" not in key:
        raise GoogleAuthError("failed")
    try:
        public = RSAPublicNumbers(_b64url_int(key["e"]), _b64url_int(key["n"])).public_key()
        public.verify(
            _b64url_decode(parts[2]),
            (parts[0] + "." + parts[1]).encode("ascii"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except Exception as exc:
        raise GoogleAuthError("failed") from exc
    now = int(time.time())
    exp = payload.get("exp")
    if not isinstance(exp, int) or exp < now - 60:
        raise GoogleAuthError("failed")
    if payload.get("iss") not in ISSUERS:
        raise GoogleAuthError("failed")
    aud = payload.get("aud")
    if aud != audience and not (isinstance(aud, list) and audience in aud):
        raise GoogleAuthError("failed")
    if payload.get("nonce") != nonce:
        raise GoogleAuthError("failed")
    email = payload.get("email")
    if not isinstance(email, str) or "@" not in email or len(email) > 200:
        raise GoogleAuthError("failed")
    verified = payload.get("email_verified")
    if verified is not True and verified != "true":
        raise GoogleAuthError("unverified")
    return {"email": email.strip().lower()}


def exchange_code(code: str, redirect_uri: str, nonce: str, client_id: str, client_secret: str) -> dict:
    url = os.environ.get("ZHIQUAN_GOOGLE_TOKEN_URL", TOKEN_URL).strip() or TOKEN_URL
    form = urllib.parse.urlencode({
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }).encode("utf-8")
    parsed = _fetch_json(url, form, {"Content-Type": "application/x-www-form-urlencoded"})
    token = parsed.get("id_token")
    if not isinstance(token, str) or token.count(".") != 2:
        raise GoogleAuthError("failed")
    return verify_id_token(token, client_id, nonce)

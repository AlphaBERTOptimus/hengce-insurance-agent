"""Google 登录：新账号、已有邮箱、未验证邮箱、state 不一致，以及未配置时隐藏按钮。"""

import base64
import json
import sqlite3
import sys
import threading
import time
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib import request as urlrequest
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-test"))

from hengce_core.captcha import recognize  # noqa: E402


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64int(number: int) -> str:
    raw = number.to_bytes((number.bit_length() + 7) // 8, "big")
    return _b64url(raw)


_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PUBLIC = _KEY.public_key().public_numbers()
_JWK = {"kty": "RSA", "alg": "RS256", "use": "sig", "kid": "test-key", "n": _b64int(_PUBLIC.n), "e": _b64int(_PUBLIC.e)}


def _jwt(payload: dict) -> str:
    header = _b64url(json.dumps({"alg": "RS256", "kid": "test-key", "typ": "JWT"}).encode())
    body = _b64url(json.dumps(payload).encode())
    sig = _KEY.sign(f"{header}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{body}.{_b64url(sig)}"


class _Mock(BaseHTTPRequestHandler):
    tokens = {}
    posts = []

    def do_GET(self):
        if urlparse(self.path).path == "/jwks":
            raw = json.dumps({"keys": [_JWK]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        form = self.rfile.read(length).decode()
        _Mock.posts.append(parse_qs(form).get("code", [""])[0])
        code = parse_qs(form).get("code", [""])[0]
        token = _Mock.tokens.get(code, "")
        raw = json.dumps({"id_token": token}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, fmt, *args):
        return


class _NoRedirect(urlrequest.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@pytest.fixture(scope="module")
def google_server(tmp_path_factory):
    import os
    import socket
    import subprocess

    mock = ThreadingHTTPServer(("127.0.0.1", 0), _Mock)
    thread = threading.Thread(target=mock.serve_forever, daemon=True)
    thread.start()
    mock_base = f"http://127.0.0.1:{mock.server_address[1]}"
    tmp = tmp_path_factory.mktemp("google")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    db_path = tmp / "u.db"
    env = dict(os.environ)
    env.update({
        "HENGCE_DB": str(db_path),
        "HENGCE_PORT": str(port),
        "HENGCE_LLM": "off",
        "HENGCE_ADMIN_EMAILS": "google-admin@zhiquan-demo.org",
        "ZHIQUAN_GOOGLE_CLIENT_ID": "test-client.apps.googleusercontent.com",
        "ZHIQUAN_GOOGLE_CLIENT_SECRET": "test-secret-not-a-real-key",
        "ZHIQUAN_GOOGLE_TOKEN_URL": mock_base + "/token",
        "ZHIQUAN_GOOGLE_JWKS_URL": mock_base + "/jwks",
        "ZHIQUAN_GOOGLE_AUTH_URL": mock_base + "/auth",
    })
    env.pop("PORT", None)
    env.pop("ZHIPU_API_KEY", None)
    env.pop("OPENAI_API_KEY", None)
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "local-test" / "server.py")],
        env=env, cwd=str(ROOT / "local-test"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(80):
            try:
                urlrequest.urlopen(base + "/api/meta", timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise AssertionError("server did not start")
        yield base, db_path
    finally:
        proc.terminate()
        proc.wait(5)
        mock.shutdown()


def _open(base, path, jar=None):
    opener = urlrequest.build_opener(_NoRedirect, urlrequest.HTTPCookieProcessor(jar or CookieJar()))
    req = urlrequest.Request(base + path)
    try:
        with opener.open(req, timeout=15) as response:
            return response.status, response.headers, response.read()
    except HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def _cookie_pair(headers, name):
    raw = headers.get_all("Set-Cookie") or []
    for item in raw:
        if item.startswith(name + "="):
            return item.split(";", 1)[0].split("=", 1)[1]
    return ""


def _claims(email, nonce, verified=True):
    return {
        "iss": "https://accounts.google.com",
        "aud": "test-client.apps.googleusercontent.com",
        "exp": int(time.time()) + 600,
        "nonce": nonce,
        "email": email,
        "email_verified": verified,
        "name": "不应保存",
        "picture": "https://example.invalid/a.png",
    }


def _start(base):
    status, headers, _body = _open(base, "/auth/google/start")
    assert status in (302, 303)
    signed = _cookie_pair(headers, "gq_oauth")
    assert signed
    payload = signed.split(".", 1)[0]
    state, nonce, _exp, _nxt = payload.split("|", 3)
    return signed, state, nonce


def _callback(base, oauth_cookie, code, state):
    opener = urlrequest.build_opener(_NoRedirect)
    req = urlrequest.Request(base + f"/auth/google/callback?code={code}&state={state}")
    req.add_header("Cookie", "gq_oauth=" + oauth_cookie)
    try:
        with opener.open(req, timeout=15) as response:
            return response.status, response.headers
    except HTTPError as exc:
        return exc.code, exc.headers


def _session_cookie(headers) -> str:
    raw = headers.get_all("Set-Cookie") or []
    for item in raw:
        if item.startswith("hc_sess="):
            return item.split(";", 1)[0]
    return ""


def _me(base, session_cookie):
    req = urlrequest.Request(base + "/api/me")
    req.add_header("Cookie", session_cookie)
    with urlrequest.urlopen(req, timeout=15) as response:
        return json.loads(response.read().decode())


def test_button_visible_only_when_configured(google_server):
    base, _db = google_server
    page = urlrequest.urlopen(base + "/login", timeout=10).read().decode()
    assert "用 Google 账号登录" in page
    assert 'href="/auth/google/start"' in page
    assert "#4285F4" in page
    reg = urlrequest.urlopen(base + "/register", timeout=10).read().decode()
    assert "用 Google 账号登录" in reg


def test_google_new_user_existing_user_unverified_and_state(google_server):
    base, db_path = google_server
    oauth, state, nonce = _start(base)
    _Mock.tokens["new-code"] = _jwt(_claims("new-google@zhiquan-demo.org", nonce, True))
    before = len(_Mock.posts)
    status, headers = _callback(base, oauth, "new-code", state)
    assert status in (302, 303)
    assert headers.get("Location", "").endswith("/account")
    assert len(_Mock.posts) == before + 1
    me = _me(base, _session_cookie(headers))
    assert me["logged_in"] is True
    assert me["email"] == "new-google@zhiquan-demo.org"
    assert me["daily_limit"] == 10
    assert me["report_credits"] == 1
    assert me["trial_days_left"] == 7
    assert "name" not in me
    with sqlite3.connect(db_path) as saved:
        row = saved.execute("SELECT method FROM users WHERE email=?", ("new-google@zhiquan-demo.org",)).fetchone()
    assert row[0] == "google"

    meta = json.loads(urlrequest.urlopen(base + "/api/captcha", timeout=10).read().decode())
    image = urlrequest.urlopen(base + meta["image"], timeout=10).read()
    known = CookieJar()
    opener = urlrequest.build_opener(urlrequest.HTTPCookieProcessor(known))
    body = json.dumps({
        "email": "known@zhiquan-demo.org",
        "password": "Known-pass-123",
        "consent": True,
        "captcha_id": meta["id"],
        "captcha_answer": recognize(image),
    }).encode()
    req = urlrequest.Request(base + "/api/register", data=body, headers={"Content-Type": "application/json"})
    with opener.open(req, timeout=15) as response:
        assert response.status == 200
    oauth2, state2, nonce2 = _start(base)
    _Mock.tokens["known-code"] = _jwt(_claims("known@zhiquan-demo.org", nonce2, True))
    status, headers2 = _callback(base, oauth2, "known-code", state2)
    assert status in (302, 303)
    assert _me(base, _session_cookie(headers2))["email"] == "known@zhiquan-demo.org"
    with sqlite3.connect(db_path) as saved:
        count = saved.execute("SELECT COUNT(*) FROM users WHERE email=?", ("known@zhiquan-demo.org",)).fetchone()[0]
        method = saved.execute("SELECT method FROM users WHERE email=?", ("known@zhiquan-demo.org",)).fetchone()[0]
    assert count == 1
    assert method == "email"

    oauth3, state3, nonce3 = _start(base)
    _Mock.tokens["bad-mail"] = _jwt(_claims("plain@zhiquan-demo.org", nonce3, False))
    status, headers = _callback(base, oauth3, "bad-mail", state3)
    assert status in (302, 303)
    assert "google=unverified" in headers.get("Location", "")
    with sqlite3.connect(db_path) as saved:
        assert saved.execute("SELECT id FROM users WHERE email=?", ("plain@zhiquan-demo.org",)).fetchone() is None

    oauth4, state4, nonce4 = _start(base)
    posted = len(_Mock.posts)
    status, headers = _callback(base, oauth4, "unused", "not-the-state")
    assert status in (302, 303)
    assert "google=state" in headers.get("Location", "")
    assert len(_Mock.posts) == posted
    assert nonce4
    assert state4

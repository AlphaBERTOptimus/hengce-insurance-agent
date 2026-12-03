"""发信。当前只接 Resend 的 HTTP API。换服务商时另写一个 Mailer.send。"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

RESEND_URL = "https://api.resend.com/emails"
DEFAULT_PUBLIC_URL = "https://hengce-assistant.onrender.com"


class Mailer:
    def send(self, to: str, subject: str, text: str) -> bool:
        raise NotImplementedError


class ResendMailer(Mailer):
    def __init__(self, api_key: str, sender: str, url: str = RESEND_URL):
        self.api_key = api_key
        self.sender = sender
        self.url = url

    def send(self, to: str, subject: str, text: str) -> bool:
        payload = {"from": self.sender, "to": [to], "subject": subject, "text": text}
        req = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": "Bearer " + self.api_key,
                "Content-Type": "application/json",
                "User-Agent": "hengce",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return 200 <= resp.status < 300
        except Exception as exc:
            print(f"[mail] 发送失败：{type(exc).__name__}", file=sys.stderr)
            return False


def configured_mailer() -> Mailer | None:
    key = (os.environ.get("RESEND_API_KEY") or "").strip()
    sender = (os.environ.get("HENGCE_MAIL_FROM") or "").strip()
    if not key or not sender:
        return None
    url = (os.environ.get("HENGCE_MAIL_API_URL") or RESEND_URL).strip() or RESEND_URL
    return ResendMailer(key, sender, url)


def public_base() -> str:
    return (os.environ.get("HENGCE_PUBLIC_URL") or DEFAULT_PUBLIC_URL).strip().rstrip("/")

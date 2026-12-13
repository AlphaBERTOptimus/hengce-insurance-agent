"""发信。配了 Resend 或 SMTP 才返回发信器；都没配就返回 None，调用方不得假装已经发出。"""
from __future__ import annotations

import json
import os
import smtplib
import sys
import urllib.request
from email.message import EmailMessage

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
                "User-Agent": "zhiquan",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return 200 <= resp.status < 300
        except Exception as exc:
            print(f"[mail] 发送失败：{type(exc).__name__}", file=sys.stderr)
            return False


class SmtpMailer(Mailer):
    def __init__(self, host: str, port: int, user: str, password: str, sender: str, use_tls: bool = True):
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.sender = sender
        self.use_tls = use_tls

    def send(self, to: str, subject: str, text: str) -> bool:
        msg = EmailMessage()
        msg["From"] = self.sender
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(text)
        try:
            with smtplib.SMTP(self.host, self.port, timeout=15) as smtp:
                smtp.ehlo()
                if self.use_tls:
                    smtp.starttls()
                    smtp.ehlo()
                if self.user:
                    smtp.login(self.user, self.password)
                smtp.send_message(msg)
            return True
        except Exception as exc:
            print(f"[mail] 发送失败：{type(exc).__name__}", file=sys.stderr)
            return False


def _with_display_name(sender: str) -> str:
    """没有显示名时用品牌名。已写好的「名字 <邮箱>」保持原样，方便测试和部署覆盖。"""
    if "<" in sender:
        return sender
    if "@" in sender:
        from .gap_workbench.brand import brand
        return f"{brand()['name']} <{sender}>"
    return sender


def configured_mailer() -> Mailer | None:
    """有发信配置才返回对象。Resend 优先，否则看 SMTP。缺任何必要项都返回 None。"""
    key = (os.environ.get("RESEND_API_KEY") or "").strip()
    from .store import environ_value
    sender = _with_display_name(environ_value("HENGCE_MAIL_FROM"))
    if key and sender:
        url = (environ_value("HENGCE_MAIL_API_URL") or RESEND_URL).strip() or RESEND_URL
        return ResendMailer(key, sender, url)
    host = (os.environ.get("SMTP_HOST") or "").strip()
    smtp_from = _with_display_name((os.environ.get("SMTP_FROM") or sender).strip())
    if host and smtp_from:
        port_raw = (os.environ.get("SMTP_PORT") or "587").strip()
        try:
            port = int(port_raw)
        except ValueError:
            port = 587
        tls = (os.environ.get("SMTP_TLS") or "1").strip().lower() not in ("0", "false", "no", "off")
        return SmtpMailer(
            host,
            port,
            (os.environ.get("SMTP_USER") or "").strip(),
            os.environ.get("SMTP_PASSWORD") or "",
            smtp_from,
            tls,
        )
    return None


def public_base() -> str:
    from .store import environ_value
    return (environ_value("HENGCE_PUBLIC_URL") or DEFAULT_PUBLIC_URL).strip().rstrip("/")

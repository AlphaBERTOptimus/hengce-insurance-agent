"""测试里解开服务端字符图。答案不从接口 JSON 读取。"""
import json
import urllib.request

from hengce_core.captcha import recognize


def solve(base: str) -> dict:
    with urllib.request.urlopen(base + "/api/captcha", timeout=10) as r:
        meta = json.loads(r.read().decode())
    with urllib.request.urlopen(base + meta["image"], timeout=10) as r:
        image = r.read()
    assert "answer" not in meta
    return {"captcha_id": meta["id"], "captcha_answer": recognize(image)}


def stamp(base: str, payload: dict) -> dict:
    out = dict(payload)
    out.update(solve(base))
    return out

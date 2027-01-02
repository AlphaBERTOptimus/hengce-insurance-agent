"""品牌文案只从 web/brand.json 读取。改名时改这一份。"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

BRAND_PATH = Path(__file__).resolve().parents[2] / "web" / "brand.json"


@lru_cache(maxsize=1)
def _raw() -> dict:
    return json.loads(BRAND_PATH.read_text(encoding="utf-8"))


def brand(lang: str = "zh") -> dict[str, str]:
    data = _raw()
    zh = dict(data.get("zh") or {})
    if lang == "zh" or lang not in ("en", "tw"):
        return zh
    pack = dict(data.get(lang) or {})
    merged = dict(zh)
    merged.update({key: value for key, value in pack.items() if value})
    return merged


def demo_video_url() -> str:
    return str(_raw().get("demo_video_url") or "").strip()


def apply_brand(text: str, lang: str = "zh") -> str:
    """把模板里的品牌占位符换成 brand.json。页面源文件不再写死名称。"""
    pack = brand(lang)
    logo = str(_raw().get("logo") or "/brand/logo.png")
    return (
        text.replace("__BRAND_LOGO__", logo)
        .replace("__BRAND_SIGNATURE__", pack["signature"])
        .replace("__BRAND_ASSISTANT__", pack["assistant"])
        .replace("__BRAND_PRODUCT__", pack["product"])
        .replace("__BRAND_ROLE__", pack["role"])
        .replace("__BRAND_TAGLINE__", pack.get("tagline", ""))
        .replace("__BRAND_NAME__", pack["name"])
        .replace("__BRAND_SEAL__", pack["seal"])
    )

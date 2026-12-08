"""Pluggable OpenAI-compatible model settings. Keys stay in the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from .paths import repo_root


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str | None
    model: str
    provider: str
    router_temperature: float
    answer_temperature: float
    host: str
    port: int

    @property
    def llm_enabled(self) -> bool:
        return bool(self.api_key.strip())


def load_settings() -> Settings:
    load_dotenv(repo_root() / ".env", override=False)

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    dashscope_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
    model = os.getenv("LLM_MODEL", "").strip() or os.getenv("OPENAI_MODEL", "").strip()

    if openai_key:
        provider = "openai"
        api_key = openai_key
        model = model or "gpt-4o-mini"
    elif dashscope_key:
        provider = "dashscope"
        api_key = dashscope_key
        base_url = base_url or "https://dashscope.aliyuncs.com/compatible-mode/v1"
        model = model or "qwen-plus"
    elif deepseek_key:
        provider = "deepseek"
        api_key = deepseek_key
        base_url = base_url or "https://api.deepseek.com/v1"
        model = model or "deepseek-chat"
    else:
        provider = "none"
        api_key = ""
        model = model or ""

    return Settings(
        api_key=api_key,
        base_url=base_url,
        model=model,
        provider=provider,
        router_temperature=float(os.getenv("ROUTER_TEMPERATURE", "0")),
        answer_temperature=float(os.getenv("ANSWER_TEMPERATURE", "0.3")),
        host=os.getenv("APP_HOST", "0.0.0.0"),
        port=int(os.getenv("APP_PORT", "47231")),
    )

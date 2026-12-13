"""Locate repository data files whether the process starts from the repo root."""

from __future__ import annotations

import os
from pathlib import Path


def repo_root() -> Path:
    env = os.getenv("ZHIQUAN_ROOT") or os.getenv("HENGCE_ROOT")
    if env:
        return Path(env).resolve()
    start = Path(__file__).resolve().parent
    for candidate in (start, *start.parents):
        if (candidate / "data" / "products.json").is_file():
            return candidate
    raise FileNotFoundError("找不到演示数据目录。请在仓库根目录运行，或设置 ZHIQUAN_ROOT。")


def data_dir() -> Path:
    return repo_root() / "data"


def kb_dir() -> Path:
    return data_dir() / "kb"


def products_path() -> Path:
    return data_dir() / "products.json"


def intents_path() -> Path:
    return repo_root() / "intents" / "intents.yaml"


def intent_catalog_path() -> Path:
    return Path(__file__).resolve().parent / "intents" / "catalog.yaml"


def skills_dir() -> Path:
    return repo_root() / "skills"


def queries_path() -> Path:
    return repo_root() / "eval" / "queries.json"


def reports_dir() -> Path:
    path = repo_root() / "eval" / "reports"
    path.mkdir(parents=True, exist_ok=True)
    return path

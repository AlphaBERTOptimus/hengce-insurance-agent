"""词表只从环境变量读取。没设置时跳过整库扫描；设置后命中 kb、web 或代码就失败。"""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-test"))

from hengce_core.banned_terms import scan_paths, scan_repo, terms_from_env  # noqa: E402


def test_banned_terms_skip_when_unset(monkeypatch):
    monkeypatch.delenv("ZHIQUAN_BANNED_TERMS", raising=False)
    monkeypatch.delenv("HENGCE_BANNED_TERMS", raising=False)
    assert terms_from_env() == []


def test_banned_terms_repo_scan():
    raw = (os.environ.get("ZHIQUAN_BANNED_TERMS") or os.environ.get("HENGCE_BANNED_TERMS") or "").strip()
    if not raw:
        pytest.skip("banned-term list unset")
    hits = scan_repo()
    assert hits == []


def test_scanner_matches_plaintext_and_unicode_escape(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text("seen PLAINWORD and also \\u6d4b\n", encoding="utf-8")
    assert scan_paths([tmp_path], ["PLAINWORD"])
    assert scan_paths([tmp_path], ["测"])
    assert scan_paths([tmp_path], ["absent-token"]) == []

"""中英文案键必须成对。缺一个键，语言切换会露出键名。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_gap_locale_keys_match():
    folder = ROOT / "local-test" / "web" / "i18n"
    zh = json.loads((folder / "zh.json").read_text(encoding="utf-8"))
    en = json.loads((folder / "en.json").read_text(encoding="utf-8"))
    assert set(zh) == set(en)

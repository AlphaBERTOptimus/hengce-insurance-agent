"""用户能看到的页面和模板不再保留旧品牌名。改名只改 brand.json。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD = "衡策"


def test_static_pages_do_not_use_the_old_brand():
    roots = [
        ROOT / "local-test" / "web",
        ROOT / "docs",
        ROOT / "insurance_assistant" / "static",
    ]
    offenders = []
    for folder in roots:
        for path in folder.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix.lower() not in {".html", ".js", ".svg", ".webmanifest"}:
                continue
            if OLD in path.read_text(encoding="utf-8"):
                offenders.append(str(path.relative_to(ROOT)))
    server = (ROOT / "local-test" / "server.py").read_text(encoding="utf-8")
    assert OLD not in server
    assert offenders == []


def test_brand_config_is_zhiquan():
    import json

    data = json.loads((ROOT / "local-test" / "web" / "brand.json").read_text(encoding="utf-8"))
    assert data["zh"]["name"] == "知全"
    assert data["zh"]["signature"] == "知全 · 保险经纪人助理"
    assert data["zh"]["seal"] == "知"
    assert data["en"]["name"] == "Zhiquan"
    assert data["en"]["signature"] == "Zhiquan · Insurance Broker Assistant"
    assert data["zh"]["tagline"] == "Clarity, before coverage."
    assert data["logo"] == "/brand/logo.png"
    assert (ROOT / "local-test" / "web" / "brand" / "logo.png").is_file()
    assert (ROOT / "local-test" / "web" / "brand" / "logo-horizontal.svg").is_file()
    assert (ROOT / "local-test" / "web" / "brand" / "logo-mark.svg").is_file()
    assert (ROOT / "local-test" / "web" / "brand" / "favicon.ico").is_file()

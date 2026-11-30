"""CJK font lookup for family-plan PDFs. Filesystem and platform are mocked."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from insurance_assistant.config import Settings
from insurance_assistant.family import cjk_font
from insurance_assistant.family.cjk_font import (
    ENV_VAR,
    NO_FONT_MESSAGE,
    CjkFontError,
    override_font_message,
    platform_font_candidates,
    probe_cjk_font,
    resolve_cjk_font,
    windows_fonts_dir,
)
from insurance_assistant.family.hk import sample_hk_family
from insurance_assistant.family.planner import plan_family
from insurance_assistant.web import create_app

WQY = Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")
DROID = Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf")
WINDOWS_NAMES = ("msyh.ttc", "msyh.ttf", "simhei.ttf", "simsun.ttc")


def _windows_env() -> dict[str, str]:
    return {"WINDIR": r"C:\Windows", "SystemRoot": r"C:\Windows"}


def _present(*names: str):
    allowed = set(names)

    def is_file(path: Path) -> bool:
        return path.name in allowed

    return is_file


def _accept(_path: Path) -> int:
    return 0


def test_windows_candidates_follow_windir_and_prefer_msyh():
    env = {"WINDIR": r"D:\WinNT"}
    paths = platform_font_candidates("win32", env)
    assert paths[0] == windows_fonts_dir(env) / "msyh.ttc"
    assert [path.name for path in paths[:4]] == list(WINDOWS_NAMES)
    assert "WinNT" in str(paths[0])
    assert "msyh.ttc" in str(paths[0])


def test_resolver_picks_msyh_on_a_typical_windows_install():
    chosen = resolve_cjk_font(
        environ=_windows_env(),
        platform="win32",
        is_file=_present("msyh.ttc", "msyh.ttf", "simhei.ttf", "simsun.ttc"),
        probe=_accept,
    )
    assert chosen.path.name == "msyh.ttc"
    assert chosen.path.parent == windows_fonts_dir(_windows_env())
    assert chosen.index == 0


def test_windows_falls_through_the_documented_faces():
    cases = (
        (("msyh.ttf", "simhei.ttf", "simsun.ttc"), "msyh.ttf"),
        (("simhei.ttf", "simsun.ttc"), "simhei.ttf"),
        (("simsun.ttc",), "simsun.ttc"),
    )
    for present, expected in cases:
        chosen = resolve_cjk_font(
            environ=_windows_env(),
            platform="win32",
            is_file=_present(*present),
            probe=_accept,
        )
        assert chosen.path.name == expected


def test_unusable_msyh_collection_falls_through_to_the_next_face():
    def probe(path: Path) -> int | None:
        if path.name == "msyh.ttc":
            return None
        return 0

    chosen = resolve_cjk_font(
        environ=_windows_env(),
        platform="win32",
        is_file=_present("msyh.ttc", "msyh.ttf", "simhei.ttf"),
        probe=probe,
    )
    assert chosen.path.name == "msyh.ttf"


def test_ttc_uses_a_later_face_when_index_zero_cannot_render():
    def probe(path: Path) -> int | None:
        return 1 if path.suffix.lower() == ".ttc" else 0

    chosen = resolve_cjk_font(
        environ=_windows_env(),
        platform="win32",
        is_file=_present("msyh.ttc"),
        probe=probe,
    )
    assert chosen.path.name == "msyh.ttc"
    assert chosen.index == 1


def test_env_override_beats_an_installed_windows_font():
    chosen = resolve_cjk_font(
        environ={**_windows_env(), ENV_VAR: "/fonts/custom.ttf"},
        platform="win32",
        is_file=lambda path: path.name in {"custom.ttf", "msyh.ttc"},
        probe=_accept,
    )
    assert chosen.path == Path("/fonts/custom.ttf")


def test_missing_or_unusable_override_does_not_fall_through():
    with pytest.raises(CjkFontError) as missing:
        resolve_cjk_font(
            environ={ENV_VAR: "/fonts/missing.ttf"},
            platform="linux",
            is_file=_present("wqy-microhei.ttc"),
            probe=_accept,
        )
    assert "missing.ttf" in str(missing.value)
    assert ENV_VAR in str(missing.value)

    with pytest.raises(CjkFontError) as unusable:
        resolve_cjk_font(
            environ={ENV_VAR: "/fonts/bad.ttc"},
            platform="linux",
            is_file=lambda path: True,
            probe=lambda path: None,
        )
    assert str(unusable.value) == override_font_message("/fonts/bad.ttc")


def test_no_font_error_is_chinese_and_names_the_env_var():
    with pytest.raises(CjkFontError) as caught:
        resolve_cjk_font(
            environ={},
            platform="linux",
            is_file=lambda path: False,
            probe=_accept,
        )
    message = str(caught.value)
    assert message == NO_FONT_MESSAGE
    assert "中文字体" in message
    assert "fonts-wqy-microhei" in message
    assert ENV_VAR in message


def test_macos_prefers_pingfang_over_songti():
    chosen = resolve_cjk_font(
        environ={},
        platform="darwin",
        is_file=_present("PingFang.ttc", "Songti.ttc", "STHeiti Light.ttc"),
        probe=_accept,
    )
    assert chosen.path.name == "PingFang.ttc"
    assert chosen.path.as_posix() == "/System/Library/Fonts/PingFang.ttc"


def test_linux_prefers_wqy_then_noto_then_droid():
    wqy = resolve_cjk_font(
        environ={},
        platform="linux",
        is_file=_present("wqy-microhei.ttc", "NotoSansCJK-Regular.ttc", "DroidSansFallbackFull.ttf"),
        probe=_accept,
    )
    assert wqy.path.name == "wqy-microhei.ttc"
    assert wqy.path.as_posix() == "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"

    noto = resolve_cjk_font(
        environ={},
        platform="linux",
        is_file=_present("NotoSansCJK-Regular.ttc", "DroidSansFallbackFull.ttf"),
        probe=_accept,
    )
    assert noto.path.as_posix() == "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"

    droid = resolve_cjk_font(
        environ={},
        platform="linux",
        is_file=_present("DroidSansFallbackFull.ttf"),
        probe=_accept,
    )
    assert droid.path == DROID


def _client() -> TestClient:
    settings = Settings(
        api_key="",
        base_url=None,
        model="",
        provider="none",
        router_temperature=0,
        answer_temperature=0.3,
        host="127.0.0.1",
        port=9,
    )
    return TestClient(create_app(settings))


def test_plan_endpoints_return_json_when_the_font_is_missing(monkeypatch):
    def explode(*_args, **_kwargs):
        raise CjkFontError(NO_FONT_MESSAGE)

    monkeypatch.setattr(cjk_font, "resolve_cjk_font", explode)
    client = _client()
    example = client.post("/api/plan/example", json={"market": "cn"})
    assert example.status_code == 500
    assert example.headers["content-type"].startswith("application/json")
    body = example.json()
    assert body["ok"] is False
    assert body["error"] == NO_FONT_MESSAGE

    created = {
        "complete": True,
        "profile": sample_hk_family(),
        "answer": "已排好",
        "skills": [],
        "plan": {"id": "fontmiss", "market": "hk", "currency": "HKD", "draft": True},
        "draft": True,
    }
    client.app.state.service.plans["fontmiss"] = created
    confirm = client.post("/api/plan/fontmiss/confirm", json={"advisor_name": "演示顾问"})
    display = client.post("/api/plan/fontmiss/display", json={"currency": "USD"})
    chat = client.post("/api/chat", json={"message": "用示例家庭做家庭保障规划", "market": "cn"})
    for response in (confirm, display, chat):
        assert response.status_code == 500
        assert response.headers["content-type"].startswith("application/json")
        assert response.json()["error"] == NO_FONT_MESSAGE


def test_installed_wqy_renders_simplified_and_traditional():
    if not WQY.is_file():
        pytest.skip("wqy-microhei is not installed")
    assert probe_cjk_font(WQY) == 0


def test_installed_droid_renders_simplified_and_traditional():
    if not DROID.is_file():
        pytest.skip("Droid Sans Fallback is not installed")
    assert probe_cjk_font(DROID) == 0


def _pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_family_pdfs_generate_when_wqy_is_missing(monkeypatch):
    if not DROID.is_file():
        pytest.skip("no fallback CJK font to simulate a machine without wqy")
    cjk_font.clear_cjk_font_cache()
    monkeypatch.delenv(ENV_VAR, raising=False)
    real = cjk_font._is_file

    def hide_wqy(path: Path) -> bool:
        if "wqy" in str(path).lower():
            return False
        return real(path)

    monkeypatch.setattr(cjk_font, "_is_file", hide_wqy)
    try:
        chosen = resolve_cjk_font()
        assert "wqy" not in str(chosen.path).lower()
        assert chosen.path.is_file()

        mainland = plan_family({}, "用示例家庭做家庭保障规划", use_sample=True)
        mainland_text = _pdf_text(Path(mainland["pdf_path"]))
        assert "草稿，不得发给客户" in mainland_text
        assert mainland["plan"]["gap"]["premium_budget"] == 40_000

        confirmed = plan_family(
            {},
            "用示例家庭做家庭保障规划",
            use_sample=True,
            draft=False,
            advisor_name="演示顾问",
        )
        confirmed_text = _pdf_text(Path(confirmed["pdf_path"]))
        assert "顾问已确认底稿" in confirmed_text
        assert "演示顾问" in confirmed_text
        assert confirmed["plan"]["draft"] is False

        hong_kong = plan_family(
            {},
            "用示例家庭做家庭保障规划",
            use_sample=True,
            market="hk",
            currency="HKD",
        )
        hk_text = _pdf_text(Path(hong_kong["pdf_path"]))
        assert "草稿，不得發給客戶" in hk_text
        assert "切勿先行退保" in hk_text
        assert hong_kong["plan"]["gap"]["premium_budget"] == 120_000

        hk_confirmed = plan_family(
            {},
            "用示例家庭做家庭保障规划",
            use_sample=True,
            market="hk",
            currency="USD",
            draft=False,
            advisor_name="演示顾问",
        )
        hk_confirmed_text = _pdf_text(Path(hk_confirmed["pdf_path"]))
        assert "持牌顧問已確認底稿" in hk_confirmed_text
        assert hk_confirmed["plan"]["currency"] == "USD"
        assert hk_confirmed["plan"]["draft"] is False
    finally:
        cjk_font.clear_cjk_font_cache()

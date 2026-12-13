"""Find a CJK font that fpdf2 can embed, without a hard-coded Linux path."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from fpdf import FPDF

ENV_VAR = "ZHIQUAN_PDF_FONT"
LEGACY_ENV_VAR = "HENGCE_PDF_FONT"

NO_FONT_MESSAGE = (
    "没有找到可用的中文字体，无法生成规划 PDF。"
    "请安装一款常见中文字体后重试："
    "Windows 可使用微软雅黑（msyh.ttc）或黑体（simhei.ttf）；"
    "macOS 可使用苹方（PingFang）或华文黑体（STHeiti）；"
    "Linux 可安装 fonts-wqy-microhei 或 fonts-noto-cjk。"
    "也可以设置环境变量 ZHIQUAN_PDF_FONT，指向本机的 .ttf、.otf 或 .ttc 字体文件。"
)

# Windows names are tried in this order. Microsoft YaHei covers the demo's
# simplified and traditional copy; the later faces are backups.
WINDOWS_FONT_NAMES = (
    "msyh.ttc",
    "msyh.ttf",
    "simhei.ttf",
    "simsun.ttc",
    "msyhbd.ttc",
    "msjh.ttc",
    "mingliub.ttc",
    "simkai.ttf",
    "simfang.ttf",
)

MAC_FONTS = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
)

LINUX_FONTS = (
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/wqy-microhei/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
    "/usr/share/fonts/opentype/noto/NotoSansCJKtc-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJKsc-Regular.otf",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/opentype/source-han-sans/SourceHanSansSC-Regular.otf",
    "/usr/share/fonts/adobe-source-han-sans/SourceHanSansSC-Regular.otf",
    # WSL can see the Windows fonts without installing a Linux face.
    "/mnt/c/Windows/Fonts/msyh.ttc",
    "/mnt/c/Windows/Fonts/msyh.ttf",
    "/mnt/c/Windows/Fonts/simhei.ttf",
    "/mnt/c/Windows/Fonts/simsun.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/truetype/droid/DroidSansFallback.ttf",
)

_FONT_SUFFIXES = {".ttf", ".otf", ".ttc", ".otc"}
_PROBE_TEXT = "发给客户 發給客戶"
_cache: CjkFont | None = None
_cache_token: str | None = None


class CjkFontError(RuntimeError):
    """No CJK font could be loaded for a family-plan PDF."""


@dataclass(frozen=True)
class CjkFont:
    path: Path
    index: int = 0


def override_font_message(raw: str) -> str:
    return (
        f"环境变量 {ENV_VAR} 指向的字体无法用于生成 PDF：{raw}。"
        "请改为可用的中文字体文件（.ttf、.otf 或 .ttc），"
        "或取消该变量，改用系统已安装的中文字体。"
    )


def clear_cjk_font_cache() -> None:
    global _cache, _cache_token
    _cache = None
    _cache_token = None


def normalize_platform(name: str) -> str:
    lowered = name.lower()
    if lowered.startswith("win"):
        return "windows"
    if lowered == "darwin" or lowered.startswith("mac"):
        return "darwin"
    return "linux"


def windows_fonts_dir(environ: Mapping[str, str]) -> Path:
    windir = environ.get("WINDIR") or environ.get("SystemRoot") or r"C:\Windows"
    return Path(windir) / "Fonts"


def platform_font_candidates(platform: str, environ: Mapping[str, str] | None = None) -> list[Path]:
    """Static, ordered candidates for one operating system. Does not touch fontconfig."""
    system = normalize_platform(platform)
    env = environ if environ is not None else os.environ
    if system == "windows":
        directory = windows_fonts_dir(env)
        return [directory / name for name in WINDOWS_FONT_NAMES]
    if system == "darwin":
        paths = [Path(item) for item in MAC_FONTS]
        home = Path.home()
        paths.append(home / "Library" / "Fonts" / "Arial Unicode.ttf")
        return paths
    return [Path(item) for item in LINUX_FONTS]


def resolve_cjk_font(
    *,
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
    is_file: Callable[[Path], bool] | None = None,
    probe: Callable[[Path], int | None] | None = None,
) -> CjkFont:
    """Return a font fpdf2 can embed.

    Search order is ``HENGCE_PDF_FONT``, then the current platform's common
    CJK faces. A file is accepted only when ``probe`` can render simplified
    and traditional sample text (the default probe does that with fpdf2).
    """
    global _cache, _cache_token
    env = os.environ if environ is None else environ
    system = normalize_platform(sys.platform if platform is None else platform)
    file_ok = _is_file if is_file is None else is_file
    check = probe_cjk_font if probe is None else probe
    override = _clean_override(env.get(ENV_VAR, "") or env.get(LEGACY_ENV_VAR, ""))
    injected = environ is not None or platform is not None or is_file is not None or probe is not None
    token = f"{system}|{override}"
    if not injected and _cache is not None and _cache_token == token:
        return _cache

    chosen = _select(env, system, file_ok, check, override)
    if not injected:
        _cache = chosen
        _cache_token = token
    return chosen


def use_cjk_font(pdf: FPDF, family: str = "hei") -> CjkFont:
    font = resolve_cjk_font()
    try:
        pdf.add_font(family, "", font.path, collection_font_number=font.index)
    except OSError as exc:
        clear_cjk_font_cache()
        raise CjkFontError(NO_FONT_MESSAGE) from exc
    return font


def probe_cjk_font(path: Path) -> int | None:
    """Return a TTC face index fpdf2 can render, or None.

    Collections are tried at the first few indices. fpdf2 embeds index 0 of
    WenQuanYi Micro Hei and Microsoft YaHei; some CJK packs put a usable
    simplified or traditional face later in the file.
    """
    indices = (0, 1, 2, 3) if path.suffix.lower() in {".ttc", ".otc"} else (0,)
    for index in indices:
        if _renders(path, index):
            return index
    return None


def _select(
    env: Mapping[str, str],
    system: str,
    file_ok: Callable[[Path], bool],
    check: Callable[[Path], int | None],
    override: str,
) -> CjkFont:
    if override:
        path = Path(override).expanduser()
        if file_ok(path):
            index = check(path)
            if index is not None:
                return CjkFont(path, index)
        raise CjkFontError(override_font_message(override))

    seen: set[str] = set()
    for path in _candidate_paths(system, env):
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        if not file_ok(path):
            continue
        index = check(path)
        if index is None:
            continue
        return CjkFont(path, index)
    raise CjkFontError(NO_FONT_MESSAGE)


def _candidate_paths(system: str, env: Mapping[str, str]) -> list[Path]:
    paths = platform_font_candidates(system, env)
    if system == "linux":
        paths.extend(fontconfig_cjk_files())
    return paths


def fontconfig_cjk_files() -> list[Path]:
    fc_list = shutil.which("fc-list")
    if not fc_list:
        return []
    try:
        completed = subprocess.run(
            [fc_list, ":lang=zh", "file"],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if completed.returncode != 0:
        return []
    found: list[Path] = []
    for line in completed.stdout.splitlines():
        raw = line.split(":", 1)[0].strip()
        if not raw:
            continue
        path = Path(raw)
        if path.suffix.lower() not in _FONT_SUFFIXES:
            continue
        found.append(path)
    return found


def _renders(path: Path, index: int) -> bool:
    try:
        pdf = FPDF(format="A4")
        pdf.add_page()
        pdf.add_font("probe", "", path, collection_font_number=index)
        pdf.set_font("probe", size=16)
        pdf.cell(0, 10, _PROBE_TEXT)
        raw = bytes(pdf.output())
        from pypdf import PdfReader

        text = PdfReader(BytesIO(raw)).pages[0].extract_text() or ""
    except Exception:
        return False
    compact = "".join(text.split())
    return "发给客户" in compact and "發給客戶" in compact


def _is_file(path: Path) -> bool:
    return path.is_file()


def _clean_override(raw: str) -> str:
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1].strip()
    return text

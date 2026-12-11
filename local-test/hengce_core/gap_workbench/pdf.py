"""把测算结果写成 PDF。正文只抄写引擎已经生成的句子，不再计算。"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .brand import brand
from .model import PAGE_BANNER

FIXED_DATE = datetime(2026, 12, 10, tzinfo=timezone.utc)


class PdfUnavailable(Exception):
    pass


def build_pdf(result: dict, *, confirmed: bool, operator_label: str = "", lang: str = "zh") -> bytes:
    try:
        from fpdf import FPDF
    except ImportError as exc:
        raise PdfUnavailable("pdf-component-missing") from exc

    pdf = FPDF(format="A4")
    pdf.set_creation_date(FIXED_DATE)
    pdf.set_creator("hengce-gap-workbench")
    pdf.set_auto_page_break(auto=True, margin=18)
    _use_font(pdf)
    pdf.alias_nb_pages()
    pdf.confirmed = confirmed
    pdf.operator_label = operator_label
    _draw = _header_factory(confirmed, operator_label, lang)

    class _Doc(pdf.__class__):
        pass

    # 绑到当前实例，避免改全局 FPDF。
    pdf.header = lambda: _draw(pdf)
    pdf.footer = lambda: _footer(pdf, confirmed, lang)
    pdf.add_page()
    _heading(pdf, "摘要" if lang != "en" else "Summary")
    for line in result["document"]["summary"]:
        _body(pdf, line)
    if confirmed:
        _body(pdf, f"经办人标记：{operator_label}。确认只表示经办人核对过这次输入和假设，不是防篡改审计，也不能代替经纪人审核。" if lang != "en" else f"Broker mark: {operator_label}. Confirmation means the broker checked this input. It is not a tamper-proof audit.")
    else:
        _body(pdf, "这是草稿，未经办人确认。" if lang != "en" else "This is a draft. The broker has not confirmed it.")
    pdf.add_page()
    _heading(pdf, "分析" if lang != "en" else "Analysis")
    for line in result["document"]["analysis"]:
        _body(pdf, line)
    pdf.add_page()
    _heading(pdf, "计算附录" if lang != "en" else "Workings")
    for line in result["document"]["appendix"]:
        _body(pdf, line, size=9)
    return bytes(pdf.output())


def _header_factory(confirmed: bool, operator_label: str, lang: str):
    def draw(pdf) -> None:
        pack = brand(lang)
        if not confirmed:
            pdf.set_font("hei", size=28)
            pdf.set_text_color(214, 214, 214)
            with pdf.rotation(32, pdf.w / 2, pdf.h / 2):
                pdf.text(36, pdf.h / 2, "草稿，未经办人确认" if lang != "en" else "Draft, not confirmed")
            pdf.set_text_color(20, 20, 20)
        icon = Path(__file__).resolve().parents[2] / "web" / "brand" / "logo-mark-32.png"
        if icon.is_file():
            pdf.image(str(icon), x=10, y=6, h=7)
        pdf.set_font("hei", size=9)
        pdf.set_xy(18, 8)
        mark = ("经办人已确认" if confirmed else "草稿") if lang != "en" else ("Confirmed by the broker" if confirmed else "Draft")
        banner = PAGE_BANNER if lang != "en" else "Demo build. Fictional cases only."
        pdf.cell(0, 6, f"{pack['signature']} · {pack['product']} · {mark} · {banner}", align="L")
        pdf.ln(8)
        if operator_label and confirmed:
            return

    return draw


def _footer(pdf, confirmed: bool, lang: str = "zh") -> None:
    pdf.set_y(-12)
    pdf.set_font("hei", size=8)
    pdf.set_text_color(90, 90, 90)
    if lang == "en":
        mark = "Confirmed by the broker; still needs review" if confirmed else "Draft, not confirmed"
    else:
        mark = "经办人已确认，仍须经纪人审核" if confirmed else "草稿，未经办人确认"
    pdf.cell(0, 6, f"{brand(lang)['signature']}    {mark}    {pdf.page_no()}/{{nb}}", align="C")
    pdf.set_text_color(20, 20, 20)


def _heading(pdf, text: str) -> None:
    pdf.set_font("hei", size=16)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 9, text)
    pdf.ln(1)


def _body(pdf, text: str, size: int = 10) -> None:
    pdf.set_font("hei", size=size)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 5.5, text)


def _use_font(pdf) -> None:
    for path, index in _font_candidates():
        try:
            if path.suffix.lower() in {".ttc", ".otc"}:
                pdf.add_font("hei", "", str(path), collection_font_number=index)
            else:
                pdf.add_font("hei", "", str(path))
            return
        except Exception:
            continue
    raise PdfUnavailable("cjk-font-missing")


def _font_candidates() -> list[tuple[Path, int]]:
    found: list[tuple[Path, int]] = []
    override = os.environ.get("HENGCE_PDF_FONT", "").strip()
    if override:
        found.append((Path(override), 0))
    for raw in (
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJKsc-Regular.otf",
    ):
        found.append((Path(raw), 0))
    fc_list = shutil.which("fc-list")
    if fc_list:
        try:
            completed = subprocess.run([fc_list, ":lang=zh", "file"], check=False, capture_output=True, text=True, timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            completed = None
        if completed and completed.returncode == 0:
            for line in completed.stdout.splitlines():
                raw = line.split(":", 1)[0].strip()
                path = Path(raw)
                if path.suffix.lower() in {".ttf", ".otf", ".ttc", ".otc"}:
                    found.append((path, 0))
    unique = []
    seen = set()
    for path, index in found:
        key = str(path)
        if key in seen or not path.is_file():
            continue
        seen.add(key)
        unique.append((path, index))
    return unique

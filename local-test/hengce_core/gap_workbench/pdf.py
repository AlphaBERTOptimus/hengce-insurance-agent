"""把测算结果写成 PDF。正文只抄写引擎已经生成的句子，不再计算。"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from .brand import brand
from .client_page import draw_client_page
from .model import PAGE_BANNER
from .products import NOTICE, apply_picks, match_refs

FIXED_DATE = datetime(2026, 12, 10, tzinfo=timezone.utc)


def _issued_day() -> str:
    return datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d")


def _case_date(result: dict) -> str:
    snap = result.get("input_snapshot") if isinstance(result.get("input_snapshot"), dict) else {}
    for source in (result, snap):
        if not isinstance(source, dict):
            continue
        for key in ("case_date", "as_of", "dated"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:20]
    return ""


class PdfUnavailable(Exception):
    pass


def build_pdf(result: dict, *, confirmed: bool, operator_label: str = "", lang: str = "zh",
              branding: dict | None = None, fictional: bool = True, product_picks: list | None = None) -> bytes:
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
    _draw = _header_factory(confirmed, operator_label, lang, branding, fictional if result.get("fictional") is not False else False)

    class _Doc(pdf.__class__):
        pass

    # 绑到当前实例，避免改全局 FPDF。
    pdf.header = lambda: _draw(pdf)
    pdf.footer = lambda: _footer(pdf, confirmed, lang, branding)
    show_fictional = fictional if result.get("fictional") is not False else False
    pdf.add_page()
    pdf.set_auto_page_break(False)
    _cover(pdf, result, branding, operator_label, show_fictional, _issued_day())
    pdf.set_auto_page_break(True, margin=18)
    pdf.add_page()
    pdf.set_auto_page_break(False)
    draw_client_page(
        pdf,
        result,
        lang=lang,
        branding=branding,
        fictional=show_fictional,
        issued=_issued_day(),
        case_date=_case_date(result),
        place_logo=_place_logo,
    )
    pdf.set_auto_page_break(True, margin=18)
    pdf.add_page()
    _heading(pdf, "测算明细（供经纪人核对）" if lang != "en" else "Workings for the broker")
    _heading(pdf, "摘要" if lang != "en" else "Summary")
    for line in result["document"]["summary"]:
        _body(pdf, line)
    if confirmed:
        _body(pdf, f"经办人标记：{operator_label}。确认只表示经办人核对过这次输入和假设，不是防篡改审计，也不能代替经纪人审核。" if lang != "en" else f"Broker mark: {operator_label}. Confirmation means the broker checked this input. It is not a tamper-proof audit.")
    else:
        # 接口已不再生成草稿。保留水印，避免这份函数被误调用时看起来像正式报告。
        _body(pdf, "这是草稿，未经办人确认。" if lang != "en" else "This is a draft. The broker has not confirmed it.")
    pdf.add_page()
    _heading(pdf, "分析" if lang != "en" else "Analysis")
    for line in result["document"]["analysis"]:
        _body(pdf, line)
    pdf.add_page()
    _heading(pdf, "计算附录" if lang != "en" else "Workings")
    _write_appendix(pdf, result["document"]["appendix"])
    _product_section(pdf, result, lang, product_picks)
    pdf.add_page()
    _signature_page(pdf, lang)
    return bytes(pdf.output())


def _header_factory(confirmed: bool, operator_label: str, lang: str, branding: dict | None, fictional: bool):
    def draw(pdf) -> None:
        pack = brand(lang)
        if not confirmed:
            pdf.set_font("hei", size=28)
            pdf.set_text_color(214, 214, 214)
            with pdf.rotation(32, pdf.w / 2, pdf.h / 2):
                pdf.text(36, pdf.h / 2, "草稿，未经办人确认" if lang != "en" else "Draft, not confirmed")
            pdf.set_text_color(20, 20, 20)
        if pdf.page_no() <= 2:
            return
        logo_w = _place_logo(pdf, branding)
        pdf.set_font("hei", size=9)
        pdf.set_xy(12 + logo_w, 8)
        mark = ("经办人已确认" if confirmed else "草稿") if lang != "en" else ("Confirmed by the broker" if confirmed else "Draft")
        if lang == "en":
            banner = "Needs analysis. Not advice to buy." if not fictional else "Demo build. Fictional cases only."
        else:
            banner = "需求分析辅助，不构成投保建议" if not fictional else PAGE_BANNER
        name = (branding or {}).get("firm") or pack["signature"]
        pdf.cell(0, 6, f"{name} · {pack['product']} · {mark} · {banner}", align="L")
        pdf.ln(8)
        if operator_label and confirmed:
            return

    return draw


def _place_logo(pdf, branding: dict | None, x: float = 10, y: float = 5, fallback: bool = True) -> float:
    """返回标志占用的宽度（毫米）。读失败就用站点标志，仍然出 PDF。"""
    custom = (branding or {}).get("logo")
    if isinstance(custom, (bytes, bytearray)) and custom:
        box = _logo_mm(bytes(custom))
        if box:
            import tempfile
            suffix = ".png" if custom.startswith(b"\x89PNG") else ".jpg"
            handle = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
            try:
                handle.write(custom)
                handle.close()
                pdf.image(handle.name, x=x, y=y, w=box[0], h=box[1])
                return box[0] + 2
            except Exception:
                pass
            finally:
                try:
                    os.unlink(handle.name)
                except OSError:
                    pass
    if not fallback:
        return 0
    icon = Path(__file__).resolve().parents[2] / "web" / "brand" / "logo.png"
    if icon.is_file():
        pdf.image(str(icon), x=10, y=5, h=8)
        return 16
    return 0


def _logo_mm(blob: bytes):
    try:
        from io import BytesIO
        from PIL import Image
        image = Image.open(BytesIO(blob))
        width, height = image.size
        if height <= 0 or width <= 0:
            return None
        high = 8.0
        wide = high * width / height
        if wide > 40:
            wide = 40.0
            high = 40.0 * height / width
        return wide, high
    except Exception:
        return None


def _footer(pdf, confirmed: bool, lang: str = "zh", branding: dict | None = None) -> None:
    pdf.set_y(-12)
    pdf.set_font("hei", size=8)
    pdf.set_text_color(90, 90, 90)
    if pdf.page_no() <= 2:
        pdf.cell(0, 6, f"{pdf.page_no()}/{{nb}}", align="C")
        pdf.set_text_color(20, 20, 20)
        return
    if lang == "en":
        mark = "Confirmed by the broker; still needs review" if confirmed else "Draft, not confirmed"
    else:
        mark = "经办人已确认，仍须经纪人审核" if confirmed else "草稿，未经办人确认"
    name = (branding or {}).get("firm") or brand(lang)["signature"]
    pdf.cell(0, 6, f"{name}    {mark}    {pdf.page_no()}/{{nb}}", align="C")
    pdf.set_text_color(20, 20, 20)


def _cover(pdf, result: dict, branding: dict | None, operator: str, fictional: bool, issued: str) -> None:
    pdf.set_fill_color(244, 241, 234)
    pdf.rect(0, 0, pdf.w, pdf.h, style="F")
    pdf.set_draw_color(201, 164, 92)
    pdf.set_line_width(0.4)
    pdf.rect(14, 14, pdf.w - 28, pdf.h - 28, style="D")
    logo = Path(__file__).resolve().parents[2] / "web" / "brand" / "logo.png"
    if logo.is_file():
        pdf.image(str(logo), x=(pdf.w - 42) / 2, y=36, h=22)
    pdf.set_text_color(23, 53, 44)
    pdf.set_font("hei", size=22)
    pdf.set_xy(24, 68)
    pdf.multi_cell(pdf.w - 48, 12, "家庭保障缺口测算报告", align="C")
    pdf.set_font("hei", size=14)
    pdf.set_x(24)
    pdf.multi_cell(pdf.w - 48, 8, str(result.get("title") or ""), align="C")
    pdf.ln(8)
    pdf.set_draw_color(23, 53, 44)
    pdf.line(40, pdf.get_y(), pdf.w - 40, pdf.get_y())
    pdf.ln(8)
    firm = (branding or {}).get("firm") or "未填写"
    broker = operator or "未填写"
    rows = [
        ("报告编号", str(result.get("input_hash") or "")[:12]),
        ("出具日期", issued),
        ("经纪机构", firm),
        ("经纪人", broker),
    ]
    pdf.set_font("hei", size=12)
    for label, value in rows:
        pdf.set_x(46)
        pdf.set_text_color(107, 117, 112)
        pdf.cell(32, 9, label, align="L")
        pdf.set_text_color(23, 53, 44)
        pdf.cell(90, 9, value, align="L")
        pdf.ln(9)
    pdf.set_y(pdf.h - 48)
    pdf.set_font("hei", size=9)
    pdf.set_text_color(23, 53, 44)
    pdf.set_x(24)
    pdf.multi_cell(pdf.w - 48, 5, "需求分析辅助，不构成投保建议。最终方案由持牌经纪人判断。", align="C")
    if fictional:
        pdf.set_x(24)
        pdf.multi_cell(pdf.w - 48, 5, "仅使用虚构案例进行验证", align="C")


def _product_section(pdf, result: dict, lang: str, product_picks: list | None = None) -> None:
    refs = apply_picks(match_refs(result), product_picks)
    pdf.add_page()
    title = "产品库匹配参考" if lang != "en" else "Catalog match reference"
    _heading(pdf, title)
    _body(pdf, NOTICE if lang != "en" else "Catalog matches are not advice to buy. A licensed broker decides.")
    if not refs:
        _body(pdf, "这一次没有可匹配的缺口。" if lang != "en" else "No gap to match.")
        return
    for block in refs:
        kind = "身故" if block["kind"] == "death" else "重疾"
        _body(pdf, f"{block['label']} · {kind} · 缺口精确值 {block['gap_exact_yuan']} 元", size=11)
        for card in block["products"]:
            mark = "「机构自选」" if card.get("source") == "org" else ""
            _body(pdf, f"{mark}{card['product_name']}", size=11)
            _body(
                pdf,
                f"保险公司：{card['insurer']}。险种：{card['category']}。投保年龄：{card['issue_age']}。保障期：{card['cover_term']}。",
                size=9,
            )
            _body(pdf, card["why"], size=9)
            _body(pdf, card["check"], size=9)
            pdf.ln(1)


def _signature_page(pdf, lang: str) -> None:
    _heading(pdf, "签署" if lang != "en" else "Signatures")
    _body(pdf, "下面两栏留空，由持牌经纪人和客户当面手写。本页不是电子签章，也不代表监管认证。" if lang != "en" else "Leave these blank for handwritten signatures. This page is not an electronic seal and not a regulatory mark.")
    pdf.ln(6)
    _sign_box(pdf, "经纪人签名" if lang != "en" else "Broker signature", "日期" if lang != "en" else "Date")
    pdf.ln(10)
    _sign_box(pdf, "客户确认" if lang != "en" else "Client confirmation", "日期" if lang != "en" else "Date")


def _sign_box(pdf, title: str, date_label: str) -> None:
    x = pdf.l_margin
    y = pdf.get_y()
    w = pdf.epw
    h = 42
    pdf.set_draw_color(23, 53, 44)
    pdf.set_line_width(0.3)
    pdf.rect(x, y, w, h, style="D")
    pdf.set_xy(x + 4, y + 4)
    pdf.set_font("hei", size=12)
    pdf.set_text_color(23, 53, 44)
    pdf.cell(w - 8, 7, title, align="L")
    pdf.set_xy(x + 4, y + 22)
    pdf.set_font("hei", size=10)
    pdf.set_text_color(24, 34, 30)
    pdf.cell(w * 0.55, 8, "______________________________", align="L")
    pdf.cell(w * 0.35, 8, f"{date_label} __________", align="L")
    pdf.set_y(y + h)


def _heading(pdf, text: str) -> None:
    pdf.set_font("hei", size=16)
    pdf.set_text_color(23, 53, 44)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 9, text, align="L")
    pdf.ln(1)
    pdf.set_text_color(20, 20, 20)


def _body(pdf, text: str, size: int = 10) -> None:
    pdf.set_font("hei", size=size)
    pdf.set_text_color(24, 34, 30)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 5.5, text, align="L")


def _write_appendix(pdf, lines: list[str]) -> None:
    in_snapshot = False
    for line in lines:
        if line in ("输入快照", "Input record"):
            in_snapshot = True
            _snapshot_title(pdf, line)
            continue
        if in_snapshot:
            pair = _snapshot_pair(line)
            if pair:
                _snapshot_row(pdf, pair[0], pair[1])
            else:
                _snapshot_title(pdf, line)
        else:
            _body(pdf, line, size=9)


def _snapshot_pair(line: str) -> tuple[str, str] | None:
    for sep in ("：", ": "):
        if sep not in line:
            continue
        label, value = line.split(sep, 1)
        label, value = label.strip(), value.strip()
        if label and value and len(label) <= 42:
            return label, value
    return None


def _snapshot_title(pdf, text: str) -> None:
    pdf.ln(1.2)
    pdf.set_font("hei", size=11)
    pdf.set_text_color(23, 53, 44)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 6, text, align="L")


def _snapshot_row(pdf, label: str, value: str) -> None:
    label_w = 62
    value_w = pdf.epw - label_w
    line_h = 5.2
    pdf.set_font("hei", size=9)
    pdf.set_text_color(24, 34, 30)
    label_lines = pdf.multi_cell(label_w, line_h, label, align="L", dry_run=True, output="LINES")
    value_lines = pdf.multi_cell(value_w, line_h, value, align="L", dry_run=True, output="LINES")
    block_h = line_h * max(1, len(label_lines), len(value_lines))
    if pdf.get_y() + block_h > pdf.h - 18:
        pdf.add_page()
    y = pdf.get_y()
    x = pdf.l_margin
    pdf.set_xy(x, y)
    pdf.multi_cell(label_w, line_h, label, align="L")
    pdf.set_xy(x + label_w, y)
    pdf.multi_cell(value_w, line_h, value, align="L")
    pdf.set_draw_color(229, 223, 211)
    pdf.set_line_width(0.2)
    pdf.line(x, y + block_h, x + pdf.epw, y + block_h)
    pdf.set_y(y + block_h)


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

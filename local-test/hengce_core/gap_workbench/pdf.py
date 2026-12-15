"""把测算结果写成 PDF。正文只抄写引擎已经生成的句子，不再计算。"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from .brand import brand
from .client_page import _coverage_badge, draw_client_page
from .model import PAGE_BANNER
from .products import NOTICE, apply_picks, match_refs, prefer_org_library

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
              branding: dict | None = None, fictional: bool = True, product_picks: list | None = None,
              org_products: list | None = None) -> bytes:
    try:
        from fpdf import FPDF
    except ImportError as exc:
        raise PdfUnavailable("pdf-component-missing") from exc

    pdf = FPDF(format="A4")
    pdf.set_creation_date(FIXED_DATE)
    pdf.set_creator("zhiquan-gap-workbench")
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
    if lang != "en" and result.get("report"):
        from .report import report_lines

        pdf.add_page()
        _heading(pdf, "报告解读")
        for line in report_lines(result["report"])[1:]:
            _body(pdf, line)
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
    _product_section(pdf, result, lang, product_picks, org_products)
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
        pdf.image(str(icon), x=x, y=y, h=8)
        return 16
    return 0


def _logo_mm(blob: bytes, high: float = 8.0, max_wide: float = 40.0):
    try:
        from io import BytesIO
        from PIL import Image
        image = Image.open(BytesIO(blob))
        width, height = image.size
        if height <= 0 or width <= 0:
            return None
        wide = high * width / height
        if wide > max_wide:
            wide = max_wide
            high = max_wide * height / width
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
    _cover_logo(pdf, branding)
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
    contact = str((branding or {}).get("contact") or "").strip()
    rows = [
        ("报告编号", str(result.get("input_hash") or "")[:12]),
        ("出具日期", issued),
        ("经纪机构", firm),
        ("经纪人", broker),
    ]
    if contact:
        rows.append(("联系方式", contact))
    pdf.set_font("hei", size=12)
    for label, value in rows:
        pdf.set_x(46)
        pdf.set_text_color(107, 117, 112)
        pdf.cell(32, 9, label, align="L")
        pdf.set_text_color(23, 53, 44)
        pdf.cell(90, 9, value[:40], align="L")
        pdf.ln(8)
    _cover_status(pdf, result)
    statement = str((branding or {}).get("compliance") or "").strip()
    pdf.set_y(pdf.h - (64 if statement else 48))
    pdf.set_font("hei", size=9)
    pdf.set_text_color(23, 53, 44)
    if statement:
        pdf.set_x(24)
        pdf.multi_cell(pdf.w - 48, 5, statement, align="C")
    pdf.set_x(24)
    pdf.multi_cell(pdf.w - 48, 5, "需求分析辅助，不构成投保建议。最终方案由持牌经纪人判断。", align="C")
    if fictional:
        pdf.set_x(24)
        pdf.multi_cell(pdf.w - 48, 5, "仅使用虚构案例进行验证", align="C")


def _cover_logo(pdf, branding: dict | None) -> None:
    custom = (branding or {}).get("logo")
    if isinstance(custom, (bytes, bytearray)) and custom:
        box = _logo_mm(bytes(custom), high=22.0, max_wide=48.0)
        if box and _paint_logo(pdf, bytes(custom), (pdf.w - box[0]) / 2, 28, box):
            return
    firm = str((branding or {}).get("firm") or "").strip()
    if not firm or firm == "未填写":
        return
    pdf.set_text_color(23, 53, 44)
    pdf.set_font("hei", size=16)
    pdf.set_xy(24, 38)
    pdf.multi_cell(pdf.w - 48, 8, firm, align="C")


def _paint_logo(pdf, blob: bytes, x: float, y: float, box: tuple[float, float]) -> bool:
    import tempfile
    suffix = ".png" if blob.startswith(b"\x89PNG") else ".jpg"
    handle = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    try:
        handle.write(blob)
        handle.close()
        pdf.image(handle.name, x=x, y=y, w=box[0], h=box[1])
        return True
    except Exception:
        return False
    finally:
        try:
            os.unlink(handle.name)
        except OSError:
            pass


def _product_section(pdf, result: dict, lang: str, product_picks: list | None = None,
                     org_products: list | None = None) -> None:
    refs = apply_picks(prefer_org_library(match_refs(result), org_products), product_picks)
    pdf.add_page()
    title = "产品库匹配参考" if lang != "en" else "Catalog match reference"
    _heading(pdf, title)
    _body(pdf, NOTICE if lang != "en" else "Catalog matches are not advice to buy. A licensed broker decides.")
    if not refs:
        _body(pdf, "这一次没有可匹配的缺口。" if lang != "en" else "No gap to match.")
        return
    gap = 4
    width = (pdf.epw - gap) / 2
    for block in refs:
        kind = "身故" if block["kind"] == "death" else "重疾"
        heading = f"{block['label']} · {kind}"
        layouts = [_card_layout(pdf, card, width) for card in (block["products"] or [])[:2]]
        height = max((item["height"] for item in layouts), default=0)
        heading_h = 8
        if pdf.get_y() + heading_h + height + 4 > pdf.h - 18:
            pdf.add_page()
        pdf.ln(2)
        pdf.set_x(pdf.l_margin)
        pdf.set_font("hei", size=12)
        pdf.set_text_color(23, 53, 44)
        pdf.multi_cell(pdf.epw, 6, heading, align="L")
        _product_pair(pdf, layouts, width, gap, height)


def _product_pair(pdf, layouts: list[dict], width: float, gap: float, height: float) -> None:
    if not layouts:
        return
    y = pdf.get_y() + 1
    for index, layout in enumerate(layouts):
        x = pdf.l_margin + index * (width + gap)
        pdf.set_draw_color(23, 53, 44)
        pdf.set_line_width(0.3)
        pdf.set_fill_color(255, 254, 251)
        pdf.rect(x, y, width, height, style="DF")
        pdf.set_fill_color(201, 164, 92)
        pdf.rect(x, y, width, 1.2, style="F")
        cursor = y + 3
        for size, color, line_h, lines in layout["rows"]:
            pdf.set_font("hei", size=size)
            pdf.set_text_color(*color)
            for line in lines:
                pdf.set_xy(x + 2, cursor)
                pdf.cell(width - 4, line_h, line, align="L")
                cursor += line_h
    pdf.set_y(y + height + 3)


def _card_layout(pdf, card: dict, width: float) -> dict:
    inner = width - 4
    if card.get("source") == "library":
        mark = "机构产品库 · "
    elif card.get("source") == "org":
        mark = "机构自选 · "
    else:
        mark = ""
    pdf.set_font("hei", size=9)
    name = _wrap_width(pdf, f"{mark}{card.get('product_name') or ''}", inner)
    pdf.set_font("hei", size=8)
    fields = [
        card.get("insurer") or "",
        f"投保年龄 {card.get('issue_age') or '未录入'}",
        f"保障期 {card.get('cover_term') or '未录入'}",
        f"等待期 {card.get('waiting') or '未录入'}",
        f"最高保额 {card.get('sum_cap') or '未录入'}",
        card.get("why") or "",
    ]
    rows = [(9, (23, 53, 44), 4.6, name)]
    ink = (24, 34, 30)
    for text in fields:
        rows.append((8, ink, 4.2, _wrap_width(pdf, text, inner)))
    pdf.set_font("hei", size=8)
    rows.append((8, (107, 117, 112), 4.0, _wrap_width(pdf, card.get("source_label") or "", inner)))
    height = 6 + sum(line_h * max(1, len(lines)) for _size, _color, line_h, lines in rows)
    return {"height": height, "rows": rows}


def _wrap_width(pdf, text: str, width: float) -> list[str]:
    text = " ".join(str(text or "").split())
    if not text:
        return [""]
    lines = []
    current = ""
    for ch in text:
        trial = current + ch
        if current and pdf.get_string_width(trial) > width:
            lines.append(current)
            current = ch
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def _cover_status(pdf, result: dict) -> None:
    deaths = {item["member_id"]: item for item in result["death"]["members"]}
    criticals = {item["member_id"]: item for item in result["critical"]["members"]}
    medical = {item["member_id"]: item for item in result["medical"]["members"]}
    accident = {item["member_id"]: item for item in result["accident"]["members"]}
    order = list(result["death"]["members"])
    death_gaps = 0
    rows = []
    for member in order:
        badges = [
            ("身故", _coverage_badge(deaths[member["member_id"]])),
            ("重疾", _coverage_badge(criticals.get(member["member_id"], {}))),
            ("医疗", _list_badge(medical.get(member["member_id"]))),
            ("意外", _list_badge(accident.get(member["member_id"]))),
        ]
        if badges[0][1] in ("有缺口", "部分覆盖"):
            death_gaps += 1
        rows.append((member.get("label") or "", badges))
    y = pdf.get_y()
    pdf.set_font("hei", size=13)
    pdf.set_text_color(23, 53, 44)
    pdf.set_xy(28, y)
    pdf.cell(0, 8, "全家保障一览", align="L")
    pdf.set_font("hei", size=10)
    pdf.set_xy(28, y + 8)
    pdf.cell(0, 6, f"{len(rows)} 位成员中 {death_gaps} 位有身故缺口。医疗和意外只做核对，不计算缺口。", align="L")
    cursor = y + 18
    for label, badges in rows:
        pdf.set_xy(28, cursor)
        pdf.set_font("hei", size=11)
        pdf.set_text_color(23, 53, 44)
        pdf.cell(28, 8, label, align="L")
        x = 58
        for name, badge in badges:
            _mini_shield(pdf, x, cursor + 1.5, badge)
            pdf.set_xy(x + 5, cursor)
            pdf.set_font("hei", size=8)
            pdf.set_text_color(24, 34, 30)
            pdf.cell(28, 8, f"{name} {badge}", align="L")
            x += 34
        cursor += 10
    pdf.set_y(cursor + 2)


def _list_badge(person: dict | None) -> str:
    items = (person or {}).get("items") or []
    statuses = [item.get("status") for item in items]
    if not statuses or any(status in ("unknown", "stated_pending") for status in statuses):
        return "待核对"
    if all(status == "confirmed" for status in statuses):
        return "已覆盖"
    if any(status == "confirmed" for status in statuses):
        return "部分覆盖"
    return "待核对"


def _mini_shield(pdf, x: float, y: float, label: str) -> None:
    colors = {
        "已覆盖": (31, 107, 69),
        "部分覆盖": (201, 164, 92),
        "有缺口": (140, 70, 51),
        "不适用": (107, 117, 112),
        "待核对": (141, 106, 50),
    }
    fill = colors.get(label, (107, 117, 112))
    size = 4.2
    pdf.set_fill_color(*fill)
    pdf.set_draw_color(23, 53, 44)
    pdf.set_line_width(0.15)
    pdf.polygon([
        (x + size / 2, y),
        (x + size, y + size * 0.28),
        (x + size, y + size * 0.58),
        (x + size / 2, y + size),
        (x, y + size * 0.58),
        (x, y + size * 0.28),
    ], style="DF")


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
    override = (os.environ.get("ZHIQUAN_PDF_FONT") or os.environ.get("HENGCE_PDF_FONT") or "").strip()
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


def build_team_usage_pdf(org_name: str, month_label: str, rows: list[dict]) -> bytes:
    """月度团队用量。只接收邮箱和三个次数，不接收客户内容。"""
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=18)
    _use_font(pdf)
    pdf.add_page()
    pdf.set_text_color(23, 53, 44)
    pdf.set_font("hei", size=18)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 10, f"{org_name} {month_label}团队用量", align="L")
    pdf.set_font("hei", size=11)
    pdf.set_text_color(24, 34, 30)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 7, "本页只列出次数，不含客户称呼、金额或案例。", align="L")
    pdf.ln(4)
    pdf.set_font("hei", size=11)
    pdf.set_fill_color(23, 53, 44)
    pdf.set_text_color(255, 255, 255)
    headers = ("邮箱", "提问次数", "出报告份数", "问卷导入数")
    widths = (90, 32, 32, 32)
    pdf.set_x(pdf.l_margin)
    for text, width in zip(headers, widths):
        pdf.cell(width, 9, text, border=0, align="L", fill=True)
    pdf.ln(9)
    pdf.set_text_color(24, 34, 30)
    if not rows:
        pdf.set_x(pdf.l_margin)
        pdf.cell(pdf.epw, 9, "这个月还没有可列出的成员。", align="L")
    for row in rows:
        pdf.set_x(pdf.l_margin)
        pdf.cell(widths[0], 8, str(row.get("email") or ""), align="L")
        pdf.cell(widths[1], 8, str(int(row.get("questions") or 0)), align="L")
        pdf.cell(widths[2], 8, str(int(row.get("reports") or 0)), align="L")
        pdf.cell(widths[3], 8, str(int(row.get("imports") or 0)), align="L")
        pdf.ln(8)
    return bytes(pdf.output())

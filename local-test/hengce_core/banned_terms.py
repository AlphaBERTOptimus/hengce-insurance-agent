"""入库前扫描。词表只来自环境变量 ZHIQUAN_BANNED_TERMS，没有时再用 HENGCE_BANNED_TERMS。仓库里不写这些词。"""

from __future__ import annotations

import base64
import os
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
_SKIP = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules"}


def terms_from_env(environ: dict | None = None) -> list[str]:
    source = environ if environ is not None else os.environ
    raw = source.get("ZHIQUAN_BANNED_TERMS", "")
    if not str(raw).strip():
        raw = source.get("HENGCE_BANNED_TERMS", "")
    return [part.strip() for part in str(raw).split(",") if part.strip()]


def derived_forms(term: str) -> list[str]:
    """明文，以及由该词推导出的编码形式。调用时才生成，不写进仓库。"""
    forms = [term]
    if any(ord(ch) > 127 for ch in term):
        forms.append("".join(f"\\u{ord(ch):04x}" for ch in term))
        forms.append("".join(f"&#x{ord(ch):x};" for ch in term))
    encoded = term.encode("utf-8")
    forms.append(base64.b64encode(encoded).decode("ascii"))
    forms.append(quote(term, safe=""))
    forms.append(encoded.hex())
    return forms


def _iter_files(root: Path):
    if not root.exists():
        return
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in _SKIP for part in path.parts):
            continue
        yield path


def scan_paths(paths: list[Path], terms: list[str]) -> list[str]:
    needles: list[tuple[str, bytes, bool]] = []
    for term in terms:
        for form in derived_forms(term):
            raw = form.encode("utf-8")
            needles.append((form, raw, form.isascii()))
    hits: list[str] = []
    seen: set[Path] = set()
    for root in paths:
        for path in _iter_files(root):
            if path in seen:
                continue
            seen.add(path)
            try:
                data = path.read_bytes()
            except OSError:
                continue
            folded = data.lower()
            text = data.decode("utf-8", errors="ignore").lower()
            for form, raw, ascii_form in needles:
                if ascii_form:
                    if raw.lower() in folded or form.lower() in text:
                        hits.append(str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path))
                        break
                elif raw in data or form.lower() in text:
                    hits.append(str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path))
                    break
    return hits


def scan_repo(terms: list[str] | None = None) -> list[str]:
    """扫描 kb、web 和代码。词表为空时不扫描。"""
    terms = terms_from_env() if terms is None else terms
    if not terms:
        return []
    code = [path for path in ROOT.rglob("*.py") if not any(part in _SKIP for part in path.parts)]
    # 代码按文件扫；kb 和 web 按目录扫。把代码路径包一层，避免和目录重复实现。
    hits = scan_paths([ROOT / "local-test" / "kb", ROOT / "local-test" / "web"], terms)
    code_hits = scan_paths_files(code, terms)
    return hits + [item for item in code_hits if item not in hits]


def scan_paths_files(files: list[Path], terms: list[str]) -> list[str]:
    needles: list[tuple[str, bytes, bool]] = []
    for term in terms:
        for form in derived_forms(term):
            needles.append((form, form.encode("utf-8"), form.isascii()))
    hits = []
    for path in files:
        try:
            data = path.read_bytes()
        except OSError:
            continue
        folded = data.lower()
        text = data.decode("utf-8", errors="ignore").lower()
        for form, raw, ascii_form in needles:
            if ascii_form and (raw.lower() in folded or form.lower() in text):
                hits.append(str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path))
                break
            if not ascii_form and (raw in data or form.lower() in text):
                hits.append(str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path))
                break
    return hits


def enforce_repo_scan() -> None:
    """入库时调用。没设环境变量就跳过；设了且命中则中止。"""
    terms = terms_from_env()
    if not terms:
        return
    hits = scan_repo(terms)
    if hits:
        shown = "\n".join(hits[:30])
        raise SystemExit(f"禁用词命中 {len(hits)} 个文件，停止入库。\n{shown}")

import html
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz

from . import pdf_export, research
from .layout import INLINE_MATH, has_math_prose, normalize_pdf_text
from .models import PaperDocument
from .parser import Block, column_split
from .provider import uses_managed_model

TARGET_LANGUAGES: dict[str, tuple[str, str]] = {
    "zh": ("Simplified Chinese", "简体中文"),
    "en": ("English", "English"),
    "ja": ("Japanese", "日本語"),
    "ko": ("Korean", "한국어"),
    "fr": ("French", "Français"),
    "de": ("Deutsch", "Deutsch"),
    "es": ("Spanish", "Español"),
}

LANG_FONT_FAMILY: dict[str, str] = {
    "zh": '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", "SimHei", sans-serif',
    "ja": '"Yu Gothic", "Meiryo", "Noto Sans CJK JP", sans-serif',
    "ko": '"Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans CJK KR", sans-serif',
}

# Concrete CJK font files (regular, bold) used to embed real bold glyphs. A CSS
# `font-weight: 700` alone does not embolden CJK text in PyMuPDF's HTML engine:
# Chinese glyphs fall back to a single "Droid Sans Fallback" face with no bold
# variant, so translated headings silently render at regular weight. Embedding
# the actual Bold font file through @font-face fixes that.
_CJK_FONT_PAIRS: list[tuple[str, str]] = [
    ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"),
    ("C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simhei.ttf"),
    ("/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/PingFang.ttc"),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    ("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf", "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf"),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc"),
]
_CJK_FONT_CACHE: dict[str, tuple[fitz.Archive, str, str] | None] = {}


def _cjk_font_assets(lang_code: str) -> tuple[fitz.Archive, str, str] | None:
    """Locate an embeddable CJK regular+bold font pair, returning (archive, regular, bold)."""
    if lang_code not in {"zh", "ja", "ko"}:
        return None
    if lang_code in _CJK_FONT_CACHE:
        return _CJK_FONT_CACHE[lang_code]
    found: tuple[fitz.Archive, str, str] | None = None
    for regular, bold in _CJK_FONT_PAIRS:
        try:
            reg_path, bold_path = Path(regular), Path(bold)
            if not (reg_path.is_file() and bold_path.is_file()):
                continue
            if reg_path.parent != bold_path.parent:
                continue
            found = (fitz.Archive(str(reg_path.parent)), reg_path.name, bold_path.name)
            break
        except Exception:
            continue
    _CJK_FONT_CACHE[lang_code] = found
    return found


def _block_css(
    *,
    font_family: str,
    size: float,
    weight: str,
    align: str,
    line_height: float,
    font_assets: tuple[fitz.Archive, str, str] | None,
) -> str:
    """Build the CSS for a translated block, embedding a real bold CJK face when available."""
    head = ""
    family = font_family
    if font_assets is not None:
        _, reg_name, bold_name = font_assets
        head = (
            f"@font-face {{ font-family: bifolio-cjk; src: url({reg_name}); font-weight: 400; }}\n"
            f"@font-face {{ font-family: bifolio-cjk; src: url({bold_name}); font-weight: 700; }}\n"
        )
        family = "bifolio-cjk"
    return (
        head
        + f"* {{ margin: 0; padding: 0; font-family: {family}; "
        f"font-size: {size}pt; font-weight: {weight}; line-height: {line_height}; "
        f"color: #141820; text-align: {align}; word-break: break-word; }}\n"
        f"b, strong {{ font-weight: 700; }}"
    )


def _block_html(text: str) -> str:
    """Escape block text for the HTML box while preserving only well-formed <b> pairs."""
    parts: list[str] = []
    last = 0
    for match in BOLD_PAIR_RE.finditer(text):
        parts.append(html.escape(text[last:match.start()]))
        parts.append(f"<b>{html.escape(match.group(1))}</b>")
        last = match.end()
    parts.append(html.escape(text[last:]))
    return "".join(parts)


HEADING_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+\S+|abstract|introduction|background|related work|method|methods|"
    r"experiments?|results?|discussion|conclusion|references|acknowledg\w*|摘要|引言|背景|方法|实验|结果|结论|参考文献)$",
    re.I,
)
BOLD_PAIR_RE = re.compile(r"<b>(.+?)</b>", re.S)
CITATION_ONLY_RE = re.compile(r"^[\[\]\(\)\d,\s\-–—.]+$")
MATH_FONT_RE = re.compile(r"(?:cmmi|cmsy|cmex|msbm|msam|math|symbol|stix|eufrak|txsy|txmi|pxmi|cambria\s*math)", re.I)
EQUATION_SYNTAX_RE = re.compile(
    r"(?:=\s*(?:softmax|concat|max|min|sin|cos|tan|exp|log|arg\s*max|arg\s*min|sum|prod)\b|"
    r"\b(?:MultiHead|Attention|LayerNorm|Sublayer|FFN|PE)\s*\(|"
    r"[∈∀∃∑∏∫√≤≥≠≈×→←↔]|"
    r"=\s*[^=]{1,65}\(\d+\)\s*$)",
    re.I,
)


@dataclass(frozen=True)
class PageBlock:
    id: str
    rect: fitz.Rect
    text: str
    font_size: float
    bold: bool
    centered: bool
    rich: str = ""
    column_edge: float | None = None


def normalize_lang(lang: str) -> str:
    code = (lang or "zh").strip().lower()
    if code not in TARGET_LANGUAGES:
        raise ValueError(f"Unsupported target language: {lang}")
    return code


def _three_line_table_rects(page: fitz.Page, split: float | None) -> list[fitz.Rect]:
    """Detect academic booktabs / three-line tables from stacked horizontal vector rules."""
    bounds = page.rect
    rules: list[fitz.Rect] = []
    for drawing in page.get_drawings():
        rect = fitz.Rect(drawing["rect"]) & bounds
        if rect.width >= 75 and rect.height <= 4.5 and rect.y0 > 45 and rect.y1 < bounds.height - 45:
            rules.append(rect)
    if len(rules) < 2:
        return []
    rules.sort(key=lambda r: (r.y0, r.x0))
    def side(rect: fitz.Rect) -> int:
        if split is None or rect.x0 < split < rect.x1:
            return 0
        return -1 if rect.x1 <= split else 1

    # Join fragments of a single rule without bridging the column gutter.
    merged_rules: list[fitz.Rect] = []
    for r in rules:
        if (merged_rules and side(r) == side(merged_rules[-1])
                and abs(r.y0 - merged_rules[-1].y0) < 4.0
                and max(r.x0, merged_rules[-1].x0) <= min(r.x1, merged_rules[-1].x1) + 25):
            merged_rules[-1] = merged_rules[-1] | r
        else:
            merged_rules.append(r)

    tables: list[fitz.Rect] = []
    used = [False] * len(merged_rules)
    for i, top in enumerate(merged_rules):
        if used[i]:
            continue
        group = [top]
        used[i] = True
        for j in range(i + 1, len(merged_rules)):
            if used[j]:
                continue
            cand = merged_rules[j]
            # Same horizontal span (within tolerance) and reasonable table height
            overlap_x = min(top.x1, cand.x1) - max(top.x0, cand.x0)
            if (side(top) == side(cand) and overlap_x >= max(top.width, cand.width) * 0.65
                    and cand.y1 - top.y0 <= 260):
                group.append(cand)
                used[j] = True
        if len(group) >= 2:
            box = fitz.Rect(
                min(r.x0 for r in group) - 6,
                min(r.y0 for r in group) - 2,
                max(r.x1 for r in group) + 6,
                max(r.y1 for r in group) + 2,
            ) & bounds
            if side(top) == -1:
                box.x1 = min(box.x1, split)
            elif side(top) == 1:
                box.x0 = max(box.x0, split)
            if not (22 <= box.height <= bounds.height * 0.72):
                continue
            # Guard against stacked decorative rules that merely span a prose column:
            # a real data table holds few alphabetic characters, while a paragraph
            # enclosed by stray rules is dense with words. Treat those as prose.
            try:
                inside = normalize_pdf_text(page.get_text("text", clip=box) or "")
            except Exception:
                inside = ""
            words = len(re.findall(r"[A-Za-z]{2,}", inside))
            letters_inside = sum(1 for ch in inside if ch.isalpha())
            long_lines = sum(1 for line in inside.splitlines() if len(line.strip()) >= 45)
            if letters_inside >= 220 and (words >= 40 or long_lines >= 2):
                continue
            tables.append(box)
    return tables


def _protected_figure_rects(page: fitz.Page, split: float | None) -> list[fitz.Rect]:
    bounds = page.rect
    protected: list[fitz.Rect] = []
    for info in page.get_image_info(xrefs=False):
        rect = fitz.Rect(info["bbox"]) & bounds
        if rect.width >= 36 and rect.height >= 36 and rect.get_area() < 0.85 * bounds.get_area():
            protected.append(rect)
    try:
        clusters = page.cluster_drawings(x_tolerance=6, y_tolerance=6)
    except Exception:
        clusters = []
    for box in clusters:
        rect = fitz.Rect(box) & bounds
        if rect.width >= 85 and rect.height >= 60 and rect.get_area() < 0.78 * bounds.get_area():
            protected.append(rect)
    try:
        found_tables = page.find_tables()
        for tbl in getattr(found_tables, "tables", ()) or ():
            rect = fitz.Rect(tbl.bbox) & bounds
            if rect.width >= 80 and rect.height >= 28 and rect.get_area() < 0.78 * bounds.get_area():
                protected.append(rect)
    except Exception:
        pass
    protected.extend(_three_line_table_rects(page, split))
    return protected


def _inside_protected(rect: fitz.Rect, protected: list[fitz.Rect]) -> bool:
    area = rect.get_area()
    if area <= 0:
        return False
    for box in protected:
        if (rect & box).get_area() / area > 0.30:
            return True
    return False


def _clean_block_text(block: dict) -> tuple[str, float, bool, float]:
    lines_out: list[str] = []
    sizes: list[tuple[float, int]] = []
    bold_chars = 0
    math_chars = 0
    total_chars = 0
    for line in block.get("lines", ()):
        parts: list[str] = []
        for span in line.get("spans", ()):
            raw = span.get("text", "")
            if not raw:
                continue
            parts.append(raw)
            count = len(raw.strip())
            if count:
                sizes.append((float(span.get("size", 10.0)), count))
                total_chars += count
                font = str(span.get("font", ""))
                flags = int(span.get("flags", 0))
                if (flags & 16) or "bold" in font.lower() or "medi" in font.lower() or "black" in font.lower():
                    bold_chars += count
                if MATH_FONT_RE.search(font):
                    math_chars += count
        joined = normalize_pdf_text("".join(parts)).strip()
        if joined:
            lines_out.append(joined)
    merged = ""
    for line in lines_out:
        if not merged:
            merged = line
        elif merged.endswith("-") and len(merged) >= 2 and merged[-2].isalpha() and line[0].islower():
            merged = merged[:-1] + line
        else:
            merged += " " + line
    merged = " ".join(merged.split())
    if sizes:
        weighted = sum(sz * weight for sz, weight in sizes) / max(1, sum(weight for _, weight in sizes))
    else:
        weighted = 10.0
    is_bold = total_chars > 0 and (bold_chars / total_chars) >= 0.65
    math_ratio = (math_chars / total_chars) if total_chars else 0.0
    return merged, max(7.0, min(22.0, weighted)), is_bold, math_ratio


def _span_is_bold(span: dict) -> bool:
    font = str(span.get("font", "")).lower()
    flags = int(span.get("flags", 0))
    return bool(flags & 16) or "bold" in font or "medi" in font or "black" in font


def _rich_block_text(block: dict) -> str:
    """Rebuild block text with <b>…</b> around bold spans so echoed formatting survives translation.

    Returns "" when the block is uniformly bold/regular (block-level flag covers it) or when a
    hyphenation merge would make tag placement ambiguous.
    """
    lines: list[list[tuple[str, bool]]] = []
    for line in block.get("lines", ()):
        spans = [(normalize_pdf_text(span.get("text", "")), _span_is_bold(span)) for span in line.get("spans", ())]
        spans = [(raw, bold) for raw, bold in spans if raw]
        if spans and "".join(raw for raw, _ in spans).strip():
            lines.append(spans)
    if not lines:
        return ""
    flat = [(raw, bold) for spans in lines for raw, bold in spans]
    if not any(bold for _, bold in flat) or all(bold for _, bold in flat):
        return ""
    out = ""
    for index, spans in enumerate(lines):
        line_text = " ".join("".join(raw for raw, _ in spans).split())
        line_rich = "".join(f"<b>{raw}</b>" if bold else raw for raw, bold in spans)
        line_rich = re.sub(r"</b>\s*<b>", "", line_rich)
        line_rich = re.sub(r"<b>\s*</b>", "", line_rich)
        if not out:
            out = line_rich
        elif out.endswith("-") and len(out) >= 2 and out[-2].isalpha() and line_text[:1].islower():
            return ""  # De-hyphenation crosses a line boundary; skip inline bold to stay faithful.
        else:
            out += " " + line_rich
    out = re.sub(r"\s+", " ", out).strip()
    return out if "<b>" in out else ""


def _is_translatable(text: str, rect: fitz.Rect, page_rect: fitz.Rect, math_ratio: float) -> bool:
    if not text or len(text) < 4:
        return False
    # Ignore vertical margin watermarks (e.g., arXiv sidebar stamps).
    if rect.width < 28 and rect.height > 90:
        return False
    # Ignore isolated page numbers / running headers in top/bottom margins.
    if (rect.y1 < 44 or rect.y0 > page_rect.height - 44) and len(text) < 20:
        return False
    if CITATION_ONLY_RE.match(text):
        return False
    if "@" in text and len(text) < 95:
        return False
    letters = sum(
        1 for ch in text
        if ch.isalpha() or ("\u3400" <= ch <= "\u9fff") or ("\u3040" <= ch <= "\u30ff") or ("\uac00" <= ch <= "\ud7af")
    )
    non_space = sum(1 for ch in text if not ch.isspace())
    if non_space == 0:
        return False
    ratio = letters / non_space
    # Judge the words around inline notation separately from the formula.
    contains_math = (
        math_ratio >= 0.20 or INLINE_MATH.search(text) or EQUATION_SYNTAX_RE.search(text)
        or any(not ch.isascii() and unicodedata.category(ch) == "Sm" for ch in text)
    )
    if contains_math:
        return has_math_prose(text)
    # Protect short equation/table rows dominated by digits or operators.
    digits = sum(1 for ch in text if ch.isdigit())
    if len(text) < 110 and digits / max(1, len(text)) > 0.25 and not re.match(r"^(?:Table|Fig\.?|Figure|表|图)\s+\d+", text, re.I):
        return False
    if HEADING_RE.match(text) and letters >= 3:
        return True
    if len(text) < 16 or letters < 8:
        return False
    if ratio < 0.45:
        return False
    return True


def _spans_columns(rect: fitz.Rect, split: float, width: float) -> bool:
    return rect.width > width * 0.46 and rect.x0 < split - 10 and rect.x1 > split + 10


def _split_column_blocks(blocks: list[dict], split: float | None, width: float):
    if split is None:
        yield from blocks
        return
    for block in blocks:
        group = []
        box = fitz.Rect()
        previous_side = None
        for line in block["lines"]:
            rect = fitz.Rect(line["bbox"])
            side = None if _spans_columns(rect, split, width) else rect.x0 >= split
            if group and side != previous_side:
                yield {"bbox": box, "lines": group}
                group, box = [], fitz.Rect()
            group.append(line)
            box |= rect
            previous_side = side
        if group:
            yield {"bbox": box, "lines": group}


def _clamp_to_column(rect: fitz.Rect, block: PageBlock) -> fitz.Rect:
    split = block.column_edge
    if split is not None:
        if block.rect.x0 < split:
            rect.x1 = min(rect.x1, split)
        else:
            rect.x0 = max(rect.x0, split)
    return rect


def extract_page_blocks(page: fitz.Page) -> list[PageBlock]:
    bounds = page.rect
    raw = page.get_text("dict", flags=fitz.TEXT_DEHYPHENATE | fitz.TEXTFLAGS_TEXT)
    text_blocks = [block for block in raw.get("blocks", ()) if block.get("type") == 0]
    lines = [
        Block(normalize_pdf_text("".join(span["text"] for span in line["spans"])), fitz.Rect(line["bbox"]), 0)
        for block in text_blocks for line in block["lines"]
    ]
    split = column_split(lines, bounds)
    protected = _protected_figure_rects(page, split)
    candidates: list[PageBlock] = []
    for block in _split_column_blocks(text_blocks, split, bounds.width):
        rect = fitz.Rect(block["bbox"]) & bounds
        if rect.is_empty or _inside_protected(rect, protected):
            continue
        text, font_size, is_bold, math_ratio = _clean_block_text(block)
        if not _is_translatable(text, rect, bounds, math_ratio):
            continue
        center_offset = abs((rect.x0 + rect.x1) / 2 - bounds.width / 2)
        centered = center_offset < bounds.width * 0.06 and rect.width < bounds.width * 0.84 and font_size >= 11.5
        column_edge = None
        if split is not None and not _spans_columns(rect, split, bounds.width):
            column_edge = split
        candidates.append(PageBlock(
            id="",
            rect=rect,
            text=text,
            font_size=font_size,
            bold=is_bold,
            centered=centered,
            rich=_rich_block_text(block),
            column_edge=column_edge,
        ))
    # Drop only true duplicate math/subscript fragments that would collide during
    # redaction. Adjacent prose blocks can share a few points of bbox overlap (inline
    # formula or superscript pushes their boxes together) without being duplicates —
    # dropping the smaller one there silently loses a whole translated sentence.
    filtered: list[PageBlock] = []
    for i, blk in enumerate(candidates):
        overlap_conflict = False
        blk_key = blk.text.casefold().strip()
        for j, other in enumerate(candidates):
            if i == j:
                continue
            inter = (blk.rect & other.rect).get_area()
            if inter <= 0 or inter / max(1.0, min(blk.rect.get_area(), other.rect.get_area())) <= 0.25:
                continue
            other_key = other.text.casefold().strip()
            shorter, longer = (blk_key, other_key) if len(blk_key) <= len(other_key) else (other_key, blk_key)
            duplicate = bool(shorter) and (shorter in longer or longer in shorter)
            if not duplicate:
                # Not a duplicate: keep the larger prose block, but never drop a
                # distinct sentence just because its box grazes a neighbour.
                if blk.rect.get_area() < other.rect.get_area() and inter / max(1.0, blk.rect.get_area()) > 0.6:
                    overlap_conflict = True
                    break
                continue
            # True duplicate formula fragment: drop the smaller copy.
            if blk.rect.get_area() < other.rect.get_area() or (blk.rect == other.rect and j < i):
                overlap_conflict = True
                break
        if not overlap_conflict:
            filtered.append(PageBlock(
                id=f"b{len(filtered)}",
                rect=blk.rect,
                text=blk.text,
                font_size=blk.font_size,
                bold=blk.bold,
                centered=blk.centered,
                rich=blk.rich,
                column_edge=blk.column_edge,
            ))
    return filtered


def _chunk_blocks(blocks: list[PageBlock], max_chars: int = 5500) -> list[list[PageBlock]]:
    chunks: list[list[PageBlock]] = []
    current: list[PageBlock] = []
    size = 0
    for block in blocks:
        if current and size + len(block.text) > max_chars:
            chunks.append(current)
            current, size = [], 0
        current.append(block)
        size += len(block.text)
    if current:
        chunks.append(current)
    return chunks


async def translate_blocks(
    blocks: list[PageBlock],
    target_lang: str,
    settings: research.LLMSettings,
) -> dict[str, str]:
    lang_code = normalize_lang(target_lang)
    lang_name = TARGET_LANGUAGES[lang_code][0]
    if not blocks:
        return {}
    if not research.provider_settings(settings)[0]:
        raise research.ProviderError("missing_api_key", "Configure an API key in AI Settings.")
    translated: dict[str, str] = {}
    instructions = (
        f"Translate every JSON value into natural, concise academic {lang_name}. "
        "Keep equations, math symbols, citations like [1] or (Vaswani et al., 2017), URLs, and standard technical "
        "acronyms intact. Keep translations concise so they fit the original PDF layout box. "
        "Some values contain inline <b>...</b> tags marking emphasised words: preserve those tags around the "
        "corresponding translated words and do not add or drop any tag. "
        "If a block is already in the target language, return it cleanly as-is. "
        "Return ONLY one valid JSON object mapping the exact same keys to translated strings."
    )
    for chunk in _chunk_blocks(blocks, max_chars=1800 if uses_managed_model(settings) else 5500):
        payload = {block.id: block.rich or block.text for block in chunk}
        reply = research.parse_json(await research.complete(settings, instructions, json.dumps(payload, ensure_ascii=False)))
        if not isinstance(reply, dict):
            raise research.ProviderError("invalid_response", "The provider did not return valid translated blocks.")
        for block in chunk:
            value = reply.get(block.id)
            if isinstance(value, str) and value.strip():
                cleaned = " ".join(normalize_pdf_text(value).split())
                if not cleaned:
                    continue
                if block.rich:
                    cleaned = _normalize_bold_tags(cleaned)
                else:
                    cleaned = cleaned.replace("<b>", "").replace("</b>", "")
                translated[block.id] = cleaned
    return translated


def _normalize_bold_tags(text: str) -> str:
    """Keep well-formed <b>…</b> pairs, drop stray/unbalanced tags from an LLM response."""
    text = text.replace("<B>", "<b>").replace("</B>", "</b>")
    kept: list[str] = []

    def _stash(match: re.Match) -> str:
        kept.append(match.group(1))
        return f"\x00{len(kept) - 1}\x00"

    stashed = BOLD_PAIR_RE.sub(_stash, text)
    stashed = stashed.replace("<b>", "").replace("</b>", "")
    for index, inner in enumerate(kept):
        stashed = stashed.replace(f"\x00{index}\x00", f"<b>{inner}</b>")
    return stashed


def _safe_box_for_block(block: PageBlock, all_blocks: list[PageBlock], bounds: fitz.Rect) -> fitz.Rect:
    """Keep box strictly within its column width and never collide vertically with the block below."""
    extra_h = 3.0 if block.rect.height < block.font_size * 1.9 else 1.5
    max_y1 = min(bounds.height - 5.0, block.rect.y1 + extra_h)
    for other in all_blocks:
        if other.id == block.id:
            continue
        horiz_overlap = min(block.rect.x1, other.rect.x1) - max(block.rect.x0, other.rect.x0)
        if horiz_overlap > 4.0 and other.rect.y0 >= block.rect.y1 - 1.5:
            max_y1 = min(max_y1, max(block.rect.y1, other.rect.y0 - 1.5))
    return _clamp_to_column(fitz.Rect(block.rect.x0, block.rect.y0, block.rect.x1, max_y1), block)


def render_translated_page_pdf(
    original_pdf_bytes: bytes,
    page_number: int,
    blocks: list[PageBlock],
    translations: dict[str, str],
    target_lang: str,
) -> bytes:
    lang_code = normalize_lang(target_lang)
    font_family = LANG_FONT_FAMILY.get(lang_code, '"Segoe UI", "Helvetica Neue", Arial, sans-serif')
    font_assets = _cjk_font_assets(lang_code)
    with fitz.open(stream=original_pdf_bytes, filetype="pdf") as src:
        if not 1 <= page_number <= len(src):
            raise ValueError(f"Page {page_number} out of range (1..{len(src)}).")
        out = fitz.open()
        out.insert_pdf(src, from_page=page_number - 1, to_page=page_number - 1)
        page = out[0]
        bounds = page.rect
        cleaned = {key: normalize_pdf_text(value).strip() for key, value in translations.items()}
        to_replace = [block for block in blocks if cleaned.get(block.id)]
        if to_replace:
            for block in to_replace:
                redact_rect = fitz.Rect(
                    max(0.0, block.rect.x0 - 0.8),
                    max(0.0, block.rect.y0 - 0.8),
                    min(bounds.width, block.rect.x1 + 0.8),
                    min(bounds.height, block.rect.y1 + 0.8),
                )
                page.add_redact_annot(_clamp_to_column(redact_rect, block), fill=False)
            page.apply_redactions(
                images=fitz.PDF_REDACT_IMAGE_NONE,
                graphics=fitz.PDF_REDACT_LINE_ART_NONE,
            )
            for block in to_replace:
                text = cleaned[block.id]
                box = _safe_box_for_block(block, blocks, bounds)
                base_size = round(max(7.0, min(18.0, block.font_size * (0.93 if lang_code in {"zh", "ja", "ko"} else 0.95))), 2)
                weight = "700" if block.bold else "400"
                align = "center" if block.centered else "left"
                safe_html = f"<div>{_block_html(text)}</div>"
                css = _block_css(
                    font_family=font_family, size=base_size, weight=weight,
                    align=align, line_height=1.26, font_assets=font_assets,
                )
                insert_kwargs = {"archive": font_assets[0]} if font_assets is not None else {}
                spare, _ = page.insert_htmlbox(box, safe_html, css=css, **insert_kwargs)
                if spare < 0:
                    # Try tighter leading before giving up on fitting the block.
                    tight_size = round(max(5.8, base_size * 0.82), 2)
                    tight_css = _block_css(
                        font_family=font_family, size=tight_size, weight=weight,
                        align=align, line_height=1.14, font_assets=font_assets,
                    )
                    page.insert_htmlbox(box, safe_html, css=tight_css, **insert_kwargs)
        data = out.tobytes(garbage=3, deflate=True)
        out.close()
        return data


def cache_dir(paper_folder: Path, target_lang: str) -> Path:
    return paper_folder / "bilingual_pdf" / normalize_lang(target_lang)


LAYOUT_CACHE_VERSION = "4"


def cached_page_path(paper_folder: Path, target_lang: str, page_number: int) -> Path:
    return cache_dir(paper_folder, target_lang) / f"page_{page_number}.pdf"


def ensure_cache_version(paper_folder: Path, target_lang: str):
    folder = cache_dir(paper_folder, target_lang)
    version_file = folder / ".version"
    if folder.is_dir() and (not version_file.is_file() or version_file.read_text(encoding="utf-8").strip() != LAYOUT_CACHE_VERSION):
        for old in folder.glob("page_*.pdf"):
            old.unlink(missing_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    version_file.write_text(LAYOUT_CACHE_VERSION, encoding="utf-8")


def list_cached_pages(paper_folder: Path, target_lang: str) -> list[int]:
    folder = cache_dir(paper_folder, target_lang)
    if not folder.is_dir():
        return []
    version_file = folder / ".version"
    if not version_file.is_file() or version_file.read_text(encoding="utf-8").strip() != LAYOUT_CACHE_VERSION:
        return []
    pages = []
    for item in folder.glob("page_*.pdf"):
        match = re.fullmatch(r"page_(\d+)\.pdf", item.name)
        if match:
            pages.append(int(match.group(1)))
    return sorted(pages)


def _overlay_annotations_on_rect(page: fitz.Page, paper: PaperDocument, page_number: int, target_rect: fitz.Rect):
    """Write native clickable PDF highlights & area rectangles mapped into target_rect."""
    for item in paper.annotations:
        if item.page != page_number or not item.rects:
            continue
        quads = [
            fitz.Rect(
                target_rect.x0 + rect.x * target_rect.width,
                target_rect.y0 + rect.y * target_rect.height,
                target_rect.x0 + (rect.x + rect.w) * target_rect.width,
                target_rect.y0 + (rect.y + rect.h) * target_rect.height,
            ).quad
            for rect in item.rects
        ]
        if item.kind == "area":
            for quad in quads:
                mark = page.add_rect_annot(quad.rect)
                mark.set_colors(stroke=pdf_export.COLORS[item.color], fill=pdf_export.COLORS[item.color])
                mark.set_info(title="PaperLens", content=pdf_export.popup_text(item))
                mark.update(opacity=0.28)
        else:
            mark = page.add_highlight_annot(quads)
            mark.set_colors(stroke=pdf_export.COLORS[item.color])
            mark.set_info(title="PaperLens", content=pdf_export.popup_text(item))
            mark.update(opacity=0.55)


def _append_notes_appendix(pdf: fitz.Document, paper: PaperDocument, original_count: int):
    if not (paper.annotations or paper.notes.strip() or paper.ai_summary):
        return
    appendix = pdf_export.Appendix(pdf)
    appendix.cjk(pdf_export.MARGIN, 87, pdf_export.TITLE, 22)
    appendix.cjk(pdf_export.MARGIN, 112, f"原文 {original_count} 页  /  批注 {len(paper.annotations)} 条", 10, pdf_export.MUTED)
    appendix.y = 130
    appendix.card("文献信息", [("", paper.title, pdf_export.INK)], pdf_export.COLORS["sky"])
    if summary := paper.ai_summary:
        appendix.card("AI 中文导读摘要" if summary.source == "llm" else "离线导读摘录", [
            ("核心结论", summary.tldr, pdf_export.INK),
            ("背景痛点", summary.background, pdf_export.INK),
            ("核心方法", "\n".join(f"{idx}. {pt}" for idx, pt in enumerate(summary.method_points, 1)), pdf_export.INK),
            ("实验结论", summary.results, pdf_export.INK),
        ], pdf_export.COLORS["sky"])
        for idea in summary.idea_highlights or ():
            appendix.card("AI 核心句", [
                ("原文", idea.quote, pdf_export.MUTED),
                ("中文翻译", idea.translation, pdf_export.INK),
                ("高亮原因", idea.reason, pdf_export.INK),
            ], pdf_export.COLORS["emerald"], idea.page)
    for item in paper.annotations:
        appendix.card(pdf_export.annotation_label(item), [
            ("原文", item.quote, pdf_export.MUTED),
            ("中文翻译", item.translation, pdf_export.INK),
            ("个人批注", item.comment, pdf_export.INK),
        ], pdf_export.COLORS[item.color], item.page)
    if paper.notes.strip():
        appendix.card("自由笔记", [("", paper.notes, pdf_export.INK)], pdf_export.COLORS["sky"])


def build_merged_translated_pdf(
    original_pdf_bytes: bytes,
    paper_folder: Path,
    target_lang: str,
    paper: PaperDocument | None = None,
    include_annotations: bool = False,
) -> bytes:
    """Merge cached translated pages (fallback to original) into one downloadable PDF, optionally with native annotations."""
    lang_code = normalize_lang(target_lang)
    with fitz.open(stream=original_pdf_bytes, filetype="pdf") as src:
        original_count = len(src)
        merged = fitz.open()
        for page_index in range(original_count):
            cached = cached_page_path(paper_folder, lang_code, page_index + 1)
            loaded_cached = False
            if cached.is_file():
                try:
                    with fitz.open(stream=cached.read_bytes(), filetype="pdf") as page_doc:
                        if len(page_doc) > 0:
                            merged.insert_pdf(page_doc, from_page=0, to_page=0)
                            loaded_cached = True
                except (OSError, RuntimeError, ValueError):
                    loaded_cached = False
            if not loaded_cached:
                merged.insert_pdf(src, from_page=page_index, to_page=page_index)
            if include_annotations and paper is not None:
                dest_page = merged[-1]
                _overlay_annotations_on_rect(dest_page, paper, page_index + 1, dest_page.rect)
        if include_annotations and paper is not None:
            _append_notes_appendix(merged, paper, original_count)
        data = merged.tobytes(garbage=3, deflate=True)
        merged.close()
        return data


def build_side_by_side_bilingual_pdf(
    original_pdf_bytes: bytes,
    paper_folder: Path,
    target_lang: str,
    paper: PaperDocument | None = None,
    include_annotations: bool = True,
) -> bytes:
    """Build a 2-up landscape PDF: Original page on the left, Layout-Preserved Translated page on the right."""
    lang_code = normalize_lang(target_lang)
    pad = 10.0
    gutter = 10.0
    with fitz.open(stream=original_pdf_bytes, filetype="pdf") as src:
        original_count = len(src)
        dual = fitz.open()
        for page_index in range(original_count):
            orig_page = src[page_index]
            w, h = orig_page.rect.width, orig_page.rect.height
            sheet = dual.new_page(width=w * 2 + pad * 2 + gutter, height=h + pad * 2)
            sheet.draw_rect(sheet.rect, color=None, fill=(0.975, 0.98, 0.99))
            left_rect = fitz.Rect(pad, pad, pad + w, pad + h)
            right_rect = fitz.Rect(pad + w + gutter, pad, pad + w * 2 + gutter, pad + h)
            sheet.draw_rect(left_rect, color=(0.86, 0.89, 0.93), fill=(1, 1, 1), width=0.5)
            sheet.draw_rect(right_rect, color=(0.86, 0.89, 0.93), fill=(1, 1, 1), width=0.5)
            sheet.show_pdf_page(left_rect, src, page_index)

            cached = cached_page_path(paper_folder, lang_code, page_index + 1)
            rendered_right = False
            if cached.is_file():
                try:
                    with fitz.open(stream=cached.read_bytes(), filetype="pdf") as trans_doc:
                        if len(trans_doc) > 0:
                            sheet.show_pdf_page(right_rect, trans_doc, 0)
                            rendered_right = True
                except (OSError, RuntimeError, ValueError):
                    rendered_right = False
            if not rendered_right:
                sheet.show_pdf_page(right_rect, src, page_index)

            if include_annotations and paper is not None:
                _overlay_annotations_on_rect(sheet, paper, page_index + 1, left_rect)
        if include_annotations and paper is not None:
            _append_notes_appendix(dual, paper, original_count)
        data = dual.tobytes(garbage=3, deflate=True)
        dual.close()
        return data

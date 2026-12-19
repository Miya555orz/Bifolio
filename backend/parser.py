import re
from dataclasses import dataclass
from pathlib import Path
from statistics import median

import pymupdf as fitz

from .layout import LIST, has_math_prose, merge_baselines, native_tables, normalize_pdf_text, reconstruct_prose
from .models import Anchor, PaperBuilder, PaperDocument
from .references import CAPTION, EQUATION_END, key_for, label_for, link_references

NAMED = re.compile(
    r"^(?:abstract|introduction|background(?: and related work)?|motivation|problem (?:statement|formulation)|"
    r"related work|literature review|preliminar(?:y|ies)|methods?|methodology|materials and methods|"
    r"approach|evaluation|experiments?(?: and results)?|experiments?(?:al)? (?:setup|results)|"
    r"results(?: and discussion)?|discussion|limitations|conclusions?|references|"
    r"acknowledg(?:e)?ments?|appendix|摘要|引言|绪论|研究背景|相关工作|研究方法|方法|实验|实验结果|"
    r"结果|讨论|局限性|结论|参考文献|致谢|附录)\s*[.:：]?$", re.I,
)
NUMBERED = re.compile(r"^(?:(?:\d+(?:\.\d+)*|[IVX]{1,6})[.)、．]?\s+|[一二三四五六七八九十]+[、．]|第[一二三四五六七八九十\d]+[章节]\s*)\S")
ABSTRACT = re.compile(r"^(abstract|摘要)\s*[-—:：.]\s*(.+)$", re.I)
CJK = re.compile(r"[\u2e80-\u9fff]")


@dataclass
class Block:
    text: str
    box: fitz.Rect
    size: float
    bold: bool = False
    lines: int = 1
    tag: str = ""
    table_rows: list[list[str]] | None = None


def join_text(parts: list[str]) -> str:
    text = ""
    for part in parts:
        if not text:
            text = part
        elif text.endswith("-") and part[:1].islower():
            text = text[:-1] + part
        elif CJK.search(text[-1:]) or CJK.search(part[:1]):
            text += part
        else:
            text += " " + part
    return text


def is_heading(block: Block, body_size: float | None) -> bool:
    if len(block.text) > 115 or block.lines > 2 or (body_size and block.size < body_size * .9):
        return False
    prefix = NUMBERED.match(block.text)
    if prefix is None:
        return bool(NAMED.fullmatch(block.text))
    title = block.text[prefix.end() - 1:]
    return bool(NAMED.fullmatch(title) or (
        (block.bold or (body_size and block.size > body_size * 1.07) or title.isupper())
        and len(title.split()) <= 12 and not title.endswith((":", ",", ";"))
    ))


def extract_blocks(page: fitz.Page) -> list[Block]:
    blocks = []
    for raw in page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)["blocks"]:
        lines = []
        for line in raw.get("lines", []):
            spans = line["spans"]
            text = normalize_pdf_text("".join(span["text"] for span in spans)).strip()
            if text and abs(line["dir"][1]) < .15:
                lines.append(Block(text, fitz.Rect(line["bbox"]), max(span["size"] for span in spans),
                                   any(span["flags"] & 16 for span in spans)))
        group = []
        for line in lines:
            if group and (
                (line.box.y0 < group[-1].box.y1 - 3 and abs(line.box.x0 - group[-1].box.x0) > 25)
                or (abs(line.box.x0 - group[-1].box.x0) > 50
                    and line.box.x0 > page.rect.width * .46)
            ):
                blocks.append(merge(group))
                group = []
            if group and (LIST.match(line.text) or (
                line.box.y0 - group[-1].box.y0 > line.size * 1.5
                and not CAPTION.match(group[0].text)
            )):
                blocks.append(merge(group))
                group = []
            caption = CAPTION.match(line.text)
            if caption and re.match(r"^\s*[.:：、]", line.text[caption.end("number"):]) and group:
                blocks.append(merge(group))
                group = []
            if is_heading(line, None):
                if group:
                    blocks.append(merge(group))
                    group = []
                blocks.append(line)
            elif EQUATION_END.search(line.text) and not has_math_prose(line.text):
                if group:
                    blocks.append(merge(group))
                    group = []
                line.tag = "equation_candidate"
                blocks.append(line)
            else:
                group.append(line)
        if group:
            blocks.append(merge(group))
    return blocks


def merge(lines: list[Block]) -> Block:
    box = fitz.Rect(lines[0].box)
    for line in lines[1:]:
        box |= line.box
    return Block(join_text([line.text for line in lines]), box, max(line.size for line in lines),
                 sum(line.bold for line in lines) > len(lines) / 2, len(lines))


def column_split(blocks: list[Block], bounds: fitz.Rect) -> float | None:
    width = bounds.width
    prose = [block for block in blocks if len(block.text) > 33 and block.box.width > width * .16
             and block.box.width < width * .54]
    candidates = [bounds.x0 + width * i / 100 for i in range(39, 62)]
    def score(split):
        left = sum(block.box.x1 <= split for block in prose)
        right = sum(block.box.x0 >= split for block in prose)
        crossing = len(prose) - left - right
        return min(left, right) - crossing, -abs(split - bounds.x0 - width / 2)
    best = max(candidates, key=score)
    return best if score(best)[0] >= 1 else None


def reading_order(blocks: list[Block], split: float | None, page_width: float) -> list[Block]:
    ordered = sorted(blocks, key=lambda block: (block.box.y0, block.box.x0))
    if split is None:
        return ordered
    output = []
    pending = []
    def flush():
        output.extend(sorted(pending, key=lambda block: (block.box.x0 >= split, block.box.y0, block.box.x0)))
        pending.clear()
    for block in ordered:
        if block.box.x0 < split - 10 < split + 10 < block.box.x1 and block.box.width > page_width * .46:
            flush()
            output.append(block)
        else:
            pending.append(block)
    flush()
    return output


def visual_boxes(page: fitz.Page) -> list[fitz.Rect]:
    boxes = [fitz.Rect(image["bbox"]) for image in page.get_image_info()]
    for drawing in page.get_drawings():
        rect = fitz.Rect(drawing["rect"]) + (-.9, -.9, .9, .9)
        if rect.width < page.rect.width * .96 and rect.height < page.rect.height * .86:
            boxes.append(rect)
    return [box for box in boxes if box.width >= 2 and box.height >= 1]


def caption_crop(caption: Block, kind: str, blocks: list[Block], visuals: list[fitz.Rect],
                 region: fitz.Rect) -> fitz.Rect | None:
    above = kind == "fig"
    edge = caption.box.y0 if above else caption.box.y1
    depth = min(390 if above else 270, region.height * .56)
    lower, upper = (edge - depth, edge - .5) if above else (edge + .5, edge + depth)
    prose = [item for item in blocks if item is not caption and item.box.intersects(region)
             and (CAPTION.match(item.text) or (len(item.text) > 95 and item.lines >= 2 and item.size >= caption.size * .94))]
    if above:
        lower = max([lower, *(item.box.y1 for item in prose if item.box.y1 <= edge)])
    else:
        upper = min([upper, *(item.box.y0 for item in prose if item.box.y0 >= edge)])
    band = fitz.Rect(region.x0, lower, region.x1, upper) & region
    candidates = [box & band for box in visuals if box.intersects(band)
                  and (box & band).get_area() >= box.get_area() * .60]
    if kind == "table":
        candidates += [item.box & band for item in blocks if item is not caption and item.box.intersects(band)
                       and not CAPTION.match(item.text) and item.lines <= 9
                       and item.box.y0 >= band.y0 and item.box.y1 <= band.y1
                       and (item.box & band).width >= item.box.width * .6]
    if not candidates:
        if kind == "fig":
            candidates = [item.box & band for item in blocks if item is not caption
                          and item.box.intersects(band) and not CAPTION.match(item.text)]
        if not candidates:
            return band if above and band.height > 14 else None
    candidates.sort(key=lambda box: edge - box.y1 if above else box.y0 - edge)
    box = fitz.Rect(candidates[0])
    for item in candidates[1:]:
        gap = box.y0 - item.y1 if above else item.y0 - box.y1
        if gap <= 27:
            box |= item
    # Include labels and table cells adjacent to the detected visual.
    expanded = box + (-18, -10, 18, 10)
    for item in blocks:
        if item is not caption and item.box.intersects(expanded) and item.box.intersects(band) and item not in prose:
            box |= item.box & band
    return (box + (-7, -6, 7, 6)) & band


def region_for(block: Block, split: float | None, bounds: fitz.Rect) -> fitz.Rect:
    if split is None or block.box.x0 < split - 10 < split + 10 < block.box.x1:
        return bounds
    if block.box.x0 < split:
        return fitz.Rect(bounds.x0, bounds.y0, split, bounds.y1)
    return fitz.Rect(split, bounds.y0, bounds.x1, bounds.y1)


def extend_captions(blocks, split, bounds, body_size):
    hidden = set()
    output = []
    for index, block in enumerate(blocks):
        match = CAPTION.match(block.text)
        if not match or match["caption"]:
            continue
        region = region_for(block, split, bounds)
        continuation = [
            (i, item) for i, item in enumerate(blocks)
            if i != index and 0 <= item.box.y0 - block.box.y0
            and item.box.y0 - block.box.y1 <= block.size * .7
            and item.box.intersects(region) and item.size <= min(body_size * .95, block.size * 1.12)
            and len(item.text) > 14 and not CAPTION.match(item.text)
            and (item.box.y0 >= block.box.y1 - 3 or item.box.x0 >= block.box.x1 - 1
                 or (item.box.width > block.box.width * 3 and abs(item.box.y0 - block.box.y0) <= 2))
        ]
        if continuation:
            i, item = min(continuation, key=lambda pair: (pair[1].box.y0, pair[1].box.x0))
            output.append(merge([block, item]))
            hidden.update((i, index))
    return [item for i, item in enumerate(blocks) if i not in hidden] + output


def extract_anchors(page, blocks, split, paper_id, assets, anchors):
    visuals = visual_boxes(page)
    hidden = set()
    table_rects = []
    for index, block in enumerate(blocks):
        match = CAPTION.match(block.text)
        equation = EQUATION_END.search(block.text) if block.tag else None
        region = region_for(block, split, page.rect)
        if match:
            key = key_for(match["kind"], match["number"])
            kind = key.split(":")[0]
            # A prose sentence beginning with a reference is common in PDFs.
            tail = block.text[match.end("number"):]
            if not re.match(r"^\s*[.:：、]", tail) and re.match(
                r"\s+(?:shows?|illustrates?|depicts?|presents?|summari[sz]es?|is|was|compares?|lists?|reports?)\b",
                tail, re.I,
            ):
                continue
            box = caption_crop(block, kind, blocks, visuals, region)
            if box is None and kind == "table":
                box = caption_crop(block, "fig", blocks, visuals, region)
            caption = match["caption"] or block.text
        elif equation and block.box.x1 >= region.x1 - region.width * .23:
            lhs = block.text[:equation.start()].strip()
            if len(lhs) > 105 or (lhs and not re.search(r"[=+×*/∑∫−≈≤≥^<>]", lhs)):
                continue
            neighbors = [other.box for other in blocks if other is not block and other.box.intersects(region)
                         and min(other.box.y1, block.box.y1) - max(other.box.y0, block.box.y0) > 1]
            if not lhs and not neighbors:
                continue
            key = key_for("Eq", equation["number"])
            kind = "eq"
            box = fitz.Rect(block.box)
            for neighbor in neighbors:
                box |= neighbor
            prose = [other for other in blocks if other is not block and other.box.intersects(region)
                     and (CAPTION.match(other.text) or is_heading(other, None)
                          or (other.lines >= 2 and other.box.width > region.width * .60 and len(other.text) > 70))]
            top = max([block.box.y0 - block.size * 7, *(item.box.y1 for item in prose if item.box.y1 <= box.y0)])
            bottom = min([box.y1 + block.size * 3, *(item.box.y0 for item in prose if item.box.y0 >= box.y1)])
            fragments = [other for other in blocks if other is not block and other.box.intersects(region)
                         and other not in prose and not other.tag and top <= other.box.y0
                         and other.box.y1 <= bottom and len(other.text) < 65]
            for fragment in fragments:
                box |= fragment.box
            box = (box + (-8, -5, 8, 5)) & fitz.Rect(region.x0, top, region.x1, bottom) & region
            caption = f"Equation ({equation['number']})"
        else:
            continue
        if box is None or box.is_empty or box.width < 4 or box.height < 4:
            continue
        if key not in anchors:
            file_name = key.replace(":", "_") + ".png"
            page.get_pixmap(dpi=200, clip=box, alpha=False).save(assets / file_name)
            anchors[key] = Anchor(type={"fig": "figure", "table": "table", "eq": "equation"}[kind],
                                  label=label_for(key), caption=caption, page=page.number + 1,
                                  image_url=f"/static/papers/{paper_id}/assets/{file_name}")
        hidden.add(index)
        if kind == "table":
            table_rects.append(box)
        for other_index, other in enumerate(blocks):
            if (other.box & box).get_area() >= other.box.get_area() * .82:
                hidden.add(other_index)
    return hidden, table_rects


def parse_pdf(source: Path | bytes, paper_id: str, output: Path, filename: str | None = None) -> PaperDocument:
    assets = output / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    source_name = filename or (source.name if isinstance(source, Path) else "paper.pdf")
    with fitz.open(stream=source.read_bytes() if isinstance(source, Path) else source, filetype="pdf") as pdf:
        if not pdf.is_pdf or pdf.needs_pass or not len(pdf):
            raise ValueError("Upload a readable, unencrypted PDF.")
        first = extract_blocks(pdf[0])
        viable = [item for item in first if item.box.y0 < pdf[0].rect.height * .38 and len(item.text) >= 8
                  and not NAMED.fullmatch(item.text)]
        largest = max((item.size for item in viable), default=0)
        title_blocks = []
        for item in sorted(viable, key=lambda value: value.box.y0):
            if item.size >= largest * .96 and (not title_blocks or item.box.y0 - title_blocks[-1].box.y1 < 17):
                title_blocks.append(item)
        meta_title = (pdf.metadata or {}).get("title", "").strip()
        title = join_text([item.text for item in title_blocks]) or meta_title or Path(source_name).stem
        builder = PaperBuilder(title)
        anchors = {}
        page_count = len(pdf)
        previous_split = None
        page_sizes = []
        for page in pdf:
            page_sizes.append((page.rect.width, page.rect.height))
            blocks = first if page.number == 0 else extract_blocks(page)
            sample = [item.size for item in blocks if len(item.text) >= 55 and not CAPTION.match(item.text)]
            body_size = median(sample) if sample else 10
            split = column_split(blocks, page.rect)
            if split is not None:
                previous_split = split / page.rect.width
            elif previous_split is not None and not any(
                item.box.width > page.rect.width * .68 and item.lines > 1
                and len(item.text) > 115 and not CAPTION.match(item.text) for item in blocks
            ):
                split = previous_split * page.rect.width
            blocks = extend_captions(blocks, split, page.rect, body_size)
            hidden, table_rects = extract_anchors(page, blocks, split, paper_id, assets, anchors)
            tables, table_text = native_tables(page, blocks, table_rects)
            hidden.update(table_text)
            body = [item for index, item in enumerate(blocks) if index not in hidden
                    and not (page.number == 0 and item in title_blocks)
                    and not (item.box.y0 > page.rect.height * .92 and item.text.isdecimal())]
            body = merge_baselines(body, split, merge, cover=page.number == 0)
            body += [Block("\n".join(" | ".join(row) for row in rows), box, body_size,
                           tag="table", table_rows=rows) for box, rows in tables]
            ordered = reading_order(body, split, page.rect.width)
            for item in reconstruct_prose(ordered, split, lambda block: is_heading(block, body_size), merge):
                inline_abstract = ABSTRACT.match(item.text)
                if item.tag in ("metadata", "table"):
                    builder.paragraph(item.text, page.number + 1, table_rows=item.table_rows)
                elif inline_abstract:
                    builder.heading("摘要" if inline_abstract[1] == "摘要" else "Abstract", page.number + 1)
                    builder.paragraph(inline_abstract[2], page.number + 1)
                elif is_heading(item, body_size):
                    builder.heading(item.text, page.number + 1)
                else:
                    builder.paragraph(item.text, page.number + 1)
        if not builder.sections and not anchors and not any(page.get_images() or page.get_drawings() for page in pdf):
            raise ValueError("This PDF is blank. For scanned content, import MinerU OCR output.")
    paper = PaperDocument(paper_id=paper_id, title=builder.title, source_filename=source_name,
                          page_count=page_count, parser_engine="pymupdf", sections=builder.sections,
                          anchors=anchors, has_pdf=True, page_sizes=page_sizes)
    link_references(paper)
    return paper

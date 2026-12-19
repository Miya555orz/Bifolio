import re
import unicodedata


COVER_LABEL = re.compile(
    r"^(?:课程名称|课程名|项目名称|项目名|学院|专业|姓名|报告人|学号|指导教师|指导老师|"
    r"实验时间|提交时间|实验名称|实验日期|年级|班级|院系|日期|作者|题目|学校)(?:[:：])?$"
)
PDF_GLYPH_ARTIFACTS = re.compile(r"[\x00\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd]")
INLINE_MATH = re.compile(r"(?<!\\)\${1,2}[^$\n]+(?<!\\)\${1,2}")
PROSE_WORDS = re.compile(r"\b[A-Za-z]{2,}\b(?!\s*\()")
PROSE_CUES = {
    "a", "an", "and", "are", "assume", "choose", "consider", "define", "for", "from", "is",
    "let", "of", "require", "set", "the", "use", "we", "when", "where", "with",
}


def normalize_pdf_text(text: str) -> str:
    return unicodedata.normalize("NFKC", PDF_GLYPH_ARTIFACTS.sub("", text))


def has_math_prose(text: str) -> bool:
    outside_math = INLINE_MATH.sub(" ", text)
    words = PROSE_WORDS.findall(outside_math)
    cjk = re.findall(r"[\u3400-\u9fff\u3041-\u30ff\uac00-\ud7af]", outside_math)
    return (
        len(words) >= 4
        or len(cjk) >= 4
        or (outside_math.rstrip().endswith((".", "!", "?", "。", "！", "？")) and len(words) + len(cjk) >= 2)
        or (bool(words or cjk) and outside_math != text)
        or any(word.lower() in PROSE_CUES for word in words)
    )


HAN = re.compile(r"[\u3400-\u9fff]")
CJK_SHORT = re.compile(r"^[\u3400-\u9fff]{1,4}$")
LIST = re.compile(r"^(?:[•·●▪–-]\s+|\(?\d+[.)、]\s*|[一二三四五六七八九十]+[、．])")


def cover_text(text):
    return re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", text).strip()


def same_row(first, second):
    a, b = first.box, second.box
    return abs((a.y0 + a.y1 - b.y0 - b.y1) / 2) <= min(a.height, b.height) * .45


def merge_baselines(blocks, split, merge, *, cover=False):
    """Merge short positioned fragments while leaving independent columns alone."""
    eligible = [b for b in blocks if b.lines == 1 and not b.tag]
    rows = []
    for block in sorted(eligible, key=lambda b: ((b.box.y0 + b.box.y1) / 2, b.box.x0)):
        if rows and same_row(rows[-1][0], block):
            rows[-1].append(block)
        else:
            rows.append([block])
    removed = set()
    output = []
    for row in rows:
        row.sort(key=lambda b: b.box.x0)
        i = 0
        while i < len(row):
            start = i
            combined = cover_text(row[i].text)
            while i + 1 < len(row):
                left, right = row[i:i+2]
                gap = right.box.x0 - left.box.x1
                across = split is not None and left.box.x1 <= split <= right.box.x0
                if (not CJK_SHORT.fullmatch(combined) or not CJK_SHORT.fullmatch(cover_text(right.text))
                        or not -1 <= gap <= left.size * 2.8 or across):
                    break
                # A recognized label is complete when the next fragment starts a value.
                if cover and COVER_LABEL.fullmatch(combined):
                    break
                combined += cover_text(right.text)
                i += 1
            if cover and COVER_LABEL.fullmatch(combined) and i + 1 < len(row):
                right = row[i + 1]
                gap = right.box.x0 - row[i].box.x1
                if -1 <= gap <= row[i].size * 15 and not COVER_LABEL.fullmatch(cover_text(right.text)):
                    value = right.text.strip().lstrip(":：").strip()
                    if value:
                        pair = merge(row[start:i+2])
                        pair.text = combined.rstrip(":：") + "：" + value
                        pair.tag = "metadata"
                        output.append(pair)
                        removed.update(id(b) for b in row[start:i+2])
                        i += 2
                        continue
            if i > start:
                merged = merge(row[start:i+1])
                merged.text = combined
                output.append(merged)
                removed.update(id(b) for b in row[start:i+1])
            elif cover and ":" in combined and COVER_LABEL.fullmatch(combined.split(":", 1)[0]):
                row[i].text = combined.replace(":", "：", 1)
                row[i].tag = "metadata"
            i += 1
    return [b for b in blocks if id(b) not in removed] + output


def reconstruct_prose(blocks, split, heading, merge):
    output = []
    for block in blocks:
        if output:
            previous = output[-1]
            line_height = max(1, previous.box.height / previous.lines)
            vertical = block.box.y0 - previous.box.y1 + line_height
            same_column = split is None or (previous.box.x0 >= split) == (block.box.x0 >= split)
            if (same_column and not previous.tag and not block.tag and not heading(previous) and not heading(block)
                    and not LIST.match(previous.text) and not LIST.match(block.text)
                    and not re.search(r"[.!?。？！；;：:][\u201d\"')）]?$", previous.text)
                    and abs(previous.box.x0 - block.box.x0) <= previous.size * .65
                    and abs(previous.size - block.size) <= previous.size * .15
                    and .68 * previous.size <= vertical <= 1.5 * previous.size
                    and len(previous.text) >= 12):
                combined = merge([previous, block])
                combined.lines = previous.lines + block.lines
                output[-1] = combined
                continue
        output.append(block)
    return output


def native_tables(page, blocks, table_rects):
    """Return structured uncropped tables and the text fragments they replace."""
    tables, hidden = [], set()
    for table in page.find_tables().tables:
        box = type(page.rect)(table.bbox)
        inside = [i for i, block in enumerate(blocks) if block.box.get_area() and
                  (block.box & box).get_area() >= block.box.get_area() * .68]
        if any((box & visual).get_area() >= box.get_area() * .55 for visual in table_rects):
            hidden.update(inside)
            continue
        rows = [[cover_text(normalize_pdf_text((cell or "").replace("\n", " "))) for cell in row] for row in table.extract()]
        rows = [row for row in rows if any(row)]
        if len(rows) < 2 or sum(sum(bool(cell) for cell in row) >= 2 for row in rows) < 2:
            continue
        tables.append((box, rows))
        hidden.update(inside)
    return tables, hidden

import json
import math
import re
import unicodedata
from collections import Counter
from html import unescape
from pathlib import Path
from typing import Any, Iterable, Literal

import pymupdf as fitz
from pydantic import BaseModel, Field

from .layout import COVER_LABEL
from .llm import LLMSettings
from .models import Digest, Evidence, HighlightRect, IdeaHighlight, PaperDocument, PaperSummary
from .provider import ProviderError, complete, provider_settings, uses_managed_model

Language = Literal["zh", "en"]


class ResearchRequest(BaseModel):
    settings: LLMSettings = Field(default_factory=LLMSettings)
    lang: Language = "zh"


class GenerationRequest(ResearchRequest):
    force: bool = False


class TranslationRequest(ResearchRequest):
    target: Language | None = None
    section_id: str | None = Field(default=None, max_length=100)
    text: str = Field(default="", max_length=6000)
    context: str = Field(default="", max_length=10000)


class ExplainRequest(ResearchRequest):
    text: str = Field(min_length=1, max_length=6000)
    context: str = Field(default="", max_length=10000)


class Question(ResearchRequest):
    question: str = Field(min_length=1, max_length=1500)


STOP = set("a an the and or to of in on is are was were what how why which does do did for from this that it with".split())
CHINESE_TEXT = re.compile(r"[\u3400-\u9fff]")
TERMS = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+")
DIGEST_PATTERNS = {
    "tldr": r"abstract|introduction|摘要|概述|引言",
    "contributions": r"contribut|novel|we (?:present|propose|introduce)|贡献|创新|提出",
    "method_points": r"method|framework|design|approach|方法|模型|框架|实现|设计",
    "key_results": r"experiment|result|evaluat|performance|实验|结果|评估|性能",
    "limitations": r"limitation|future work|we did not|局限|受限|不足|未来工作",
}


def target_language(text: str) -> Language:
    sample = text[:2500]
    han = len(re.findall(r"[\u3400-\u9fff]", sample))
    latin = len(re.findall(r"[a-zA-Z]", sample))
    return "en" if han > latin * .32 else "zh"


def terms(text: str) -> list[str]:
    output = []
    for chunk in TERMS.findall(unicodedata.normalize("NFKC", text).lower()):
        if "\u3400" <= chunk[0] <= "\u9fff":
            output += [chunk[i:i+2] for i in range(max(1, len(chunk) - 1))]
        elif chunk not in STOP:
            output.append(chunk)
    return output


def passages(paper: PaperDocument):
    for section in paper.sections:
        for paragraph in section.paragraphs:
            if paragraph.text.strip():
                yield section, Evidence(section_id=section.id, paragraph_id=paragraph.id,
                                        page=paragraph.page, text=paragraph.text)


def retrieve(paper: PaperDocument, query: str, limit: int = 5) -> list[Evidence]:
    query_terms = set(terms(query))
    if not query_terms:
        return []
    docs = [(record, Counter(terms(section.title + " " + record.text))) for section, record in passages(paper)]
    if not docs:
        return []
    sizes = [sum(counts.values()) for _, counts in docs]
    avg = sum(sizes) / len(docs) or 1
    frequency = Counter(term for _, counts in docs for term in query_terms.intersection(counts))
    ranked = []
    for (record, counts), size in zip(docs, sizes):
        score = 0.0
        for term in query_terms.intersection(counts):
            inverse = math.log1p((len(docs) - frequency[term] + .5) / (frequency[term] + .5))
            freq = counts[term]
            score += inverse * 2.5 * freq / (freq + 1.5 * (.25 + .75 * size / avg))
        if score:
            ranked.append((score, record))
    ranked.sort(key=lambda row: row[0], reverse=True)
    return [record for _, record in ranked[:limit]]


def offline_digest(paper: PaperDocument) -> Digest:
    records = list(passages(paper))
    cover_sections = {
        section.id for section, record in records if record.page == 1
        and record.text.partition("：")[1] and COVER_LABEL.fullmatch(record.text.partition("：")[0])
    }
    relevant = [(section, record) for section, record in records
                if not (record.page == 1 and section.id in cover_sections)]
    if relevant:
        records = relevant
    selected = {}
    for field, pattern in DIGEST_PATTERNS.items():
        ranked = []
        for section, record in records:
            if field == "limitations" and re.search(r"references|参考文献", section.title, re.I):
                continue
            if len(record.text) < 18 and not re.search(pattern, record.text, re.I):
                continue
            sentences = re.split(r"(?<=[。！？])|(?<=[.!?])\s+(?=[A-Z])", record.text)
            relevant = [sentence.strip() for sentence in sentences if re.search(pattern, sentence, re.I)]
            heading = bool(re.search(pattern, section.title, re.I))
            if heading or relevant:
                excerpt = next((sentence for sentence in relevant if len(sentence) >= 18), "")
                excerpt = excerpt or record.text.strip()
                ranked.append((2 * heading + bool(relevant), record.model_copy(update={"text": excerpt[:520]})))
        ranked.sort(key=lambda row: row[0], reverse=True)
        selected[field] = [record for _, record in ranked[:1 if field == "tldr" else 3]]
    if not selected["tldr"] and records:
        record = next((record for _, record in records if len(record.text) >= 70), records[0][1])
        selected["tldr"] = [record.model_copy(update={"text": record.text[:520]})]
    return Digest(**selected)


def parse_json(answer: str | None):
    if not answer:
        return None
    decoder = json.JSONDecoder()
    for start in re.finditer(r"\{", answer):
        try:
            value, _ = decoder.raw_decode(answer, start.start())
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def offline_summary(paper: PaperDocument) -> PaperSummary:
    digest = offline_digest(paper)
    background = next((record.text for section, record in passages(paper)
                       if re.search(r"background|motivation|related work|背景|相关工作", section.title, re.I)), "")
    return PaperSummary(
        tldr=digest.tldr[0].text if digest.tldr else "",
        background=background[:420],
        method_points=list(dict.fromkeys(record.text for record in digest.method_points[:3])),
        results=digest.key_results[0].text if digest.key_results else "",
    )


REVIEWER_WALKTHROUGH_PROMPT = """请以审稿人的视角给我讲解这篇 Paper，重点回答以下问题：
1. Research Problem：这篇论文提出并试图解决的研究问题是什么？请调研并补充必要的研究背景。为什么这个问题重要？解决这个问题能够带来哪些具体价值？
2. Prior Work：这个问题之前是否已经被解决？已有研究采用了哪些方法？为什么这些方法仍然存在不足？
3. Core Intuition：这篇论文提出的方法，其核心 Intuition 是什么？请用易懂、清晰、简洁（concise）的语言，解释这篇论文 Core Idea 的本质。
4. Method：这篇论文的具体方法是什么？请结合一个真实、具体的例子，完整讲解从输入（Input）、中间处理（Processing）到输出（Output）的整个 Pipeline。

补充要求：
- 讲解风格：参考 Andrej Karpathy 和 Kaiming He 的技术讲解风格，语言自然，有真人研究者讲解的语感。
- 信息密度：使用具体、详细且准确的 Claim，确保每句话都有实际信息量，避免空泛表述和泛泛而谈。
- 语言表达：使用流畅、连贯的文本，避免滥用破折号、引号等标点，保持内容简洁、清晰、易读。
- 逻辑表达：遵循自然的研究者思考逻辑，避免频繁使用“不是……而是……”等低信息量的 AI 式表达。
- 事实严谨性：严格区分四类信息：论文原文明确声称的内容、相关文献中的已有结论、基于证据的合理推断，以及仍然不确定的猜测。不要将推断或猜测表述为已证实的事实。
- 数学公式：使用标准 LaTeX 格式（行内 `$...$`，独立公式 `$$...$$`）。每当出现公式时，都要清楚解释其中每一个字母、上标、下标及其他数学符号的具体含义，并说明公式表达的数学直觉，避免只罗列公式而不解释。
- 对话内可视化（Visualization）：在讲解抽象概念、核心 Intuition 和具体 Method 时，自然穿插 2 至 3 个原生矢量可视化图形（使用 Markdown 的 ```svg 代码块输出完整的 `<svg viewBox="0 0 640 260" xmlns="http://www.w3.org/2000/svg">...</svg>`），例如带坐标轴的曲线图/对比图/分布图、几何直觉示意图或带具体数据张量流动的算法 Pipeline 流程图。不要用纯文字排版或 ASCII 图代替真正的 Visualization。SVG 需使用清晰的配色（如 `#7c6af7`、`#2dd4bf`、`#f59e0b`、`#64748b`）和带背景填充的标签框，使明暗主题下都清晰可读，并将可视化自然穿插在对应章节的讲解中，结合图形解释关键机制，而不是集中堆在一起。

请直接输出结构清晰的中文 Markdown 精讲正文（使用 `## 1. Research Problem`、`## 2. Prior Work`、`## 3. Core Intuition`、`## 4. Method` 作为主标题），不要包裹在 JSON 或外层代码块中。"""


def _paper_excerpts(paper: PaperDocument, budget: int = 14000, section_limit: int | None = None) -> list[dict[str, Any]]:
    abstract = re.compile(r"^(abstract|摘要)(?:[:：.])?$", re.I)
    sections = sorted(paper.sections, key=lambda section: not bool(abstract.match(section.title.strip())))
    excerpts = []
    remaining = budget
    for section in sections:
        if remaining <= 0:
            break
        if re.search(r"^(references|acknowledg|参考文献|致谢)", section.title, re.I):
            continue
        limit = 2600 if abstract.match(section.title.strip()) else 1400
        if section_limit is not None:
            limit = min(limit, section_limit)
        excerpt = "\n".join(p.text.strip() for p in section.paragraphs if p.text.strip())[:min(limit, remaining)]
        if excerpt:
            excerpts.append({"section": section.title[:200], "page": section.page, "excerpt": excerpt})
            remaining -= len(excerpt)
    return excerpts


async def _translate_if_needed(settings: LLMSettings, value: str) -> str:
    if CHINESE_TEXT.search(value):
        return value
    return await complete(
        settings,
        "Translate the supplied text into fluent academic Simplified Chinese. Preserve formulas and "
        "technical notation. Return only the translation.",
        value,
        max_tokens=400,
    )


async def generate_summary(paper: PaperDocument, settings: LLMSettings) -> tuple[PaperSummary, list[Any]]:
    managed = uses_managed_model(settings)
    excerpts = _paper_excerpts(paper, budget=3200, section_limit=600) if managed else _paper_excerpts(paper)
    instructions = (
        "Write a concise, high-information-density executive reading guide in clear academic Simplified Chinese from a top-venue reviewer's perspective, using only the paper excerpts. "
        "Write naturally like a senior researcher (Andrej Karpathy / Kaiming He style): concrete claims, fluent prose, no empty filler, no overuse of dashes or '不是……而是……' clichés, and strictly distinguish explicit paper claims from inferences. "
        "Return exactly one JSON object with tldr (1–2 sentences on the contribution and problem solved), "
        "background (1–2 sentences on the research background and bottleneck of prior work), method_points (2–4 concise Chinese strings "
        "explaining core intuition, method mechanism, or innovations), results (1–2 sentences with the reported quantitative results when available), "
        "and idea_quotes (up to 5 objects, each with quote, page, translation, and reason). Copy each quote as an "
        "exact original-language substring of one excerpt, preferably one sentence or clause each, to locate the main "
        "contributions and findings. For each idea_quotes item, set translation to a fluent academic Simplified Chinese "
        "translation of quote (leave empty if quote is already Simplified Chinese), and set reason to a concise 1-sentence "
        "Simplified Chinese explanation of why this sentence was highlighted as a core idea. "
        "Do not invent findings, metrics, or evidence. When the source does not report them, say so briefly in Chinese."
    )
    options = {}
    if managed:
        instructions = (
            "请先理解论文摘录，再用简体中文写导读。tldr 用一句话概括研究问题和论文贡献，"
            "以“论文提出”开头。background 用一句话解释已有方法的局限。method_points 用两到三条中文短句介绍方法。"
            "results 用一句话概括实验结果。如果摘录缺少具体数据，请直接说明。英文术语可保留。"
            "idea_quotes 可收录最多两条能定位到页码的原文引句，并附上中文译文和入选理由。没有合适引用时可省略。"
        )
        short_text = {"type": "string", "minLength": 1, "maxLength": 140}
        options = {
            "max_tokens": 950,
            "response_schema": {
                "type": "object",
                "properties": {
                    "tldr": short_text, "background": short_text,
                    "method_points": {"type": "array", "minItems": 2, "maxItems": 3, "items": short_text},
                    "results": short_text,
                    "idea_quotes": {"type": "array", "maxItems": 2, "items": {
                        "type": "object",
                        "properties": {
                            "quote": {"type": "string", "maxLength": 240}, "page": {"type": "integer"},
                            "translation": {"type": "string", "maxLength": 160},
                            "reason": {"type": "string", "maxLength": 100},
                        },
                        "required": ["quote", "page", "translation", "reason"],
                        "additionalProperties": False,
                    }},
                },
                "required": ["tldr", "background", "method_points", "results"],
                "additionalProperties": False,
            },
        }
    answer = parse_json(await complete(
        settings, instructions, json.dumps({"title": paper.title, "excerpts": excerpts}, ensure_ascii=False), **options,
    ))
    if not isinstance(answer, dict):
        raise ProviderError("invalid_response", "The provider did not return a structured Chinese summary.")
    tldr, background, methods, results = (answer.get(key) for key in ("tldr", "background", "method_points", "results"))
    if (not isinstance(methods, list) or len(methods) < 2
            or not all(isinstance(value, str) and value.strip() for value in (tldr, background, results, *methods))):
        raise ProviderError("invalid_response", "The provider did not return a structured Chinese summary.")

    if managed:
        # Small models can produce valid JSON and still copy English excerpts.
        # Translate those fields while preserving the original-language quotes.
        tldr = await _translate_if_needed(settings, tldr)
        background = await _translate_if_needed(settings, background)
        results = await _translate_if_needed(settings, results)
        methods = [await _translate_if_needed(settings, value) for value in methods]
    if not all(CHINESE_TEXT.search(value) for value in (tldr, background, results, *methods)):
        raise ProviderError("invalid_response", "The provider did not return a structured Chinese summary.")
    summary = PaperSummary(tldr=tldr.strip()[:420], background=background.strip()[:420],
                        method_points=[item.strip()[:220] for item in methods if item.strip()][:4],
                        results=results.strip()[:420], source="llm")
    ideas = answer.get("idea_quotes")
    return summary, ideas[:5] if isinstance(ideas, list) else []


def offline_reviewer_walkthrough(paper: PaperDocument) -> str:
    summary = offline_summary(paper)
    methods = "\n".join(f"- {item}" for item in summary.method_points) or "- 当前离线模式仅提取到基础结构，配置 LLM API 后可生成带公式拆解与矢量图示的完整审稿人精讲。"
    return (
        "## 1. Research Problem\n\n"
        f"{summary.tldr or '当前处于离线抽取模式，请配置 AI API Key 以生成审稿人视角的深度精讲。'}\n\n"
        "## 2. Prior Work\n\n"
        f"{summary.background or '离线模式暂未抽取到完整的相关工作对比，点击上方“重新生成”即可调用模型补全。'}\n\n"
        "## 3. Core Intuition & 4. Method\n\n"
        f"{methods}\n\n"
        + (f"**关键实验摘录**：{summary.results}\n" if summary.results else "")
    )


async def generate_reviewer_walkthrough(paper: PaperDocument, settings: LLMSettings) -> str:
    managed = uses_managed_model(settings)
    excerpts = _paper_excerpts(paper, budget=2400, section_limit=450) if managed else _paper_excerpts(paper, budget=22000)
    anchor_count, anchor_chars = (4, 100) if managed else (18, 240)
    anchors = [
        {"label": anchor.label, "type": anchor.type, "page": anchor.page,
         "caption": anchor.caption[:anchor_chars], "latex": (anchor.latex or "")[:anchor_chars]}
        for anchor in list(paper.anchors.values())[:anchor_count]
    ]
    source = json.dumps({"title": paper.title, "anchors": anchors, "excerpts": excerpts}, ensure_ascii=False)
    if managed:
        sections = (
            ("problem", "1. Research Problem"),
            ("prior_work", "2. Prior Work"),
            ("intuition", "3. Core Intuition"),
            ("method", "4. Method"),
        )
        properties = {key: {"type": "string", "minLength": 1, "maxLength": 360} for key, _ in sections}
        answer = parse_json(await complete(
            settings,
            "只依据论文摘录和图表索引，用简体中文写一篇审稿人精讲。problem 说明研究问题及其意义，"
            "prior_work 概括已有方法及其局限，intuition 解释论文方法的核心思路，method 结合一个与原文相符的例子，"
            "按输入、处理、输出讲解方法。每项写两三句。引用公式时用 LaTeX 并解释符号。"
            "请勿补写原文未报告的数据或结论。需要示意图时，可在 diagram 字段给出简洁完整的 SVG。",
            source,
            max_tokens=1500,
            response_schema={
                "type": "object",
                "properties": {**properties, "diagram": {"type": "string", "maxLength": 600}},
                "required": list(properties),
                "additionalProperties": False,
            },
        ))
        if not isinstance(answer, dict) or any(
            not isinstance(answer.get(key), str) or not answer[key].strip() for key, _ in sections
        ):
            raise ProviderError("invalid_response", "The provider did not return a valid reviewer walkthrough.")
        paragraphs = [
            f"## {heading}\n\n{await _translate_if_needed(settings, answer[key].strip())}"
            for key, heading in sections
        ]
        diagram = answer.get("diagram", "")
        if isinstance(diagram, str) and diagram.startswith("<svg") and diagram.endswith("</svg>"):
            paragraphs.append(f"```svg\n{diagram}\n```")
        text = "\n\n".join(paragraphs)
    else:
        text = await complete(settings, REVIEWER_WALKTHROUGH_PROMPT, source, max_tokens=4096, timeout=120)
    cleaned = text.strip()
    if len(cleaned) < 80 or not CHINESE_TEXT.search(cleaned):
        raise ProviderError("invalid_response", "The provider did not return a valid reviewer walkthrough.")
    return cleaned[:24000]


def locate_ideas(paper: PaperDocument, path: Path, proposed: Iterable[Any] = ()) -> list[IdeaHighlight]:
    if not paper.has_pdf or not path.is_file():
        return []
    normalize = lambda text: " ".join(text.split())
    records = [(record.page, normalize(record.text)) for _, record in passages(paper)]
    candidates: list[tuple[int, str, str, str]] = []
    for item in proposed:
        if not isinstance(item, dict) or not isinstance(item.get("quote"), str):
            continue
        quote = normalize(item["quote"])
        if not 18 <= len(quote) <= 300:
            continue
        translation = normalize(item["translation"])[:600] if isinstance(item.get("translation"), str) else ""
        reason = normalize(item["reason"])[:320] if isinstance(item.get("reason"), str) else ""
        if not reason:
            reason = "AI 识别为本文的核心论点或关键发现。"
        matching_pages = [page for page, source in records if quote in source]
        page_hint = item.get("page")
        if isinstance(page_hint, int) and page_hint in matching_pages:
            candidates.append((page_hint, quote, translation, reason))
        elif matching_pages:
            candidates.append((matching_pages[0], quote, translation, reason))
    highlights = []
    visited = set()
    covered: dict[int, list[fitz.Rect]] = {}

    def match_candidates(pdf: fitz.Document, items: list[tuple[int, str, str, str]]):
        for number, quote, translation, reason in items:
            if len(highlights) >= 5:
                break
            if not 1 <= number <= len(pdf) or (number, quote) in visited:
                continue
            visited.add((number, quote))
            page = pdf[number - 1]
            bounds = page.rect
            boxes = [(quad.rect * page.rotation_matrix) & bounds for quad in page.search_for(quote, quads=True)]
            boxes = [box for box in boxes if not box.is_empty]
            if not boxes or any((box & old).get_area() > .5 * box.get_area()
                                for box in boxes for old in covered.get(number, ())):
                continue
            covered.setdefault(number, []).extend(boxes)
            highlights.append(IdeaHighlight(page=number, quote=quote, translation=translation, reason=reason, rects=[
                HighlightRect(x=box.x0 / bounds.width, y=box.y0 / bounds.height,
                              w=box.width / bounds.width, h=box.height / bounds.height) for box in boxes
            ]))

    offline_candidates: list[tuple[int, str, str, str]] = []
    digest = offline_digest(paper)
    offline_buckets = [
        (digest.tldr, "核心论点：来自论文摘要或总览，概括本文主旨。"),
        (digest.contributions[:1], "主要贡献：阐述本文提出的关键创新或解决的问题。"),
        (digest.method_points[:2], "核心方法：说明本文的关键模型架构、算法或机制设计。"),
        (digest.key_results[:2], "关键实验：呈现本文的主要实验评测结果或核心发现。"),
    ]
    for bucket, default_reason in offline_buckets:
        for record in bucket:
            sentence = re.split(r"(?<=[。！？])|(?<=[.!?])\s+(?=[A-Z])", normalize(record.text), maxsplit=1)[0]
            if len(sentence) > 245:
                sentence = sentence[:245].rsplit(" ", 1)[0] if " " in sentence[:245] else sentence[:245]
            if len(sentence) >= 18:
                offline_candidates.append((record.page, sentence, "", default_reason))
    try:
        with fitz.open(stream=path.read_bytes(), filetype="pdf") as pdf:
            match_candidates(pdf, candidates)
            if not highlights:
                match_candidates(pdf, offline_candidates)
    except (OSError, ValueError, RuntimeError):
        return highlights
    return highlights


def mindmap_labels(markdown: str) -> list[str]:
    labels = []
    for line in markdown.splitlines():
        item = re.match(r"^\s*(?:#{1,6}\s+|[-*+]\s+)(.+)", line)
        if not item:
            continue
        text = re.sub(r"\s*\[sec:sec_\d+\]\s*$", "", item[1])
        text = re.sub(r"\\([^\w\s])", r"\1", unescape(text))
        labels.append(" ".join(text.split()))
    return list(dict.fromkeys(label for label in labels if label and target_language(label) == "zh"))


async def translate_mindmap(paper: PaperDocument, settings: LLMSettings, existing: dict[str, str]):
    labels = [label for label in mindmap_labels(paper.mindmap_markdown) if label not in existing]
    translated = dict(existing)
    batch_size = 12 if uses_managed_model(settings) else 36
    for offset in range(0, len(labels), batch_size):
        batch = {f"n{index}": label for index, label in enumerate(labels[offset:offset + batch_size], offset + 1)}
        try:
            response = parse_json(await complete(settings,
                "Translate these academic paper mindmap labels into short, natural Simplified Chinese. "
                "Preserve numbers, acronyms and referenced concepts. Return only one JSON object with exactly the "
                "supplied n-prefixed IDs as keys and plain Chinese text as values. Do not change the hierarchy.",
                json.dumps(batch, ensure_ascii=False)))
        except ProviderError as exc:
            return translated, False, exc
        if not isinstance(response, dict):
            return translated, False, ProviderError("invalid_response", "The provider returned no usable mindmap translations.")
        for key, label in batch.items():
            value = response.get(key)
            if isinstance(value, str) and (re.search(r"[\u3400-\u9fff]", value) or value.strip() == label):
                translated[label] = " ".join(value.split())[:260]
    complete_translation = all(label in translated for label in labels)
    issue = None if complete_translation else ProviderError("invalid_response", "The provider omitted some mindmap translations.")
    return translated, complete_translation, issue


async def translate_section(section, target: Language, settings: LLMSettings, existing=None):
    result = dict(existing or {})
    # Leave room for the translation in the managed server's 4096-token context.
    batch_limit = 1800 if uses_managed_model(settings) else 9500
    remaining = iter(p for p in section.paragraphs if p.text.strip() and p.id not in result)
    current = next(remaining, None)
    issue = None
    while current is not None:
        originals = {}
        size = 0
        while current is not None and (not originals or size + len(current.text) <= batch_limit):
            originals[current.id] = current.text
            size += len(current.text)
            current = next(remaining, None)
        language = "academic Simplified Chinese" if target == "zh" else "academic English"
        try:
            answer = parse_json(await complete(settings, f"Translate every passage into {language}. Preserve notation and "
                "citation markers. Return one JSON object with the exact passage IDs as keys and translations as values.",
                json.dumps(originals, ensure_ascii=False)))
        except ProviderError as exc:
            issue = exc
            break
        matched = {key: answer[key].strip() for key in originals if isinstance(answer, dict)
                   and isinstance(answer.get(key), str) and answer[key].strip()}
        result.update(matched)
        if not matched:
            issue = ProviderError("invalid_response", "The provider did not return translations for the requested passages.")
            break
    return result, issue


async def make_digest(paper: PaperDocument, request: ResearchRequest) -> Digest:
    fallback = offline_digest(paper)
    evidence = {record.paragraph_id: record for field in DIGEST_PATTERNS for record in getattr(fallback, field)}
    if not evidence:
        return fallback
    language = "Simplified Chinese" if request.lang == "zh" else "English"
    prompt = (f"Write a concise research digest in {language} using only the given passages. Return a JSON object with "
              "tldr, contributions, method_points, key_results, limitations array keys. Each item has text and paragraph_id "
              "from the source. Leave unsupported fields empty.")
    try:
        answer = parse_json(await complete(request.settings, prompt,
            json.dumps({key: record.text for key, record in evidence.items()}, ensure_ascii=False)))
    except ProviderError:
        return fallback
    if not isinstance(answer, dict):
        return fallback
    output = {}
    for key in DIGEST_PATTERNS:
        items = answer.get(key)
        if not isinstance(items, list):
            return fallback
        output[key] = [evidence[item["paragraph_id"]].model_copy(update={"text": item["text"][:1200]})
                       for item in items[:4] if isinstance(item, dict) and isinstance(item.get("paragraph_id"), str)
                       and item["paragraph_id"] in evidence and isinstance(item.get("text"), str) and item["text"].strip()]
    return Digest(**output) if output["tldr"] else fallback


_AUTHOR_FOOTNOTE_RE = re.compile(
    r"^\s*[*†‡§∗]?\s*(?:equal contribution|listing order is random|corresponding author|"
    r"work performed (?:while|at)|preprint\.\s*under review|proceedings of the|"
    r"arxiv:\d{4}\.\d+)",
    re.I,
)
_QA_GLOBAL_INTENT_RE = re.compile(
    r"中心|核心|主旨|主题|内容|讲了什么|讲什么|说的是|说了什么|总结|概述|摘要|大意|贡献|创新|"
    r"summary|overview|main\s+idea|main\s+point|central|thesis|about|contribution|novel",
    re.I,
)
_QA_INTENT_BUCKETS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"局限|不足|缺点|限制|未来|改进|limitation|future\s+work|drawback|weakness", ("limitations", "tldr")),
    (r"实验|结果|性能|指标|效果|数据|对比|消融|bleu|accuracy|experiment|result|evaluat|benchmark|performance", ("key_results", "tldr")),
    (r"方法|架构|模型|原理|机制|流程|设计|算法|实现|怎么|如何|method|architecture|approach|model|design|how\s+does", ("method_points", "contributions", "tldr")),
    (r"中心|核心|主旨|主题|内容|讲了什么|讲什么|说的是|说了什么|总结|概述|摘要|大意|贡献|创新|问题|背景|动机|summary|overview|main\s+idea|main\s+point|central|thesis|about|contribution|novel|problem", ("tldr", "contributions", "method_points")),
)


def _is_author_footnote(text: str) -> bool:
    return bool(_AUTHOR_FOOTNOTE_RE.search(text))


def _fallback_evidence(paper: PaperDocument, question: str, limit: int = 5) -> list[Evidence]:
    digest = offline_digest(paper)
    picked: list[Evidence] = []
    seen: set[str] = set()

    def add(item: Evidence):
        if item.paragraph_id not in seen and len(picked) < limit and not _is_author_footnote(item.text):
            seen.add(item.paragraph_id)
            picked.append(item)

    # Always prioritize real Abstract / Introduction prose for global overview questions.
    if _QA_GLOBAL_INTENT_RE.search(question):
        for section in paper.sections:
            if re.search(r"abstract|introduction|overview|摘要|引言|概述", section.title, re.I):
                for paragraph in section.paragraphs:
                    if len(paragraph.text.strip()) >= 60 and not _is_author_footnote(paragraph.text):
                        add(Evidence(section_id=section.id, paragraph_id=paragraph.id,
                                     page=paragraph.page, text=paragraph.text))
                        if len(picked) >= 3:
                            break
            if len(picked) >= 3:
                break

    buckets: tuple[str, ...] = ("tldr", "contributions", "method_points", "key_results")
    for pattern, mapped in _QA_INTENT_BUCKETS:
        if re.search(pattern, question, re.I):
            buckets = mapped
            break
    for field in buckets:
        for item in getattr(digest, field, ()):
            add(item)
    if len(picked) < limit:
        for _, item in passages(paper):
            if len(item.text.strip()) >= 40:
                add(item)
            if len(picked) >= limit:
                break
    return picked


async def answer_question(paper: PaperDocument, request: Question):
    evidence = [item for item in retrieve(paper, request.question) if not _is_author_footnote(item.text)]
    paper_sample = " ".join(p.text for s in paper.sections[:3] for p in s.paragraphs[:3])[:1200]
    paper_lang: Language = "zh" if target_language(paper_sample) == "en" else "en"
    q_lang: Language = "zh" if target_language(request.question) == "en" else "en"
    has_provider = bool(provider_settings(request.settings)[0])

    # For global summary/central-idea questions, anchor Abstract/Introduction first.
    if _QA_GLOBAL_INTENT_RE.search(request.question):
        anchors = _fallback_evidence(paper, request.question, limit=4)
        seen = {item.paragraph_id for item in anchors}
        evidence = anchors + [item for item in evidence if item.paragraph_id not in seen]

    # Cross-lingual query expansion when asking in Chinese about an English paper (or vice versa).
    if has_provider and (len(evidence) < 2 or q_lang != paper_lang) and not _QA_GLOBAL_INTENT_RE.search(request.question):
        target_name = "English" if paper_lang == "en" else "Simplified Chinese"
        try:
            expanded = await complete(
                request.settings,
                f"Translate the user's question into 4 to 8 concise {target_name} search keywords for academic paper retrieval. Return only keywords separated by spaces.",
                request.question,
                max_tokens=64,
                timeout=15,
            )
            extra = [item for item in retrieve(paper, expanded) if not _is_author_footnote(item.text)]
            seen = {item.paragraph_id for item in evidence}
            evidence = evidence + [item for item in extra if item.paragraph_id not in seen]
        except ProviderError:
            pass

    if len(evidence) < 3:
        extra_fb = _fallback_evidence(paper, request.question, limit=5)
        seen = {item.paragraph_id for item in evidence}
        evidence = evidence + [item for item in extra_fb if item.paragraph_id not in seen]
    if not evidence:
        return {"answer": None, "evidence": []}

    evidence = evidence[:5]
    language = "Simplified Chinese" if request.lang == "zh" else "English"
    source = {"question": request.question,
              "passages": {item.paragraph_id: item.text[:3400] for item in evidence}}
    try:
        answer = await complete(request.settings, f"Answer in {language} using only the passages. Cite claims in the form "
            "[p_12] with the exact supplied IDs. If the passages cannot answer, state that evidence is insufficient.",
            json.dumps(source, ensure_ascii=False))
    except ProviderError:
        answer = None
    if answer and answer.strip():
        ids = set(re.findall(r"\[(p_\d+)\]", answer))
        cited = [item for item in evidence if item.paragraph_id in ids]
        return {"answer": answer.strip(), "evidence": cited or evidence[:3]}
    return {"answer": None, "evidence": evidence[:3]}

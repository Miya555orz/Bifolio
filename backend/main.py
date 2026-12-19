import hashlib
from datetime import datetime, timezone
from uuid import uuid4
import zipfile
from typing import Literal

import httpx
import os
import re
import shutil
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from threading import RLock
from urllib.parse import quote

import pymupdf as fitz
from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field, ValidationError
from starlette.staticfiles import StaticFiles

from .demo import make_demo
from .importers import arxiv_id, fetch_arxiv, mineru_output
from .library import infer_metadata
from .library_routes import router as library_router
from .research_routes import router as research_router
from .local_llm import LocalLLM
from .local_llm_routes import router as local_llm_router
from .llm import LLMSettings, make_mindmap, offline_mindmap
from .mineru_adapter import load_mineru
from .models import Annotation, AnnotationDraft, AnnotationFields, HighlightRect, PaperDocument
from .parser import parse_pdf
from .pdf_export import annotated_pdf
from . import research

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("PAPERLENS_DATA_DIR", ROOT / "data")).resolve()
PAPERS = DATA / "papers"
PAPERS.mkdir(parents=True, exist_ok=True)
LOCK = RLock()
DEMO_ID = "paperlens-demo"


def atomic_text(path: Path, contents: str):
    with tempfile.NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False) as temporary:
        tmp_path = Path(temporary.name)
        temporary.write(contents)
    try:
        tmp_path.replace(path)
    finally:
        tmp_path.unlink(missing_ok=True)


def save(folder: Path, paper: PaperDocument):
    atomic_text(folder / "mindmap.md", paper.mindmap_markdown)
    atomic_text(folder / "paper.json", paper.model_dump_json(indent=2))


def read(paper_id: str) -> PaperDocument:
    if not re.fullmatch(r"(?:[0-9a-f]{24}|paperlens-demo)", paper_id):
        raise HTTPException(404, "Paper not found.")
    try:
        return PaperDocument.model_validate_json((PAPERS / paper_id / "paper.json").read_bytes())
    except (FileNotFoundError, ValidationError):
        raise HTTPException(404, "Paper not found.") from None


def install(paper_id: str, stage: Path, paper: PaperDocument):
    paper.mindmap_markdown = offline_mindmap(paper)
    save(stage, paper)
    stage.replace(PAPERS / paper_id)
    return paper


@asynccontextmanager
async def lifespan(_app):
    with LOCK:
        if not (PAPERS / DEMO_ID / "paper.json").is_file():
            with tempfile.TemporaryDirectory(dir=DATA, ignore_cleanup_errors=True) as temporary:
                stage = Path(temporary) / "paper"
                stage.mkdir()
                make_demo(stage / "original.pdf")
                paper = parse_pdf(stage / "original.pdf", DEMO_ID, stage, "paperlens-demo.pdf")
                install(DEMO_ID, stage, paper)
    _app.state.local_llm = local_llm = LocalLLM(DATA)
    try:
        yield
    finally:
        await local_llm.close()


app = FastAPI(title="PaperLens", version="3.2.0", lifespan=lifespan)
app.include_router(library_router)
app.include_router(research_router)
app.include_router(local_llm_router)
app.mount("/static/papers", StaticFiles(directory=PAPERS), name="paper-assets")


@app.get("/api/papers")
def list_papers():
    papers = []
    for folder in PAPERS.iterdir():
        try:
            paper = read(folder.name)
        except HTTPException:
            continue
        papers.append({
            "paper_id": paper.paper_id, "title": paper.title, "source_filename": paper.source_filename,
            "page_count": paper.page_count, "parser_engine": paper.parser_engine,
            "tags": paper.tags, "folder": paper.folder,
            "links": [link.model_dump() for link in paper.links],
            "metadata": infer_metadata(paper).model_dump(),
            "annotation_count": len(paper.annotations),
        })
    return sorted(papers, key=lambda paper: (paper["paper_id"] != DEMO_ID, paper["title"].casefold()))


@app.get("/api/papers/{paper_id}", response_model=PaperDocument)
def get_paper(paper_id: str):
    with LOCK:
        return read(paper_id)


@app.post("/api/papers/upload", response_model=PaperDocument)
def upload_pdf(file: UploadFile = File(...)):
    filename = PurePosixPath((file.filename or "paper.pdf").replace("\\", "/")).name
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(422, "Choose a PDF file.")
    if file.size is not None and file.size > 100 * 1024 * 1024:
        raise HTTPException(413, "The PDF exceeds 100 MB.")
    with tempfile.TemporaryDirectory(dir=DATA, ignore_cleanup_errors=True) as temporary:
        stage = Path(temporary) / "paper"
        stage.mkdir()
        source = stage / "original.pdf"
        digest = hashlib.sha256()
        with source.open("wb") as destination:
            while chunk := file.file.read(1024 * 1024):
                digest.update(chunk)
                destination.write(chunk)
        paper_id = digest.hexdigest()[:24]
        with LOCK:
            if (PAPERS / paper_id / "paper.json").is_file():
                return read(paper_id)
            try:
                paper = parse_pdf(source, paper_id, stage, filename)
            except (ValueError, RuntimeError) as exc:
                raise HTTPException(422, str(exc)) from exc
            return install(paper_id, stage, paper)


@app.post("/api/papers/import/mineru", response_model=PaperDocument)
def import_mineru(files: list[UploadFile] = File(...)):
    if sum(file.size or 0 for file in files) > 200 * 1024 * 1024:
        raise HTTPException(413, "The MinerU folder exceeds 200 MB.")
    with tempfile.TemporaryDirectory(dir=DATA, ignore_cleanup_errors=True) as temporary:
        staging = Path(temporary)
        raw, stage = staging / "raw", staging / "paper"
        raw.mkdir()
        stage.mkdir()
        digest = hashlib.sha256(b"mineru\0")
        for file in sorted(files, key=lambda item: item.filename or ""):
            path = PurePosixPath((file.filename or "").replace("\\", "/"))
            if not path.parts or path.is_absolute() or any(
                part in ("..", ".") or ":" in part or part.endswith((".", " ")) or re.fullmatch(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])", part.split(".")[0].upper())
                for part in path.parts
            ):
                raise HTTPException(422, "A MinerU file has an invalid relative path.")
            output = (raw / Path(*path.parts)).resolve()
            if not output.is_relative_to(raw) or output.exists():
                raise HTTPException(422, "MinerU file paths must be unique and relative to the folder.")
            output.parent.mkdir(parents=True, exist_ok=True)
            digest.update(path.as_posix().encode("utf-8") + b"\0")
            file_digest = hashlib.sha256()
            with output.open("wb") as destination:
                while chunk := file.file.read(1024 * 1024):
                    destination.write(chunk)
                    file_digest.update(chunk)
            digest.update(file_digest.digest())
        lists = sorted(raw.rglob("*content_list.json"), key=lambda path: (len(path.parts), path.name != "content_list.json"))
        if not lists:
            raise HTTPException(422, "The folder does not contain content_list.json.")
        paper_id = digest.hexdigest()[:24]
        with LOCK:
            if (PAPERS / paper_id / "paper.json").is_file():
                return read(paper_id)
            folder = lists[0].parent
            name = folder.name if folder != raw else lists[0].stem.removesuffix("_content_list")
            try:
                paper = load_mineru(folder, paper_id, stage, name)
                originals = list(folder.glob("*.pdf"))
                original = next((path for path in originals if path.stem.removesuffix("_origin") == name), None)
                if original is None and len(originals) == 1:
                    original = originals[0]
                if original:
                    try:
                        with fitz.open(original) as source_pdf:
                            if source_pdf.is_pdf and not source_pdf.needs_pass and len(source_pdf) >= paper.page_count:
                                paper.page_count = len(source_pdf)
                                paper.page_sizes = [(page.rect.width, page.rect.height) for page in source_pdf]
                                shutil.copyfile(original, stage / "original.pdf")
                                paper.has_pdf = True
                    except (ValueError, RuntimeError):
                        pass  # An unreadable optional source does not prevent a MinerU import.
            except (ValueError, TypeError, RuntimeError, OSError) as exc:
                raise HTTPException(422, f"Invalid MinerU export. {exc}") from exc
            return install(paper_id, stage, paper)


class ArxivImport(BaseModel):
    identifier: str = Field(min_length=1, max_length=250)


@app.post("/api/papers/import/arxiv", response_model=PaperDocument)
def import_arxiv(body: ArxivImport):
    try:
        identifier = arxiv_id(body.identifier)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        contents = fetch_arxiv(identifier)
    except OverflowError as exc:
        raise HTTPException(413, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "arXiv did not return a PDF.") from exc
    paper_id = hashlib.sha256(contents).hexdigest()[:24]
    with LOCK, tempfile.TemporaryDirectory(dir=DATA, ignore_cleanup_errors=True) as temporary:
        if (PAPERS / paper_id / "paper.json").is_file():
            return read(paper_id)
        stage = Path(temporary) / "paper"
        stage.mkdir()
        filename = identifier.replace("/", "-") + ".pdf"
        try:
            paper = parse_pdf(contents, paper_id, stage, filename)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(422, "arXiv returned an unreadable PDF.") from exc
        (stage / "original.pdf").write_bytes(contents)
        return install(paper_id, stage, paper)


class PrecisionRequest(BaseModel):
    mode: Literal["cloud", "local"] = "local"
    token: str = Field(default="", max_length=1500)


@app.post("/api/papers/{paper_id}/precision", response_model=PaperDocument)
def precision_parse(paper_id: str, body: PrecisionRequest):
    paper = read(paper_id)
    if paper.parser_engine == "mineru":
        return paper
    if not paper.has_pdf:
        raise HTTPException(422, "An original PDF is required.")
    folder = PAPERS / paper_id
    with tempfile.TemporaryDirectory(dir=DATA, ignore_cleanup_errors=True) as temporary:
        stage = Path(temporary)
        try:
            original = folder / "original.pdf"
            raw = mineru_output(original, stage / "raw", body.mode, body.token.strip() or os.environ.get("MINERU_API_TOKEN", ""))
            parsed = load_mineru(raw, paper_id, stage, paper.source_filename)
        except (ValueError, KeyError, IndexError, TypeError, RuntimeError, OSError, httpx.HTTPError, zipfile.BadZipFile) as exc:
            detail = str(exc) if type(exc) is ValueError else "MinerU did not produce a usable result."
            raise HTTPException(422, detail) from exc
        with LOCK:
            current = read(paper_id)
            if current.parser_engine == "mineru":
                return current
            target = folder / "assets" / "precision"
            target.mkdir(parents=True, exist_ok=True)
            for path in (stage / "assets").iterdir():
                path.replace(target / path.name)
            for anchor in parsed.anchors.values():
                if anchor.image_url:
                    anchor.image_url = anchor.image_url.replace("/assets/", "/assets/precision/")
            parsed.notes = current.notes
            parsed.annotations = current.annotations
            parsed.ai_summary = current.ai_summary
            parsed.has_pdf = True
            parsed.page_count = current.page_count
            parsed.page_sizes = current.page_sizes
            parsed.mindmap_markdown = offline_mindmap(parsed)
            save(folder, parsed)
            return parsed


class Notes(BaseModel):
    notes: str = Field(max_length=300_000)


@app.post("/api/papers/{paper_id}/notes", response_model=Notes)
def save_notes(paper_id: str, body: Notes):
    with LOCK:
        paper = read(paper_id)
        paper.notes = body.notes
        atomic_text(PAPERS / paper_id / "paper.json", paper.model_dump_json(indent=2))
    return body


@app.post("/api/papers/{paper_id}/mindmap", response_model=PaperDocument)
async def regenerate_mindmap(paper_id: str, settings: LLMSettings | None = None):
    paper = read(paper_id)
    markdown, source = await make_mindmap(paper, settings or LLMSettings())
    with LOCK:
        paper = read(paper_id)
        if paper.mindmap_markdown != markdown:
            paper.mindmap_zh = {}
            paper.mindmap_zh_complete = False
        paper.mindmap_markdown = markdown
        paper.mindmap_source = source
        save(PAPERS / paper_id, paper)
    return paper


@app.get("/api/papers/{paper_id}/pdf")
def raw_pdf(paper_id: str):
    paper = read(paper_id)
    source = PAPERS / paper_id / "original.pdf"
    if not paper.has_pdf or not source.is_file():
        raise HTTPException(404, "Original PDF unavailable.")
    return FileResponse(source, media_type="application/pdf")


@app.get("/api/papers/{paper_id}/page/{page_number}")
def original_page(paper_id: str, page_number: int):
    with LOCK:
        paper = read(paper_id)
        if not paper.has_pdf or not 1 <= page_number <= paper.page_count:
            raise HTTPException(404, "Original PDF page unavailable.")
        folder = PAPERS / paper_id
        pages = folder / "pages-180"
        pages.mkdir(exist_ok=True)
        image = pages / f"{page_number}.png"
        if not image.is_file():
            with fitz.open(folder / "original.pdf") as pdf:
                pdf[page_number - 1].get_pixmap(dpi=180, alpha=False).save(image)
    return FileResponse(image, media_type="image/png")


@app.get("/api/papers/{paper_id}/export", response_class=PlainTextResponse)
def export_notes(paper_id: str, request: Request, origin: str = Query(default="", max_length=500)):
    paper = read(paper_id)
    base = origin.rstrip("/") if re.fullmatch(r"https?://(?:localhost|127\.0\.0\.1)(?::\d+)?", origin) else str(request.base_url).rstrip("/")
    tree = re.sub(r"\s*\[sec:sec_\d+\]", "", paper.mindmap_markdown.strip())
    tree = "\n".join("#" + line if line.startswith("#") else line for line in tree.splitlines()[1:]).strip()
    summary = next((section for section in paper.sections if section.title.lower().strip() in ("abstract", "摘要")), None)
    takeaways = "\n".join(f"- {p.text}" for p in summary.paragraphs[:3]) if summary else ""
    entries = []
    for anchor in paper.anchors.values():
        display = f"[{anchor.label}]({base}{anchor.image_url})" if anchor.image_url else anchor.label
        entries.append(f"- {display} · p. {anchor.page} — {anchor.caption.replace(chr(10), ' ')}")
    references = "\n".join(entries)
    exported = (
        f"# {paper.title}\n\n{summary_markdown(paper)}## Logic map\n\n{tree}\n\n## Key takeaways\n\n"
        f"{takeaways or 'See the research problem and results in the logic map.'}\n\n"
        f"## Figure, table, and equation references\n\n{references or 'No crops available.'}\n\n"
        f"## Reading notes\n\n{paper.notes or '_No notes yet._'}{annotations_markdown(paper.annotations)}\n"
    )
    safe = export_filename(paper.title)
    return PlainTextResponse(exported, media_type="text/markdown", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(safe + '.md', safe='')}"
    })


def summary_markdown(paper: PaperDocument) -> str:
    summary = paper.ai_summary
    if not summary:
        return ""
    title = "AI 中文导读摘要" if summary.source == "llm" else "离线导读摘录"
    points = "\n".join("- " + point for point in summary.method_points)
    fields = [("核心结论", summary.tldr), ("背景痛点", summary.background),
              ("核心方法", points), ("实验结论", summary.results)]
    sections = "\n\n".join(f"### {label}\n\n{content}" for label, content in fields if content)
    return f"## {title}\n\n{sections}\n\n"


def require_annotation_text(annotation: AnnotationDraft):
    if annotation.kind == "area" and not annotation.rects:
        raise HTTPException(422, "An area highlight requires a rectangle.")
    if not annotation.rects and not any(value.strip() for value in (annotation.quote, annotation.translation, annotation.comment)):
        raise HTTPException(422, "Enter a quote, translation, or comment.")


def find_annotation(paper: PaperDocument, ann_id: str) -> Annotation:
    for annotation in paper.annotations:
        if annotation.id == ann_id:
            return annotation
    raise HTTPException(404, "Annotation not found.")


@app.post("/api/papers/{paper_id}/annotations", response_model=Annotation, status_code=201)
def create_annotation(paper_id: str, body: AnnotationDraft):
    with LOCK:
        paper = read(paper_id)
        if body.page > paper.page_count:
            raise HTTPException(422, "Annotation page is outside the paper.")
        require_annotation_text(body)
        if body.kind == "text" and not body.rects and body.quote.strip() and paper.has_pdf:
            source = PAPERS / paper_id / "original.pdf"
            if source.is_file():
                try:
                    with fitz.open(stream=source.read_bytes(), filetype="pdf") as pdf:
                        if body.page <= len(pdf):
                            page = pdf[body.page - 1]
                            for match in page.search_for(" ".join(body.quote.split()), quads=True)[:300]:
                                box = (match.rect * page.rotation_matrix) & page.rect
                                if not box.is_empty:
                                    body.rects.append(HighlightRect(x=box.x0 / page.rect.width, y=box.y0 / page.rect.height,
                                        w=box.width / page.rect.width, h=box.height / page.rect.height))
                except (OSError, RuntimeError, ValueError):
                    # A reflow note can still be saved if the original page is unavailable.
                    pass
        annotation = Annotation(**body.model_dump(), id=uuid4().hex[:16],
                                created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        paper.annotations.append(annotation)
        atomic_text(PAPERS / paper_id / "paper.json", paper.model_dump_json(indent=2))
    return annotation


@app.patch("/api/papers/{paper_id}/annotations/{ann_id}", response_model=Annotation)
def update_annotation(paper_id: str, ann_id: str, body: AnnotationFields):
    with LOCK:
        paper = read(paper_id)
        original = find_annotation(paper, ann_id)
        annotation = original.model_copy(update=body.model_dump(exclude_unset=True))
        require_annotation_text(annotation)
        paper.annotations[paper.annotations.index(original)] = annotation
        atomic_text(PAPERS / paper_id / "paper.json", paper.model_dump_json(indent=2))
    return annotation


@app.delete("/api/papers/{paper_id}/annotations/{ann_id}", status_code=204)
def delete_annotation(paper_id: str, ann_id: str):
    with LOCK:
        paper = read(paper_id)
        paper.annotations.remove(find_annotation(paper, ann_id))
        atomic_text(PAPERS / paper_id / "paper.json", paper.model_dump_json(indent=2))
    return Response(status_code=204)


@app.post("/api/papers/{paper_id}/annotations/{ann_id}/translate", response_model=Annotation)
async def translate_annotation(paper_id: str, ann_id: str, request: research.ResearchRequest | None = None):
    request = request or research.ResearchRequest()
    with LOCK:
        source = find_annotation(read(paper_id), ann_id)
    if not source.quote.strip():
        raise HTTPException(422, "Enter an original quote first." if request.lang == "en" else "请先填写原文。")
    if not research.provider_settings(request.settings)[0]:
        raise HTTPException(422, "Configure an API key in AI Settings." if request.lang == "en" else "请在 AI 设置中配置 API 密钥。")
    try:
        translated = await research.complete(request.settings,
            "Translate the English passage into concise academic Simplified Chinese. Preserve notation and citations. Return only the translation.",
            source.quote)
    except research.ProviderError as exc:
        raise HTTPException(502, exc.details()) from exc
    if not translated or not translated.strip() or len(translated.strip()) > 4000:
        raise HTTPException(502, "The provider did not return a usable translation." if request.lang == "en" else "翻译服务未返回可用的译文。")
    with LOCK:
        paper = read(paper_id)
        annotation = find_annotation(paper, ann_id)
        if annotation.quote != source.quote or annotation.translation != source.translation:
            raise HTTPException(409, "The annotation changed. Translate again." if request.lang == "en" else "批注已更改，请重新翻译。")
        annotation.translation = translated.strip()
        atomic_text(PAPERS / paper_id / "paper.json", paper.model_dump_json(indent=2))
    return annotation


def export_filename(title: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title)[:100].strip(". ") or "paper"


@app.get("/api/papers/{paper_id}/export/pdf")
def export_original_pdf(paper_id: str):
    with LOCK:
        paper = read(paper_id)
        source = PAPERS / paper_id / "original.pdf"
        if not paper.has_pdf or not source.is_file():
            raise HTTPException(422, "Original PDF unavailable.")
        try:
            content = annotated_pdf(source.read_bytes(), paper)
        except (OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(422, "The original PDF could not be exported.") from exc
    filename = quote(export_filename(paper.title) + "_annotated.pdf", safe="")
    return Response(content, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{filename}"
    })


def annotations_markdown(annotations: list[Annotation]) -> str:
    if not annotations:
        return ""
    cards = []
    for annotation in annotations:
        label = "Area highlight" if annotation.kind == "area" else annotation.tag.title()
        card = [f"### {label} · p. {annotation.page}"]
        if annotation.quote.strip():
            card.append("\n".join("> " + line for line in annotation.quote.splitlines()))
        if annotation.translation.strip():
            card.append("**中文翻译**\n\n" + annotation.translation)
        if annotation.comment.strip():
            card.append("**批注**\n\n" + annotation.comment)
        cards.append("\n\n".join(card))
    return "\n\n## Annotations & Translations\n\n" + "\n\n".join(cards)


FRONTEND_DIST = ROOT / "frontend" / "dist"


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa(full_path: str):
    if full_path.startswith(("api/", "static/")) or not (FRONTEND_DIST / "index.html").is_file():
        raise HTTPException(404, "Not found.")
    candidate = (FRONTEND_DIST / full_path).resolve()
    if full_path and candidate.is_file() and candidate.is_relative_to(FRONTEND_DIST.resolve()):
        return FileResponse(candidate)
    return FileResponse(FRONTEND_DIST / "index.html")

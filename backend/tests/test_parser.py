import asyncio
import json
import re

import httpx
import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from backend.llm import LLMSettings, make_mindmap, offline_mindmap
from backend.mineru_adapter import load_mineru
from backend.parser import parse_pdf


def make_fixture(path):
    with fitz.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.insert_text((55, 54), "Synthetic Two-Column Study", fontsize=25, fontname="hebo")
        for point, heading in (((50, 100), "1 Introduction"), ((313, 100), "2 Method")):
            page.insert_text(point, heading, fontsize=13, fontname="hebo")
        page.insert_text((50, 130), "Left column first. See Fig. 1 and Table 1.", fontsize=10)
        page.insert_text((50, 151), "Left column second. Figs. 1 and 2 are related.", fontsize=10)
        page.insert_text((313, 130), "Right column first. See Equation 1.", fontsize=10)
        page.insert_text((313, 151), "Right column second. Eq. (1) and Fig. 9.", fontsize=10)
        page.draw_rect(fitz.Rect(60, 190, 270, 260), fill=(.15, .6, .4))
        page.draw_rect(fitz.Rect(320, 190, 530, 260), fill=(.4, .5, .7))
        page.insert_text((50, 282), "Figure 1. First visual.")
        page.insert_text((313, 282), "Fig. 2: Second visual.")
        page.insert_text((50, 387), "Table 1. Recorded values.")
        page.draw_rect(fitz.Rect(50, 400, 275, 466), fill=(.9, .9, .9))
        page.draw_line((50, 433), (275, 433))
        page.insert_text((72, 421), "Model")
        page.insert_text((195, 421), "Accuracy")
        page.insert_text((72, 451), "Baseline")
        page.insert_text((195, 451), "0.93")
        page.insert_text((354, 395), "y = mx + b")
        page.insert_text((550, 395), "(1)")
        pdf.save(path)


def make_multipage_edge_fixture(path):
    """Multi-page PDF testing de-hyphenation, prose starting with 'Figure 1 shows', footer page numbers, and Roman tables."""
    with fitz.open() as pdf:
        p1 = pdf.new_page(width=600, height=800)
        p1.insert_text((60, 60), "Edge-Case Multi-Page Benchmark", fontsize=22, fontname="hebo")
        p1.insert_text((60, 110), "Abstract", fontsize=13, fontname="hebo")
        p1.insert_text((60, 132), "This paper evaluates hyphen-\nated words across lines cleanly.", fontsize=10)
        p1.insert_text((60, 175), "1 Introduction", fontsize=13, fontname="hebo")
        p1.insert_text((60, 198), "Figure 1 shows that prose starting with a reference is NOT hidden as a caption.", fontsize=10)
        p1.insert_text((60, 222), "See also Table III and Eqs. (1) and (2) for details.", fontsize=10)
        p1.draw_rect(fitz.Rect(70, 260, 520, 360), fill=(.2, .45, .75))
        p1.insert_text((70, 382), "Figure 1. Full-width architecture diagram.", fontsize=10)
        p1.insert_text((295, 760), "1", fontsize=9)  # Footer page number should be stripped

        p2 = pdf.new_page(width=600, height=800)
        p2.insert_text((60, 70), "2 Experiments", fontsize=13, fontname="hebo")
        p2.insert_text((60, 100), "Table III. Summary metrics across datasets.", fontsize=10)
        p2.draw_rect(fitz.Rect(60, 112, 520, 180), fill=(.92, .92, .92))
        p2.insert_text((80, 136), "Method        Latency(ms)        F1", fontsize=10)
        p2.insert_text((80, 162), "Ours          12.4               94.2", fontsize=10)
        p2.insert_text((180, 240), "L = alpha * L_ce + beta * L_reg", fontsize=10)
        p2.insert_text((530, 240), "(1)", fontsize=10)
        p2.insert_text((180, 290), "z = softmax(QK^T / sqrt(d))", fontsize=10)
        p2.insert_text((530, 290), "(2)", fontsize=10)
        p2.insert_text((60, 360), "3 Limitations", fontsize=13, fontname="hebo")
        p2.insert_text((60, 384), "Scanned PDFs require OCR before parsing.", fontsize=10)
        p2.insert_text((295, 760), "2", fontsize=9)
        pdf.save(path)


def test_two_column_parser(tmp_path):
    pdf = tmp_path / "test.pdf"
    make_fixture(pdf)
    paper = parse_pdf(pdf, "fixture", tmp_path)
    assert paper.title == "Synthetic Two-Column Study"
    assert [section.title for section in paper.sections] == ["1 Introduction", "2 Method"]
    assert [p.text.split(".")[0] for section in paper.sections for p in section.paragraphs] == [
        "Left column first", "Left column second", "Right column first", "Right column second",
    ]
    assert set(paper.anchors) == {"fig:1", "fig:2", "table:1", "eq:1"}
    for anchor in paper.anchors.values():
        image = fitz.Pixmap(str(tmp_path / "assets" / anchor.image_url.split("/")[-1]))
        assert image.xres == 200
        assert image.width > 100 and image.height > 35
        assert len(set(image.samples)) > 2
    assert paper.stats.model_dump() == dict(figures=2, tables=1, equations=1, total_mentions=6,
                                            linked_mentions=5, link_coverage_pct=83.3)
    refs = paper.sections[0].paragraphs[1].references
    assert refs[0].text == "Figs. 1 and 2" and refs[0].anchor_ids == ["fig:1", "fig:2"]


def test_multipage_dehyphenation_prose_disambiguation_and_roman_tables(tmp_path):
    pdf = tmp_path / "multi.pdf"
    make_multipage_edge_fixture(pdf)
    paper = parse_pdf(pdf, "multi123", tmp_path)
    assert paper.page_count == 2
    all_text = "\n".join(p.text for s in paper.sections for p in s.paragraphs)
    # Hyphenated word across line break is cleanly rejoined
    assert "hyphenated words" in all_text
    # Prose beginning with "Figure 1 shows" is preserved in body text, not mistakenly hidden as caption
    assert "Figure 1 shows that prose" in all_text
    # Footer page numbers stripped
    assert not any(p.text.strip() in ("1", "2") for s in paper.sections for p in s.paragraphs)
    # Full-width figure, Roman Table III, and both equations extracted & 100% linked
    assert {"fig:1", "table:iii", "eq:1", "eq:2"}.issubset(set(paper.anchors))
    assert paper.anchors["table:iii"].label == "Table III"
    assert paper.stats.link_coverage_pct == 100.0
    # Offline mindmap covers Problem / Experiments / Limitations with valid section tags
    md = offline_mindmap(paper)
    assert "## Research Problem" in md and "## Key Experiments & Results" in md and "## Limitations" in md
    assert "[sec:sec_" in md


def test_mineru_chinese_links_and_assets(tmp_path):
    raw = tmp_path / "export"
    (raw / "images").mkdir(parents=True)
    pdf_path = tmp_path / "fixture.pdf"
    make_fixture(pdf_path)
    with fitz.open(pdf_path) as doc:
        doc[0].get_pixmap(clip=fitz.Rect(60, 190, 270, 260)).save(raw / "images" / "chart.png")
    entries = [
        {"type": "text", "text_level": 1, "text": "中文论文", "page_idx": 0},
        {"type": "text", "text_level": 1, "text": "摘要", "page_idx": 0},
        {"type": "text", "text": "详见图1和表2。", "page_idx": 0},
        {"type": "image", "img_caption": ["图1：实验示意"], "img_path": "images/chart.png", "page_idx": 1},
        {"type": "image", "img_caption": ["图2：路径外"], "img_path": "../outside.png", "page_idx": 1},
    ]
    (raw / "content_list.json").write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    paper = load_mineru(raw, "fixture", tmp_path / "out")
    assert paper.title == "中文论文"
    assert paper.page_count == 2
    assert list(paper.anchors) == ["fig:1"]
    assert paper.stats.total_mentions == 2 and paper.stats.linked_mentions == 1
    assert paper.sections[0].paragraphs[0].references[0].anchor_ids == ["fig:1"]


def test_api_cache_notes_export_and_pages(tmp_path, monkeypatch):
    from backend import main
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    monkeypatch.setenv("LLM_API_KEY", "")
    main.PAPERS.mkdir()
    source = tmp_path / "sample.pdf"
    make_fixture(source)
    with TestClient(main.app) as client:
        upload = client.post("/api/papers/upload", files={"file": ("sample.pdf", source.read_bytes(), "application/pdf")})
        assert upload.status_code == 200, upload.text
        paper = upload.json()
        route = f"/api/papers/{paper['paper_id']}"
        cached = client.post("/api/papers/upload", files={"file": ("renamed.pdf", source.read_bytes(), "application/pdf")})
        assert cached.json()["paper_id"] == paper["paper_id"]
        assert len(client.get("/api/papers").json()) == 2
        assert client.post(route + "/notes", json={"notes": "我的笔记"}).json() == {"notes": "我的笔记"}
        assert client.post(route + "/mindmap", json={}).json()["mindmap_source"] == "offline"
        assert client.get(route).json()["notes"] == "我的笔记"
        export = client.get(route + "/export")
        assert "我的笔记" in export.text and "[Figure 1]" in export.text
        # Untrusted external origin must NOT be injected into exported markdown links
        evil_export = client.get(route + "/export?origin=https://evil.example")
        assert "https://evil.example" not in evil_export.text
        assert client.get(route + "/page/1").content.startswith(b"\x89PNG")
        assert client.get(route + "/page/2").status_code == 404


def test_mineru_folder_upload_with_original(tmp_path, monkeypatch):
    from backend import main
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()
    source = tmp_path / "original.pdf"
    make_fixture(source)
    with fitz.open(source) as doc:
        raster = doc[0].get_pixmap(clip=fitz.Rect(60, 190, 270, 260)).tobytes("png")
    content = json.dumps([
        {"type": "text", "text_level": 1, "text": "MinerU Fixture", "page_idx": 0},
        {"type": "text", "text_level": 1, "text": "Introduction", "page_idx": 0},
        {"type": "text", "text": "The results appear in Table II.", "page_idx": 0},
        {"type": "table", "table_caption": ["Table II. Results"], "img_path": "images/data.png", "page_idx": 0},
    ])
    with TestClient(main.app) as client:
        imported = client.post("/api/papers/import/mineru", files=[
            ("files", ("sample/content_list.json", content, "application/json")),
            ("files", ("sample/images/data.png", raster, "image/png")),
            ("files", ("sample/sample_origin.pdf", source.read_bytes(), "application/pdf")),
        ])
        assert imported.status_code == 200, imported.text
        document = imported.json()
        assert document["has_pdf"] and document["stats"]["linked_mentions"] == 1
        assert document["anchors"]["table:ii"]["label"] == "Table II"
        assert client.get(f"/api/papers/{document['paper_id']}/page/1").status_code == 200


def test_security_and_invalid_inputs(tmp_path, monkeypatch):
    from backend import main
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()

    # Create encrypted PDF
    enc_pdf = tmp_path / "locked.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((50, 50), "Secret content")
        doc.save(enc_pdf, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="1234", owner_pw="5678")

    # Create blank image-only PDF (no extractable text)
    blank_pdf = tmp_path / "blank.pdf"
    with fitz.open() as doc:
        doc.new_page()
        doc.save(blank_pdf)

    with TestClient(main.app) as client:
        # 1. Non-PDF file rejected
        assert client.post("/api/papers/upload", files={"file": ("notes.txt", b"hello", "text/plain")}).status_code == 422
        # 2. Corrupted PDF rejected
        assert client.post("/api/papers/upload", files={"file": ("bad.pdf", b"not-a-pdf", "application/pdf")}).status_code == 422
        # 3. Password-protected PDF rejected
        assert client.post("/api/papers/upload", files={"file": ("locked.pdf", enc_pdf.read_bytes(), "application/pdf")}).status_code == 422
        # 4. Empty textless PDF rejected with helpful message
        r_blank = client.post("/api/papers/upload", files={"file": ("blank.pdf", blank_pdf.read_bytes(), "application/pdf")})
        assert r_blank.status_code == 422 and "MinerU" in r_blank.text
        # 5. Path traversal / invalid paper_id rejected
        assert client.get("/api/papers/..%2F..%2Fetc").status_code == 404
        assert client.get("/api/papers/invalid-id-!@#").status_code == 404
        # 6. MinerU path traversal & missing content_list.json rejected
        assert client.post("/api/papers/import/mineru", files=[
            ("files", ("../escape/content_list.json", b"[]", "application/json")),
        ]).status_code == 422
        assert client.post("/api/papers/import/mineru", files=[
            ("files", ("sample/CON.json", b"[]", "application/json")),
        ]).status_code == 422
        assert client.post("/api/papers/import/mineru", files=[
            ("files", ("sample/readme.txt", b"no json here", "text/plain")),
        ]).status_code == 422
        # 7. Oversized notes rejected by Pydantic validation
        assert client.post("/api/papers/paperlens-demo/notes", json={"notes": "x" * 300_005}).status_code == 422


def test_llm_mindmap_valid_and_fallback(tmp_path, monkeypatch):
    pdf = tmp_path / "test.pdf"
    make_fixture(pdf)
    paper = parse_pdf(pdf, "fixture", tmp_path)

    valid_md = """```markdown
# Synthetic Two-Column Study
## 1. Research Problem
- Evaluates two-column parsing [sec:sec_1]
## 2. Motivation & Gap
- Avoids broken section reading order [sec:sec_1]
## 3. Core Method
- Crops figures and links references [sec:sec_2]
- Bogus section tag should be stripped [sec:sec_999]
## 4. Key Experiments & Results
- Verified reference coverage [sec:sec_2]
## 5. Limitations
- Requires selectable text unless using MinerU
```"""

    class FakeResponse:
        def __init__(self, payload, status=200):
            self._payload = payload
            self.status_code = status

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=None, response=None)

        def json(self):
            return self._payload

    class FakeClient:
        reply = None

        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return self.reply

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    cfg = LLMSettings(base_url="https://api.example.com/v1", api_key="sk-test", model="test-model")

    # 1. Valid LLM markdown succeeds, keeps valid sec_1/sec_2, strips invalid sec_999
    FakeClient.reply = FakeResponse({"choices": [{"message": {"content": valid_md}}]})
    md, src = asyncio.run(make_mindmap(paper, cfg))
    assert src == "llm"
    assert "[sec:sec_1]" in md and "[sec:sec_2]" in md
    assert "[sec:sec_999]" not in md

    # 2. Malformed LLM output (missing required headings) falls back cleanly to offline
    FakeClient.reply = FakeResponse({"choices": [{"message": {"content": "# Wrong\n## Random Heading\n- hi"}}]})
    md2, src2 = asyncio.run(make_mindmap(paper, cfg))
    assert src2 == "offline" and "## Research Problem" in md2

    # 3. HTTP 500 error falls back cleanly to offline without raising
    FakeClient.reply = FakeResponse({}, status=500)
    md3, src3 = asyncio.run(make_mindmap(paper, cfg))
    assert src3 == "offline" and "## Core Method" in md3


def test_justified_chinese_cover_baseline_and_native_table(tmp_path):
    pdf = tmp_path / "cover.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        def chinese(x, y, value, size=13):
            page.insert_text((x, y), value, fontname="china-s", fontsize=size)
        chinese(90, 74, "学术文献精读测试", 24)
        chinese(109, 166, "学")
        chinese(143, 166, "院")
        chinese(235, 166, "人工智能学院")
        chinese(109, 205, "专")
        chinese(143, 205, "业")
        chinese(235, 205, "人工智能")
        chinese(109, 244, "课程名称")
        chinese(235, 244, "Python 程序设计")
        for y in [298, 334, 370]:
            page.draw_line((108, y), (380, y))
        for x in [108, 220, 380]:
            page.draw_line((x, 298), (x, 370))
        chinese(122, 320, "项目")
        chinese(237, 320, "结果")
        chinese(122, 356, "精度")
        page.insert_text((237, 356), "0.94", fontsize=13)
        doc.save(pdf)
    paper = parse_pdf(pdf, "cover", tmp_path)
    paragraphs = [p for section in paper.sections for p in section.paragraphs]
    assert "学院：人工智能学院" in [p.text for p in paragraphs]
    assert "专业：人工智能" in [p.text for p in paragraphs]
    assert any(p.text.startswith("课程名称：Python") and p.text.endswith("程序设计") for p in paragraphs)
    assert not set("学院专业") & {p.text for p in paragraphs}
    assert [p.table_rows for p in paragraphs if p.table_rows] == [[["项目", "结果"], ["精度", "0.94"]]]
    assert "精度" not in [p.text for p in paragraphs]


def test_arxiv_normalization_rejects_untrusted_destinations(tmp_path, monkeypatch):
    from backend import main

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()
    path = tmp_path / "source.pdf"
    make_fixture(path)
    fetched = []

    def fetch(identifier):
        fetched.append(identifier)
        return path.read_bytes()

    monkeypatch.setattr(main, "fetch_arxiv", fetch)
    with TestClient(main.app) as client:
        invalid = [
            "http://127.0.0.1:8000/abs/1706.03762",
            "https://arxiv.org@127.0.0.1/abs/1706.03762",
            "https://arxiv.org.evil.example/abs/1706.03762",
            "https://arxiv.org/abs/../../1706.03762",
            "https://arxiv.org/abs/1706.03762?redirect=evil",
            "https://arxiv.org:9000/pdf/1706.03762",
            "2419.12345",
        ]
        for value in invalid:
            assert client.post("/api/papers/import/arxiv", json={"identifier": value}).status_code == 422
        assert fetched == []
        result = client.post("/api/papers/import/arxiv", json={"identifier": "https://arxiv.org/abs/1706.03762v2"})
        assert result.status_code == 200, result.text
        assert fetched == ["1706.03762v2"]
        repeat = client.post("/api/papers/import/arxiv", json={"identifier": "1706.03762v2"})
        assert repeat.json()["paper_id"] == result.json()["paper_id"]


def test_cjk_bm25_digest_and_translation_cache(tmp_path, monkeypatch):
    from backend import main, research
    from backend.models import PaperBuilder, PaperDocument

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    main.PAPERS.mkdir()
    builder = PaperBuilder("多模态模型研究")
    builder.heading("摘要", 1)
    builder.paragraph("本文提出一种用于多模态文献检索的框架，支持跨语言查询。", 1)
    builder.heading("方法", 2)
    builder.paragraph("候选段落使用关键词和中文双字进行检索，随后计算得分。", 2)
    builder.heading("实验结果", 3)
    builder.paragraph("消融实验比较了中文双字检索和逐字检索对召回率的影响。", 3)
    builder.heading("局限性", 4)
    builder.paragraph("局限性包括小规模语料和低资源语言覆盖不足。", 4)
    identifier = "b" * 24
    paper = PaperDocument(paper_id=identifier, title=builder.title, source_filename="paper.pdf",
                          page_count=4, parser_engine="pymupdf", sections=builder.sections, anchors={})
    folder = main.PAPERS / identifier
    folder.mkdir()
    main.save(folder, paper)
    assert research.retrieve(paper, "消融实验召回率")[0].paragraph_id == "p_3"
    assert research.retrieve(paper, "恐龙化石") == []
    # English token retrieval remains available alongside CJK bigrams.
    paper.sections[2].paragraphs[0].text += " Ablation recall."
    assert research.retrieve(paper, "What was ablation recall?")[0].page == 3

    route = "/api/papers/" + identifier
    with TestClient(main.app) as client:
        result = client.post(route + "/qa", json={"question": "消融实验召回率"}).json()
        assert result["answer"] is None and result["evidence"][0]["paragraph_id"] == "p_3"
        digest = client.post(route + "/digest", json={}).json()
        assert digest["tldr"][0]["paragraph_id"] == "p_1"
        assert digest["limitations"][0]["section_id"] == "sec_4"
        assert "zh:offline:v2" in client.get(route).json()["digests"]
        calls = []

        async def translate(settings, instructions, source):
            calls.append(instructions)
            return json.dumps({"p_2": "The candidate passages are scored using Chinese bigrams."})

        monkeypatch.setattr(research, "complete", translate)
        translated = client.post(route + "/translate", json={"section_id": "sec_2"}).json()
        assert translated["available"] and translated["target"] == "en" and translated["paragraphs"]["p_2"]
        assert client.post(route + "/translate", json={"section_id": "sec_2"}).json() == translated
        assert len(calls) == 1


def test_annotation_crud_and_translation(tmp_path, monkeypatch):
    from backend import main, research

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    main.PAPERS.mkdir()
    translated = "本文使用时序对齐来约束视觉表征。"
    calls = []

    async def complete(settings, instructions, source):
        calls.append((settings.model, instructions, source))
        return translated

    monkeypatch.setattr(research, "complete", complete)
    base = "/api/papers/paperlens-demo"
    with TestClient(main.app) as client:
        assert client.get(base).json()["annotations"] == []
        assert client.post(base + "/annotations", json={"page": 1000, "comment": "out of range"}).status_code == 422
        made = client.post(base + "/annotations", json={
            "page": 1, "quote": "Temporal alignment", "section_id": "sec_1", "paragraph_id": "p_1",
            "tag": "method", "color": "sky", "comment": "实验笔记",
        })
        assert made.status_code == 201, made.text
        item = made.json()
        assert len(item["id"]) == 16 and item["created_at"].endswith("+00:00")
        route = base + "/annotations/" + item["id"]
        changed = client.patch(route, json={"comment": "待复现", "color": "rose"})
        assert changed.status_code == 200 and changed.json()["quote"] == "Temporal alignment"
        assert changed.json()["tag"] == "method" and changed.json()["color"] == "rose"
        missing = client.post(route + "/translate", json={"lang": "zh"})
        assert missing.status_code == 422 and "API 密钥" in missing.json()["detail"] and not calls
        result = client.post(route + "/translate", json={"settings": {"api_key": "test-key", "model": "test-model"}})
        assert result.status_code == 200 and result.json()["translation"] == translated
        assert "Simplified Chinese" in calls[0][1] and calls[0][2] == "Temporal alignment"
        parsed = client.get(base).json()["annotations"]
        assert parsed == [result.json()]
        export = client.get(base + "/export")
        assert "## Annotations & Translations" in export.text
        assert "### Method · p. 1" in export.text and "> Temporal alignment" in export.text
        assert "待复现" in export.text and translated in export.text

        def mineru_output(source, destination, mode, token):
            destination.mkdir()
            (destination / "content_list.json").write_text(json.dumps([
                {"type": "text", "text_level": 1, "text": "Precision reparse", "page_idx": 0},
                {"type": "text", "text": "Temporal alignment", "page_idx": 0},
            ]), encoding="utf-8")
            return destination

        monkeypatch.setattr(main, "mineru_output", mineru_output)
        assert client.post(base + "/notes", json={"notes": "已有笔记"}).status_code == 200
        upgraded = client.post(base + "/precision", json={"mode": "local"})
        assert upgraded.status_code == 200
        assert upgraded.json()["parser_engine"] == "mineru"
        assert upgraded.json()["annotations"] == parsed and upgraded.json()["notes"] == "已有笔记"
        assert client.delete(route).status_code == 204
        assert client.patch(route, json={"comment": "deleted"}).status_code == 404
        assert client.get(base).json()["annotations"] == []


def test_annotated_original_native_marks_and_paginated_chinese(tmp_path, monkeypatch):
    from backend import main

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()
    pdf = tmp_path / "fixture.pdf"
    make_fixture(pdf)
    original = pdf.read_bytes()
    with TestClient(main.app) as client:
        upload = client.post("/api/papers/upload", files={"file": ("section.pdf", original, "application/pdf")})
        assert upload.status_code == 200
        paper_id = upload.json()["paper_id"]
        root = f"/api/papers/{paper_id}"
        for annotation in [
            {"page": 1, "quote": "Left column first.", "translation": "左栏第一段。", "comment": "中文批注", "color": "emerald"},
            {"page": 1, "quote": "OCR result without a match", "comment": "手动批注", "color": "rose"},
            {"page": 1, "comment": "第二条页边说明", "color": "sky"},
        ]:
            assert client.post(root + "/annotations", json=annotation).status_code == 201
        long_notes = "记录算法、模型结构与实验条件。\n" * 95 + "附录最后一行。"
        assert client.post(root + "/notes", json={"notes": long_notes}).status_code == 200
        response = client.get(root + "/export/pdf")
        assert response.status_code == 200, response.text if response.status_code != 200 else ""
        assert response.content.startswith(b"%PDF-") and response.headers["content-type"] == "application/pdf"
        assert "filename*=UTF-8''" in response.headers["content-disposition"]
        assert "_annotated.pdf" in response.headers["content-disposition"]
        with fitz.open(stream=response.content, filetype="pdf") as exported:
            assert len(exported) >= 4
            first = exported[0]
            marks = list(first.annots())
            assert sorted(mark.type[1] for mark in marks) == ["Highlight", "Text", "Text"]
            assert "【中文翻译】" in marks[0].info["content"] and "左栏第一段" in marks[0].info["content"]
            assert not marks[1].rect.intersects(marks[2].rect)
            appendix = "\n".join(page.get_text() for page in exported if page.number > 0)
            for text in ("精读批注与笔记汇总", "左栏第一段", "中文批注", "手动批注", "附录最后一行"):
                assert text in appendix
        assert (main.PAPERS / paper_id / "original.pdf").read_bytes() == original
        mineru = client.post("/api/papers/import/mineru", files=[("files", ("folder/content_list.json", json.dumps([
            {"type": "text", "text_level": 1, "text": "OCR Evidence", "page_idx": 0},
            {"type": "text", "text": "An OCR result without an original PDF.", "page_idx": 0},
        ]), "application/json"))])
        assert mineru.status_code == 200
        assert client.get(f"/api/papers/{mineru.json()['paper_id']}/export/pdf").status_code == 422


def test_provider_connection_and_partial_translation(tmp_path, monkeypatch):
    import httpx
    from backend import main, provider, research

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    main.PAPERS.mkdir()
    requests = []
    original_client = httpx.AsyncClient

    def send(request):
        payload = json.loads(request.content)
        requests.append((str(request.url), payload))
        if request.headers["Authorization"] == "Bearer invalid":
            return httpx.Response(401, json={"error": {"message": "Invalid API key: invalid"}})
        if request.headers["Authorization"] == "Bearer timeout":
            raise httpx.ReadTimeout("timeout", request=request)
        if payload.get("max_tokens") == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        ids = list(json.loads(payload["messages"][-1]["content"]))
        translated = json.dumps({ids[0]: "部分段落翻译。"}, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Result: " + translated + "\nEnd."}}]})

    monkeypatch.setattr(provider.httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(send), **kwargs))
    settings = {"base_url": "https://provider.example/v1/chat/completions/", "api_key": "test", "model": "mock"}
    with TestClient(main.app) as client:
        route = "/api/papers/llm/test"
        success = client.post(route, json=settings).json()
        assert success["ok"] and success["model"] == "mock" and success["latency_ms"] >= 0
        assert requests[-1][0] == "https://provider.example/v1/chat/completions"
        assert requests[-1][1]["max_tokens"] == 1
        failure = client.post(route, json={**settings, "api_key": "invalid"}).json()
        assert failure["status"] == 401 and "[redacted]" in failure["error"]
        assert client.post(route, json={**settings, "api_key": "timeout"}).json()["reason"] == "timeout"
        assert client.post(route, json={}).json()["reason"] == "missing_api_key"
        paper = "/api/papers/paperlens-demo"
        section = next(s for s in client.get(paper).json()["sections"] if len(s["paragraphs"]) > 1)
        issued = {"section_id": section["id"], "settings": settings}
        first = client.post(paper + "/translate", json=issued).json()
        assert first["available"] and first["missing"] and len(first["paragraphs"]) == 1
        again = client.post(paper + "/translate", json=issued).json()
        assert len(again["paragraphs"]) == 2
        assert set(first["paragraphs"]).issubset(again["paragraphs"])
    assert research.parse_json("prose {malformed} then {\"a\": 5} after") == {"a": 5}


def test_pdf_bytes_and_coordinate_annotations(tmp_path, monkeypatch):
    from backend import main

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()
    root = "/api/papers/paperlens-demo"
    with TestClient(main.app) as client:
        response = client.get(root + "/pdf")
        assert response.headers["content-type"] == "application/pdf" and response.content.startswith(b"%PDF-")
        assert client.get(root + "/pdf", headers={"Range": "bytes=0-4"}).content == b"%PDF-"
        malformed = {"x": .9, "y": .1, "w": .2, "h": .08}
        assert client.post(root + "/annotations", json={"page": 1, "kind": "area", "rects": [malformed]}).status_code == 422
        rect = {"x": .2, "y": .3, "w": .1, "h": .02}
        assert client.post(root + "/annotations", json={
            "page": 1, "kind": "text", "quote": "Renderer selection", "rects": [rect]
        }).json()["rects"] == [rect]
        area = {"x": .5, "y": .5, "w": .15, "h": .1}
        result = client.post(root + "/annotations", json={"page": 1, "kind": "area", "rects": [area]})
        assert result.status_code == 201 and result.json()["kind"] == "area"
        updated = client.patch(root + "/annotations/" + result.json()["id"], json={"comment": "检查图中符号。"})
        assert updated.json()["rects"] == [area]
        with fitz.open(stream=client.get(root + "/export/pdf").content, filetype="pdf") as pdf:
            assert len(pdf) > 2
            page = pdf[0]
            assert [annotation.type[1] for annotation in page.annots()] == ["Highlight", "Square"]


def test_reading_guide_cache_pdf_locations_and_exports(tmp_path, monkeypatch):
    from backend import main, research

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    calls = []
    quote = "A single image admits many plausible interpretations of the same scene."
    tldr = "该研究利用相机运动对齐相邻帧，改善场景几何估计。"

    async def complete(settings, instructions, source):
        calls.append(settings.api_key)
        assert "Simplified Chinese" in instructions
        assert "Abstract" in source and "Method" in source
        if settings.api_key == "failing-provider":
            raise research.ProviderError("connection", "Could not connect.")
        return json.dumps({
            "tldr": tldr, "background": "单帧深度线索存在歧义。",
            "method_points": ["共享编码器生成特征。", "在相邻帧之间计算一致性。"],
            "results": "随着视角增加，特征一致性改善。",
            "idea_quotes": [
                {
                    "quote": quote,
                    "page": 1,
                    "translation": "单张图像对同一场景存在多种合理解释。",
                    "reason": "点明了单目几何估计的核心歧义问题，是本文引入多帧运动信息的出发点。",
                },
                {"quote": "Not a sentence from the paper.", "page": 1, "translation": "无关句", "reason": "无关原因"},
            ],
        })

    def mineru_output(source, destination, mode, token):
        destination.mkdir()
        (destination / "content_list.json").write_text(json.dumps([
            {"type": "text", "text_level": 1, "text": "Precision reparse", "page_idx": 0},
            {"type": "text", "text": quote, "page_idx": 0},
        ]), encoding="utf-8")
        return destination

    monkeypatch.setattr(research, "complete", complete)
    monkeypatch.setattr(main, "mineru_output", mineru_output)
    with TestClient(main.app) as client:
        base = "/api/papers/paperlens-demo"
        assert client.get("/api/papers/ai/status").json() == {"available": False}
        assert client.get(base).json()["ai_summary"] is None
        offline = client.post(base + "/summary", json={}).json()
        assert offline["source"] == "offline" and offline["reason"] == "missing_api_key"
        assert not offline["available"] and offline["idea_highlights"] and not calls
        assert all(item["reason"] for item in offline["idea_highlights"])

        request = {"settings": {"api_key": "local-provider"}}
        result = client.post(base + "/summary", json=request).json()
        assert result["available"] and result["source"] == "llm" and result["tldr"] == tldr
        highlight = result["idea_highlights"][0]
        assert highlight["page"] == 1 and highlight["quote"] == quote
        assert highlight["translation"] == "单张图像对同一场景存在多种合理解释。"
        assert "歧义" in highlight["reason"]
        assert len(highlight["rects"]) > 1
        assert all(0 <= rect["x"] < rect["x"] + rect["w"] <= 1 for rect in highlight["rects"])
        assert all(mark["quote"] != "Not a sentence from the paper." for mark in result["idea_highlights"])
        assert client.post(base + "/summary", json={}).json() == result
        assert calls == ["local-provider"]

        failed = client.post(base + "/summary", json={
            "settings": {"api_key": "failing-provider"}, "force": True,
        }).json()
        assert failed["reason"] == "connection" and failed["tldr"] == tldr
        assert client.post(base + "/summary", json={**request, "force": True}).json() == result
        assert calls == ["local-provider", "failing-provider", "local-provider"]

        saved = client.get(base).json()["ai_summary"]
        assert saved["idea_highlights"] == result["idea_highlights"]
        assert client.post(base + "/notes", json={"notes": "读者笔记"}).status_code == 200
        upgraded = client.post(base + "/precision", json={"mode": "local"})
        assert upgraded.status_code == 200, upgraded.text
        assert upgraded.json()["ai_summary"] == saved
        markdown = client.get(base + "/export").text
        assert "## AI 中文导读摘要" in markdown and tldr in markdown and "读者笔记" in markdown
        with fitz.open(stream=client.get(base + "/export/pdf").content, filetype="pdf") as pdf:
            appendix = "".join(page.get_text() for page in pdf if page.number >= upgraded.json()["page_count"])
            assert "核心结论" in appendix and tldr in appendix and "读者笔记" in appendix
            assert not list(pdf[0].annots())


def test_bilingual_mindmap_keeps_original_links_and_caches_labels(tmp_path, monkeypatch):
    from backend import main, research

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()
    monkeypatch.setenv("LLM_API_KEY", "server-key")
    calls = []

    async def complete(settings, instructions, source):
        assert research.provider_settings(settings)[0] == "server-key"
        labels = json.loads(source)
        assert not any("[sec:" in label for label in labels.values())
        calls.append(labels)
        return json.dumps({key: "中文节点 " + value for key, value in labels.items()})

    monkeypatch.setattr(research, "complete", complete)
    with TestClient(main.app) as client:
        base = "/api/papers/paperlens-demo"
        assert client.get("/api/papers/ai/status").json() == {"available": True}
        original = client.get(base).json()["mindmap_markdown"]
        assert "[sec:sec_" in original
        result = client.post(base + "/mindmap/bilingual", json={}).json()
        assert result["complete"] and result["translations"]["Learning to See Through Motion"].startswith("中文")
        cached = client.get(base).json()
        assert cached["mindmap_markdown"] == original
        assert cached["mindmap_zh"] == result["translations"]
        count = len(calls)
        assert count > 0
        assert client.post(base + "/mindmap/bilingual", json={}).json() == result and len(calls) == count


def test_layout_preserving_bilingual_pdf_translation_and_export(tmp_path, monkeypatch):
    from backend import main, research

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    calls = []

    async def complete(settings, instructions, source):
        calls.append(instructions)
        blocks = json.loads(source)
        if "Japanese" in instructions:
            return json.dumps({key: f"日本語訳：{key}" for key in blocks}, ensure_ascii=False)
        return json.dumps({key: f"中文译文段落：{key}" for key in blocks}, ensure_ascii=False)

    monkeypatch.setattr(research, "complete", complete)
    with TestClient(main.app) as client:
        base = "/api/papers/paperlens-demo"
        assert client.get(base + "/pdf/translate/status?lang=../etc").status_code == 422
        status = client.get(base + "/pdf/translate/status?lang=zh").json()
        assert status["lang"] == "zh" and status["cached_pages"] == [] and len(status["languages"]) >= 5

        missing = client.post(base + "/pdf/translate/page", json={"page": 1, "lang": "zh"}).json()
        assert not missing["ok"] and missing["reason"] == "missing_api_key"

        req = {"page": 1, "lang": "zh", "settings": {"api_key": "sk-test"}}
        translated = client.post(base + "/pdf/translate/page", json=req).json()
        assert translated["ok"] and not translated["cached"] and len(calls) == 1
        # Second call hits disk cache without calling LLM again.
        cached = client.post(base + "/pdf/translate/page", json=req).json()
        assert cached["ok"] and cached["cached"] and len(calls) == 1

        page_pdf = client.get(base + "/pdf/translated/zh/1")
        assert page_pdf.status_code == 200 and page_pdf.content.startswith(b"%PDF-")
        with fitz.open(stream=page_pdf.content, filetype="pdf") as doc:
            assert len(doc) == 1 and "中文译文段落" in doc[0].get_text()

        ja = client.post(base + "/pdf/translate/page", json={"page": 1, "lang": "ja", "settings": {"api_key": "sk-test"}}).json()
        assert ja["ok"] and ja["lang"] == "ja"
        with fitz.open(stream=client.get(base + "/pdf/translated/ja/1").content, filetype="pdf") as doc:
            assert "日本語訳" in doc[0].get_text()

        merged = client.get(base + "/export/translated-pdf?lang=zh")
        assert merged.status_code == 200 and merged.content.startswith(b"%PDF-")
        with fitz.open(stream=merged.content, filetype="pdf") as doc:
            assert len(doc) == status["page_count"] and "中文译文段落" in doc[0].get_text()


def test_library_tags_and_cross_paper_semantic_search(tmp_path, monkeypatch):
    from backend import main, research
    from backend.models import PaperBuilder, PaperDocument

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    b1 = PaperBuilder("Edge MoE Real-Time Scheduling")
    b1.heading("Method", 1)
    b1.paragraph("We schedule sparse MoE experts on Jetson Orin Nano under strict deadline guarantees.", 1)
    p1 = PaperDocument(paper_id="a" * 24, title=b1.title, source_filename="edge_moe.pdf",
                       page_count=1, parser_engine="pymupdf", sections=b1.sections, anchors={})
    (main.PAPERS / p1.paper_id).mkdir()
    main.save(main.PAPERS / p1.paper_id, p1)

    with TestClient(main.app) as client:
        upd = client.patch(f"/api/papers/{p1.paper_id}/library", json={"tags": ["MoE", "Real-Time", "moe"]})
        assert upd.status_code == 200 and upd.json()["tags"] == ["MoE", "Real-Time"]

        listing = client.get("/api/papers").json()
        entry = next(item for item in listing if item["paper_id"] == p1.paper_id)
        assert entry["tags"] == ["MoE", "Real-Time"]

        offline = client.post("/api/papers/search", json={"query": "Jetson Orin deadline", "tags": ["MoE"]}).json()
        assert offline["mode"] == "offline" and offline["searched_papers"] == 1
        assert offline["hits"][0]["paper_id"] == p1.paper_id

        async def fake_complete(settings, instructions, source, max_tokens=1600):
            if "keywords" in instructions:
                return json.dumps({"keywords": ["MoE", "Jetson", "deadline", "scheduling"]})
            payload = json.loads(source)
            first_id = payload["passages"][0]["id"]
            return json.dumps({
                "answer": "该论文提出在 Jetson Orin Nano 上带截止期保障地调度稀疏 MoE 专家。",
                "ranked": [{"id": first_id, "reason": "直接讨论了边缘端 MoE 实时调度方法。"}],
            }, ensure_ascii=False)

        monkeypatch.setattr(research, "complete", fake_complete)
        sem = client.post("/api/papers/search", json={
            "query": "如何在边缘设备上做 MoE 实时调度",
            "settings": {"api_key": "sk-test"},
        }).json()
        assert sem["mode"] == "semantic" and "Jetson" in (sem["answer"] or "")
        assert sem["hits"][0]["paper_id"] == p1.paper_id and "调度" in sem["hits"][0]["reason"]


def test_bibtex_export_import_and_zotero_bidirectional_sync(tmp_path, monkeypatch):
    from backend import main

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()

    with TestClient(main.app) as client:
        bib_input = """
        @inproceedings{demo2025motion,
          title = {Learning to See Through Motion},
          author = {Alice Smith and Bob Chen},
          year = {2025},
          booktitle = {CVPR},
          doi = {10.1109/CVPR.2025.0001},
          keywords = {Vision, Motion}
        }
        """
        imported = client.post("/api/papers/import/bibtex", json={"bibtex": bib_input})
        assert imported.status_code == 200 and imported.json()["updated"] == 1

        single_bib = client.get("/api/papers/paperlens-demo/export/bibtex")
        assert single_bib.status_code == 200
        assert "@inproceedings{demo2025motion," in single_bib.text
        assert "Alice Smith and Bob Chen" in single_bib.text
        assert "Vision, Motion" in single_bib.text

        lib_bib = client.get("/api/papers/export/bibtex?tag=Vision")
        assert lib_bib.status_code == 200 and "Learning to See Through Motion" in lib_bib.text

        # Mock Zotero Web API v3 for bidirectional pull + push
        patched_urls = []
        posted_payloads = []

        class FakeZoteroResponse:
            def __init__(self, payload, status=200, headers=None):
                self._payload = payload
                self.status_code = status
                self.headers = headers or {}

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise httpx.HTTPStatusError("err", request=None, response=None)

            def json(self):
                return self._payload

        class FakeZoteroClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def get(self, url, **kwargs):
                return FakeZoteroResponse([
                    {
                        "key": "ZKEY0001", "version": 7,
                        "data": {
                            "itemType": "conferencePaper",
                            "title": "Learning to See Through Motion",
                            "DOI": "10.1109/CVPR.2025.0001",
                            "tags": [{"tag": "FromZotero"}],
                            "creators": [{"firstName": "Alice", "lastName": "Smith"}],
                            "date": "2025",
                        },
                    },
                    {
                        "key": "ZNOTE01", "version": 8,
                        "data": {"itemType": "note", "parentItem": "ZKEY0001", "note": "<p>Zotero key insight</p>"},
                    },
                    {
                        "key": "ZKEY0002", "version": 9,
                        "data": {"itemType": "preprint", "title": "Attention Is All You Need", "extra": "arXiv: 1706.03762"},
                    },
                ])

            async def patch(self, url, json=None, headers=None):
                patched_urls.append((url, json))
                return FakeZoteroResponse({}, status=204, headers={"Last-Modified-Version": "10"})

            async def post(self, url, json=None, headers=None):
                posted_payloads.append((url, json))
                return FakeZoteroResponse({"successful": {"0": {"key": "ZNEW01", "version": 11}}}, status=200)

        monkeypatch.setattr(httpx, "AsyncClient", FakeZoteroClient)
        client.post("/api/papers/paperlens-demo/notes", json={"notes": "Local takeaway"})
        synced = client.post("/api/papers/zotero/sync", json={
            "user_id": "123456", "api_key": "zotero-secret", "direction": "both",
        })
        assert synced.status_code == 200, synced.text
        data = synced.json()
        assert data["ok"] and data["pulled"] == 1 and data["pushed"] == 1
        assert data["remote_arxiv_candidates"][0]["arxiv_id"] == "1706.03762"
        paper = client.get("/api/papers/paperlens-demo").json()
        assert "FromZotero" in paper["tags"] and "Zotero key insight" in paper["notes"]
        assert paper["metadata"]["zotero_key"] == "ZKEY0001"
        assert patched_urls and posted_payloads


def test_two_column_equation_table_protection_and_dual_bilingual_export(tmp_path, monkeypatch):
    from backend import main, pdf_translate, research

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()

    # Build a synthetic IEEE-style two-column PDF with a display equation and a three-line booktabs table.
    pdf_path = tmp_path / "two_col_stress.pdf"
    with fitz.open() as doc:
        page = doc.new_page(width=595, height=842)
        page.insert_text((110, 62), "Real-Time Sparse MoE Inference on Edge GPUs", fontsize=15, fontname="hebo")
        # Left column prose
        page.insert_textbox(
            fitz.Rect(48, 100, 285, 220),
            "We introduce a deterministic scheduler for sparse Mixture-of-Experts layers that bounds tail latency under unified memory pressure.",
            fontsize=10,
        )
        # Display equation in left column (must be protected!)
        page.insert_text((56, 245), "Attention(Q, K, V) = softmax(QK/sqrt(d)) (1)", fontsize=10)
        # Right column prose
        page.insert_textbox(
            fitz.Rect(310, 100, 545, 220),
            "Experiments on Jetson Orin Nano demonstrate that expert prefetching reduces frame deadline misses by forty percent across workloads.",
            fontsize=10,
        )
        # Three-line booktabs table spanning right column (caption above top rule, data inside rules)
        page.insert_text((310, 265), "Table 1: Latency comparison across scheduling baselines.", fontsize=9.5)
        page.draw_line((310, 275), (545, 275), width=1.2)
        page.insert_text((315, 290), "Method           P99(ms)   Miss%", fontsize=9)
        page.draw_line((310, 296), (545, 296), width=0.6)
        page.insert_text((315, 312), "FIFO-Static       42.8     18.4%", fontsize=9)
        page.insert_text((315, 326), "RT-MoE (Ours)     19.2      0.3%", fontsize=9)
        page.draw_line((310, 334), (545, 334), width=1.2)
        doc.save(pdf_path)

    with fitz.open(stream=pdf_path.read_bytes(), filetype="pdf") as doc:
        blocks = pdf_translate.extract_page_blocks(doc[0])
    extracted_texts = [b.text for b in blocks]
    assert any("deterministic scheduler" in t for t in extracted_texts)
    assert any("Jetson Orin Nano" in t for t in extracted_texts)
    assert any("Table 1:" in t for t in extracted_texts)
    # Display equation and three-line table body MUST be protected from overwrite!
    assert all("softmax(" not in t for t in extracted_texts)
    assert all("FIFO-Static" not in t and "RT-MoE (Ours)" not in t for t in extracted_texts)
    # Verify two-column blocks never bleed across the column gutter (x=297)
    for b in blocks:
        if "deterministic scheduler" in b.text:
            assert b.rect.x1 <= 292
        if "Jetson Orin Nano" in b.text:
            assert b.rect.x0 >= 305

    async def fake_complete(settings, instructions, source):
        payload = json.loads(source)
        return json.dumps({k: f"中文双栏译文（{k}）：边缘端实时稀疏专家调度方法。" for k in payload}, ensure_ascii=False)

    monkeypatch.setattr(research, "complete", fake_complete)
    with TestClient(main.app) as client:
        with pdf_path.open("rb") as fh:
            uploaded = client.post("/api/papers/upload", files={"file": ("two_col_stress.pdf", fh, "application/pdf")}).json()
        pid = uploaded["paper_id"]
        # Add a native highlight annotation on page 1
        client.post(f"/api/papers/{pid}/annotations", json={
            "page": 1, "kind": "text", "quote": "deterministic scheduler", "translation": "确定性调度器",
            "comment": "核心创新点", "tag": "key", "color": "amber",
            "rects": [{"x": 0.1, "y": 0.12, "w": 0.3, "h": 0.03}],
        })
        tr = client.post(f"/api/papers/{pid}/pdf/translate/page", json={
            "page": 1, "lang": "zh", "settings": {"api_key": "sk-test"},
        }).json()
        assert tr["ok"]

        # 1. Dual side-by-side 2-up bilingual PDF export with native annotations + appendix
        dual_resp = client.get(f"/api/papers/{pid}/export/translated-pdf?lang=zh&layout=dual&annotations=true")
        assert dual_resp.status_code == 200 and dual_resp.content.startswith(b"%PDF-")
        with fitz.open(stream=dual_resp.content, filetype="pdf") as dual_pdf:
            assert len(dual_pdf) >= 2  # Page 1 dual sheet + appendix page
            sheet = dual_pdf[0]
            assert sheet.rect.width > sheet.rect.height * 1.2
            sheet_text = sheet.get_text()
            assert "deterministic scheduler" in sheet_text  # Left original intact
            assert "中文双栏译文" in sheet_text  # Right translated intact
            assert "Attention(Q, K, V)" in sheet_text and "FIFO-Static" in sheet_text  # Protected equation & table intact
            assert [a.type[1] for a in sheet.annots()] == ["Highlight"]
            assert "核心创新点" in dual_pdf[1].get_text()

        # 2. Single-column translated PDF export with native annotations + appendix
        single_resp = client.get(f"/api/papers/{pid}/export/translated-pdf?lang=zh&layout=single&annotations=true")
        assert single_resp.status_code == 200
        with fitz.open(stream=single_resp.content, filetype="pdf") as single_pdf:
            assert len(single_pdf) >= 2
            assert [a.type[1] for a in single_pdf[0].annots()] == ["Highlight"]
            assert "中文双栏译文" in single_pdf[0].get_text()


def test_vault_folders_and_directed_paper_graph(tmp_path, monkeypatch):
    from backend import main
    from backend.models import PaperBuilder, PaperDocument

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()

    b1 = PaperBuilder("Attention Is All You Need")
    b1.heading("Abstract", 1)
    b1.paragraph("We propose the Transformer architecture based solely on attention.", 1)
    p1 = PaperDocument(paper_id="1" * 24, title=b1.title, source_filename="1706.03762.pdf",
                       page_count=1, parser_engine="pymupdf", sections=b1.sections, anchors={})

    b2 = PaperBuilder("Real-Time Sparse Transformer Scheduling")
    b2.heading("Intro", 1)
    b2.paragraph("Building on Attention Is All You Need (1706.03762), we bound tail latency.", 1)
    p2 = PaperDocument(paper_id="2" * 24, title=b2.title, source_filename="rt_transformer.pdf",
                       page_count=1, parser_engine="pymupdf", sections=b2.sections, anchors={},
                       notes="Compared against [[Learning to See Through Motion]] in experiments.")

    for p in (p1, p2):
        (main.PAPERS / p.paper_id).mkdir()
        main.save(main.PAPERS / p.paper_id, p)

    with TestClient(main.app) as client:
        moved = client.patch(f"/api/papers/{p2.paper_id}/library", json={"folder": "Systems/Scheduling"})
        assert moved.status_code == 200 and moved.json()["folder"] == "Systems/Scheduling"

        linked = client.post(f"/api/papers/{p2.paper_id}/links", json={"target_id": p1.paper_id, "label": "改进自"})
        assert linked.status_code == 200 and linked.json()["links"][0]["label"] == "改进自"

        graph = client.get("/api/papers/graph").json()
        assert "Systems/Scheduling" in graph["folders"]
        edges = {(e["source"], e["target"]): e for e in graph["edges"]}
        # Manual directed link takes priority over auto-citation
        assert edges[(p2.paper_id, p1.paper_id)]["kind"] == "manual"
        assert edges[(p2.paper_id, p1.paper_id)]["label"] == "改进自"
        # Obsidian [[wikilink]] in notes automatically creates a directed edge
        assert edges[(p2.paper_id, "paperlens-demo")]["kind"] == "wikilink"

        removed = client.delete(f"/api/papers/{p2.paper_id}/links/{p1.paper_id}")
        assert removed.status_code == 200 and removed.json()["links"] == []
        # After removing manual link, auto-detected citation edge remains!
        graph2 = client.get("/api/papers/graph").json()
        edges2 = {(e["source"], e["target"]): e for e in graph2["edges"]}
        assert edges2[(p2.paper_id, p1.paper_id)]["kind"] == "citation"


def test_reviewer_walkthrough_generation_and_cache(tmp_path, monkeypatch):
    from backend import main, research

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()

    captured_prompts = []

    async def fake_complete(settings, instructions, source, *, max_tokens=None, timeout=None):
        captured_prompts.append((instructions, max_tokens, timeout))
        return (
            "## 1. Research Problem\n\n论文原文声称需要解决长文档跨页查阅图表导致的注意力中断问题。\n\n"
            "## 2. Prior Work\n\n传统 PDF 阅读器缺少结构化锚点。\n\n"
            "## 3. Core Intuition\n\n核心直觉是把图表引用绑定到固定侧栏。\n\n"
            "```svg\n<svg viewBox=\"0 0 320 120\" xmlns=\"http://www.w3.org/2000/svg\">"
            "<rect x=\"10\" y=\"20\" width=\"100\" height=\"40\" fill=\"#7c6af7\"/></svg>\n```\n\n"
            "## 4. Method\n\n以 $x_i$ 表示第 $i$ 个段落，通过公式 $$s = \\sum_i w_i x_i$$ 完成评分。"
        )

    monkeypatch.setattr(research, "complete", fake_complete)
    with TestClient(main.app) as client:
        # Offline fallback when no API key is configured
        offline = client.post("/api/papers/paperlens-demo/walkthrough", json={}).json()
        assert offline["source"] == "offline" and "Research Problem" in offline["walkthrough"]

        # LLM generation uses the reviewer walkthrough prompt and caches into ai_summary.reviewer_walkthrough
        res = client.post("/api/papers/paperlens-demo/walkthrough", json={"settings": {"api_key": "sk-test"}})
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["available"] and data["source"] == "llm"
        assert "```svg" in data["walkthrough"] and "Research Problem" in data["walkthrough"]
        assert len(captured_prompts) == 1
        assert "Andrej Karpathy" in captured_prompts[0][0] and "Kaiming He" in captured_prompts[0][0]
        assert captured_prompts[0][1] == 4096 and captured_prompts[0][2] == 120

        # Second call hits disk cache without re-invoking LLM
        res2 = client.post("/api/papers/paperlens-demo/walkthrough", json={"settings": {"api_key": "sk-test"}}).json()
        assert res2["walkthrough"] == data["walkthrough"] and len(captured_prompts) == 1
        stored = client.get("/api/papers/paperlens-demo").json()
        assert stored["ai_summary"]["reviewer_walkthrough"] == data["walkthrough"]


def test_pdf_translation_normalizes_compatibility_ideographs_and_private_glyphs():
    from backend.parser import extract_blocks
    from backend.pdf_translate import extract_page_blocks, render_translated_page_pdf

    # Supply a synthetic ToUnicode map so extraction exposes the artifacts on
    # every OS, without relying on which subset fonts happen to be installed.
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 85), "XY are glyphs inside this document.", fontsize=14)
        cmap = doc.get_new_xref()
        doc.update_object(cmap, "<<>>")
        doc.update_stream(cmap, b"""begincmap
1 begincodespacerange
<00> <FF>
endcodespacerange
2 beginbfchar
<58> <F918>
<59> <E321>
endbfchar
endcmap""")
        doc.xref_set_key(page.get_fonts()[0][0], "ToUnicode", f"{cmap} 0 R")
        assert "\uf918\ue321" in page.get_text()
        assert extract_blocks(page)[0].text == "落 are glyphs inside this document."
        blocks = extract_page_blocks(page)
        assert blocks[0].text == "落 are glyphs inside this document."
        original = doc.tobytes()

    translated = render_translated_page_pdf(
        original, 1, blocks, {blocks[0].id: "\uf918\ue321入模型并检查文本。"}, "zh",
    )
    with fitz.open(stream=translated, filetype="pdf") as doc:
        text = doc[0].get_text()
        assert "落入模型并检查文本" in text
        assert not re.search(r"[\uf900-\ufaff\ue000-\uf8ff]", text)
        assert "are glyphs" not in text


def test_local_llm_provider_without_key_and_status(tmp_path, monkeypatch):
    from backend import main, provider
    from backend.llm import LLMSettings
    from backend import local_llm

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    monkeypatch.setattr(local_llm.shutil, "which", lambda _: None)
    main.PAPERS.mkdir()
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    (model_dir / "local.gguf").touch()
    (model_dir / "partial.gguf.part").touch()
    assert (provider.provider_settings(LLMSettings(base_url="http://localhost:8089/v1"))[:2]
            == ("local-no-key", "http://localhost:8089/v1/chat/completions"))
    assert provider.provider_settings(LLMSettings(base_url="http://localhost.example/v1"))[0] == ""
    assert provider.provider_settings(LLMSettings(base_url="http://localhost@remote.example/v1"))[0] == ""
    monkeypatch.setenv("LLM_API_KEY", "cloud-secret")
    assert provider.provider_settings(LLMSettings(base_url="http://127.0.0.1:8089/v1"))[0] == "local-no-key"

    requests = []

    def reply(request):
        requests.append(request)
        payload = json.loads(request.content)
        content = "OK"
        if "response_format" in payload:
            required = payload["response_format"]["schema"]["required"]
            if "tldr" in required:
                result = {"tldr": "The paper proposes a method.", "background": "已有方法依赖人工标注。",
                          "method_points": ["提取图像特征。", "对齐相邻帧。"], "results": "实验比较了两种方法。"}
            else:
                result = {"problem": "如何估计场景几何？", "prior_work": "已有方法依赖人工标注。",
                          "intuition": "用相机运动提供监督。", "method": "编码图像后，对齐相邻帧的对应特征。"}
            assert set(required) == set(result)
            content = json.dumps(result, ensure_ascii=False)
        elif payload["messages"][-1]["content"] == "The paper proposes a method.":
            content = "论文提出了一种方法。"
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    async_client = httpx.AsyncClient

    def create_client(*args, **kwargs):
        assert kwargs["trust_env"] is False
        return async_client(*args, **kwargs, transport=httpx.MockTransport(reply))

    monkeypatch.setattr(provider.httpx, "AsyncClient", create_client)
    with TestClient(main.app) as client:
        assert client.get("/api/local-llm/status").json() == {
            "binary_available": False, "models": ["local.gguf"], "state": "stopped",
            "active_model": None, "model_id": None, "port": None, "pid": None, "error": None,
        }
        assert client.post("/api/local-llm/download", headers={"Origin": "https://other.example"}).status_code == 403
        assert client.post("/api/local-llm/stop", headers={"Origin": "http://testserver"}).status_code == 200
        assert client.post("/api/local-llm/start", json={"model": "../local.gguf"}).status_code == 422
        assert client.post("/api/local-llm/start", json={"model": "local.gguf"}).status_code == 503
        response = client.post("/api/papers/llm/test", json={"base_url": "http://127.0.0.1:8089/v1"})
        assert response.json()["ok"]
        assert requests[-1].headers["Authorization"] == "Bearer local-no-key"
        summary = client.post("/api/papers/paperlens-demo/summary", json={"settings": {
            "base_url": "http://127.0.0.1:8089/v1", "model": "bifolio/local.gguf",
        }}).json()
        assert summary["source"] == "llm" and summary["tldr"] == "论文提出了一种方法。"
        walkthrough = client.post("/api/papers/paperlens-demo/walkthrough", json={"settings": {
            "base_url": "http://127.0.0.1:8089/v1", "model": "bifolio/local.gguf",
        }}).json()
        assert walkthrough["source"] == "llm"
        assert "## 4. Method\n\n编码图像后，对齐相邻帧的对应特征。" in walkthrough["walkthrough"]
        assert client.get("/api/local-llm/download/status").json()["state"] == "idle"


def test_two_column_inline_math_prose_stays_in_its_column():
    from backend.pdf_translate import _safe_box_for_block, extract_page_blocks

    with fitz.open() as doc:
        page = doc.new_page(width=600, height=800)
        page.insert_text((75, 65), "A Wide Heading Across Both Research Columns", fontsize=21)
        page.insert_text((55, 145), "The left column provides the main study context.", fontsize=10)
        page.insert_text((320, 145), "The right column provides the comparison details.", fontsize=10)
        page.insert_text((55, 175), "Use $x > 0$.", fontsize=10)
        page.insert_text((320, 175), "The model assumes x = softmax(z) before scoring.", fontsize=10)
        page.insert_text((55, 230), "$x = softmax(z)$", fontsize=10)
        # Use a built-in CJK font for the Unicode inequality regardless of OS fonts.
        page.insert_text((320, 230), "Use x ≤ y.", fontname="china-s", fontsize=10)
        blocks = extract_page_blocks(page)
        heading = next(block for block in blocks if block.text.startswith("A Wide Heading"))
        left = next(block for block in blocks if block.text.startswith("Use $"))
        right = next(block for block in blocks if block.text.startswith("The model"))
        assert left.column_edge == right.column_edge == 300
        assert _safe_box_for_block(left, blocks, page.rect).x1 <= 300
        assert _safe_box_for_block(right, blocks, page.rect).x0 >= 300
        assert _safe_box_for_block(heading, blocks, page.rect).x1 > 300
        assert any(re.fullmatch(r"Use x\s*≤\s*y\.", block.text) for block in blocks)
        assert all(block.text != "$x = softmax(z)$" for block in blocks)


def test_local_llm_gpu_fallback_stop_and_lifespan_cleanup(tmp_path, monkeypatch):
    from backend import local_llm, main

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()
    model = tmp_path / "models" / "test.gguf"
    model.parent.mkdir()
    model.touch()
    monkeypatch.setattr(local_llm.LocalLLM, "binary", lambda _: tmp_path / "llama-server")
    processes = []

    class Process:
        def __init__(self, args, **kwargs):
            self.layers = args[args.index("-ngl") + 1]
            self.pid = 1000 + len(processes)
            self.returncode = 1 if self.layers == "99" else None
            assert args[args.index("--host") + 1] == "127.0.0.1"
            assert args[args.index("-c") + 1] == "4096"
            processes.append(self)

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = 0

        def send_signal(self, signal):
            self.terminate()

        def wait(self, timeout=None):
            assert self.returncode is not None
            return self.returncode

    async def wait_for_health(server):
        assert server.status()["state"] == "starting"
        return server.process.returncode is None

    monkeypatch.setattr(local_llm.subprocess, "Popen", Process)
    monkeypatch.setattr(local_llm.LocalLLM, "_wait_for_health", wait_for_health)

    with TestClient(main.app) as client:
        route = "/api/local-llm"
        data = {"model": model.name}
        running = client.post(route + "/start", json=data).json()
        assert [process.layers for process in processes] == ["99", "0"]
        assert running["state"] == "running" and running["port"]
        assert running["active_model"] == model.name and running["pid"] == processes[-1].pid
        assert client.post(route + "/start", json=data).json() == running
        assert client.post(route + "/stop").json()["pid"] is None
        assert processes[-1].returncode == 0
        assert client.post(route + "/start", json=data).json()["state"] == "running"
    assert processes[-1].returncode == 0


def test_local_llm_download_retries_and_publishes_only_verified_files(tmp_path, monkeypatch):
    from hashlib import sha256
    from backend import local_llm, main

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()
    expected = b"GGUF mock model"
    monkeypatch.setattr(local_llm, "STARTER_SIZE", len(expected))
    monkeypatch.setattr(local_llm, "STARTER_SHA256", sha256(expected).hexdigest())
    payloads = iter([b"GGUF corrupt me", expected])
    model = tmp_path / "models" / local_llm.STARTER_MODEL
    async_client = httpx.AsyncClient

    def response(request):
        assert request.url == httpx.URL(local_llm.STARTER_URL)
        assert not model.exists()
        return httpx.Response(200, content=next(payloads))

    monkeypatch.setattr(local_llm.httpx, "AsyncClient", lambda **kwargs: async_client(
        **kwargs, transport=httpx.MockTransport(response),
    ))

    async def finish_download():
        await main.app.state.local_llm.download_task

    with TestClient(main.app) as client:
        route = "/api/local-llm"
        assert client.post(route + "/download").status_code == 202
        client.portal.call(finish_download)
        assert client.get(route + "/download/status").json()["state"] == "error"
        assert not list(model.parent.iterdir())
        assert client.post(route + "/download").json()["state"] == "downloading"
        client.portal.call(finish_download)
        state = client.get(route + "/download/status").json()
        assert state["state"] == "complete" and state["downloaded_bytes"] == len(expected)
        assert model.read_bytes() == expected
        assert client.get(route + "/status").json()["models"] == [model.name]
        assert client.post(route + "/download").json()["state"] == "complete"


def test_cross_lingual_qa_intent_fallback_and_query_expansion(tmp_path, monkeypatch):
    from backend import main, research

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "PAPERS", tmp_path / "papers")
    main.PAPERS.mkdir()

    with TestClient(main.app) as client:
        # Offline: asking in Chinese about an English paper must return core overview evidence instead of empty []
        res = client.post("/api/papers/paperlens-demo/qa", json={
            "question": "这篇文章的核心内容是什么？", "lang": "zh",
        })
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["answer"] is None and len(data["evidence"]) >= 1

        # Online: cross-lingual query expansion runs and answers with inline [p_X] citations
        calls = []

        async def fake_complete(settings, instructions, source, *, max_tokens=None, timeout=None):
            calls.append(instructions)
            if "search keywords" in instructions:
                return "overview figure table equation"
            payload = json.loads(source)
            first_id = next(iter(payload["passages"]))
            return f"本文展示了一个带图表与公式的示例论文 [{first_id}]。"

        monkeypatch.setattr(research, "complete", fake_complete)
        res2 = client.post("/api/papers/paperlens-demo/qa", json={
            "question": "这篇文章的核心内容是什么？", "lang": "zh", "settings": {"api_key": "sk-test"},
        }).json()
        assert res2["answer"] and len(res2["evidence"]) >= 1
        assert len(calls) == 1

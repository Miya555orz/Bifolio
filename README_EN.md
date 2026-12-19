<div align="center">

<h1>Bifolio</h1>

<p><strong>Bifolio: A Privacy-First, Offline-Ready Local PDF Reader Built for Researchers</strong></p>
<p><sub>100% Local-First · Layout-Preserving Side-by-Side Bilingual PDF · Native PDF Annotation Write-Back · Built-In <code>llama.cpp</code> Local GGUF Support (No API Key)</sub></p>

<p>
  <a href="./README.md">简体中文</a> ·
  <a href="./README_EN.md"><b>English</b></a> ·
  <a href="#-why-bifolio">Why Bifolio</a> ·
  <a href="#-30-second-quick-start">Quick Start</a> ·
  <a href="#-core-workflow">Core Workflow</a> ·
  <a href="https://github.com/Miya555orz/Bifolio/discussions">Discussions</a>
</p>

<p>
  <a href="https://github.com/Miya555orz/Bifolio/actions/workflows/ci.yml"><img src="https://github.com/Miya555orz/Bifolio/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MIT-0f766e.svg" alt="License: MIT" /></a>
  <img src="https://img.shields.io/badge/Local--First-100%25%20Private-14b8a6" alt="Local-First" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=111" alt="React 19" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white" alt="Docker Compose" />
</p>

<br />

<img src="https://raw.githubusercontent.com/Miya555orz/Bifolio/media/docs/assets/demo.gif" alt="Bifolio Interactive Demo: Obsidian-style dark workspace, layout-preserving side-by-side bilingual PDF, AI key ideas & reviewer walkthrough, Vault tree & directed paper graph, light mode" width="100%" />

<p><sub><b>Bifolio</b> · Obsidian-style workbench · Side-by-side bilingual PDF · AI key ideas &amp; Reviewer Walkthrough · Vault tree &amp; Directed Paper Graph · Dark &amp; Light themes</sub></p>

</div>

---

## 🎯 Why Bifolio?

Unpublished manuscripts, double-blind review drafts, and lab technical reports **should never be uploaded to third-party clouds** just to get clean bilingual reading or annotations.

**Bifolio is engineered offline-first so your papers and notes never leave your machine**:

> **100% Offline-Capable Privacy + Layout-Preserving Bilingual PDF + Native PDF Annotation Write-Back**

- **Full core workflow with zero API keys**: Read original PDFs, highlight in 4 colors, box figures/equations, export native annotated PDFs, inspect pinned figures, browse offline logic maps, and run local BM25 Q&amp;A completely offline.
- **Air-gapped AI option**: Built-in **`llama.cpp` (`llama-server`) manager** inside Settings — download a starter GGUF model (`Qwen2.5-1.5B-Instruct Q4_K_M`), auto-fallback from GPU offload to CPU, or connect local **Ollama / vLLM / LM Studio** with zero API key required on `127.0.0.1` / `localhost`.

| Pain Point | Browser Translators<br><sub>(Immersive Translate)</sub> | Reference Readers<br><sub>(Zotero / MarginNote)</sub> | Cloud PDF Copilots<br><sub>(ChatPDF, etc.)</sub> | **Bifolio** |
| :--- | :---: | :---: | :---: | :---: |
| **100% local-first — unpublished drafts never leave your disk** | Extension cloud | ✅ | ❌ Cloud upload | **✅ Local disk / self-hosted Docker** |
| **Offline-ready with zero API key (read, annotate, map, BM25 Q&amp;A)** | ❌ | ✅ | ❌ | **✅ Full offline fallback + local LLMs** |
| **Side-by-side original + layout-preserved translated PDF**<sub>(protects figures, equations &amp; booktabs tables)</sub> | Paid / limited | ❌ | ❌ | **✅ Vector PDF, 7 target languages** |
| **Export 2-up Side-by-Side PDF &amp; Native Annotated PDF**<sub>(ready for GoodNotes / Notability)</sub> | Watermarked / capped | Original only | ❌ | **✅ Native clickable highlights + appendix** |
| **Zero subscription, auditable open-source code** | Subscription | Paid / Sub | Subscription | **✅ MIT Open Source** |

---

## 🔥 Core Workflow: Built for Deep-Reading One Paper

### 1. Side-by-Side Original + Translated PDF (Figures, Equations &amp; Tables Protected)
- Switch to **`Split PDF`** for a full-width, page-aligned dual PDF layout.
- Powered by PyMuPDF structural detection: protects **images, vector figures, LaTeX math-font equations, and three-line academic tables (booktabs)**, performs text-only redaction (`PDF_REDACT_IMAGE_NONE + PDF_REDACT_LINE_ART_NONE`), normalizes extracted/rendered text with **`NFKC` + private-use glyph stripping**, keeps inline-math prose translatable, and reflows translations strictly inside column bounds via `insert_htmlbox` — outputting **true selectable vector PDFs**.
- Select from **7 target languages** (`ZH / EN / JA / KO / FR / DE / ES`) with per-page disk caching (`v4`).
- One-click **`Export Side-by-Side PDF`** (landscape 2-up original + translated sheets with native highlights &amp; notes appendix, ideal for iPad GoodNotes / Notability) or **`Export Translated PDF`**.

### 2. Zotero-Style Native PDF Annotations &amp; Write-Back Export
- Highlight directly on original PDFs in 4 colors, translate inline and save in one click, or box figures/equations with **Area Select**.
- **AI Key-Idea Highlights**: Teal highlights pinpoint critical claims on the original PDF; clicking any highlight opens its **`✨ AI Key Idea`** card with **Original Quote + Chinese Translation + Why Highlighted**, plus 1-click **Save to My Notes**.
- **Export Annotated PDF** embeds native clickable PDF highlights, area boxes, sticky notes, and a paginated bilingual summary appendix alongside Obsidian-friendly **Markdown export**.

<div align="center">
  <img src="docs/showcase/4%E5%8F%B7%E4%BD%8D_%E8%A7%86%E8%A7%89%E4%B8%8E%E7%AD%94%E8%BE%A9%E5%85%9C%E5%BA%95/01_%E9%AB%98%E6%B8%85%E6%88%AA%E5%9B%BE/02_%E6%B5%85%E8%89%B2%E5%B7%A5%E4%BD%9C%E5%8F%B0_%E4%B8%AD%E6%96%87%E5%AF%BC%E8%AF%BB%E7%BC%93%E5%AD%98%E4%B8%8E%E5%9B%BE%E8%A1%A8%E5%9B%BA%E5%AE%9A%E5%AF%B9%E7%85%A7.png" alt="Bifolio light mode: cached Transformer reading guide and pinned Figure 1" width="100%" />
  <p><sub>Light Mode · Collapsible AI reading guide (TL;DR / Background / Methods / Results) paired with pinned Figure 1 inspection</sub></p>
</div>

[Defense screenshots and offline walkthrough](docs/showcase/4%E5%8F%B7%E4%BD%8D_%E8%A7%86%E8%A7%89%E4%B8%8E%E7%AD%94%E8%BE%A9%E5%85%9C%E5%BA%95)

---

## 🧩 Workflow Extras (There When You Need Them)

<details>
<summary><b>Expand all workflow extensions (Bilingual Mindmap · Pinned Figures · Cross-Paper Search · Zotero / BibTeX · MinerU)</b></summary>

- **Draggable Bilingual Mindmap**: 5-pillar research logic map with pan/zoom, instant `Bilingual / Original / Chinese` toggle, and section jumping.
- **Pinned Figure, Table &amp; Equation Inspector**: Hover or click inline citations to inspect cropped assets side-by-side without scrolling.
- **Offline Digest &amp; Grounded BM25 Q&amp;A**: English token + CJK bigram retrieval with source jumps even without an API key.
- **Library Tags &amp; Cross-Paper Semantic Search**: Organize multi-paper libraries with tags, edit bibliographic metadata, and run hybrid BM25 + bilingual semantic search across all papers.
- **Zotero / BibTeX Bidirectional Sync**: Single/library `.bib` export &amp; import, plus Zotero Web API v3 two-way sync (tags, metadata, Bifolio child notes, and arXiv import candidates).
- **arXiv Import &amp; MinerU Precision Upgrade**: Fetch arXiv IDs directly (`1706.03762`) or upgrade complex/scanned PDFs via local/cloud MinerU with KaTeX math rendering.

</details>

---

## 🚀 30-Second Quick Start

> **💡 Fast Lightweight Clone**: Large demo videos and GIFs are stored on the standalone [`media`](https://github.com/Miya555orz/Bifolio/tree/media) branch. For the fastest code-only download, use a shallow single-branch clone:
> ```bash
> git clone --depth 1 --single-branch --branch main https://github.com/Miya555orz/Bifolio.git
> ```
> To fetch the offline demo video/GIF on demand: `git fetch origin media && git checkout origin/media -- docs/`.

### macOS / Linux (One-Click — No Docker, Auto-Handles Old System Python)
If your Mac only ships with older Python 3.9, `start.sh` automatically fetches a standalone Python 3.11 via `uv` and launches both backend &amp; frontend:
```bash
git clone --depth 1 --single-branch --branch main https://github.com/Miya555orz/Bifolio.git
cd Bifolio
chmod +x start.sh start_mac.command
./start.sh
```
> On macOS, you can also double-click **`start_mac.command`** directly in Finder to launch and open **`http://127.0.0.1:5173/`** (requires Node.js; install via `brew install node` if missing).

### Windows (One-Click)
Requires Python `3.10+` and Node.js `20.19+` / `22.12+`:
```powershell
git clone --depth 1 --single-branch --branch main https://github.com/Miya555orz/Bifolio.git
cd Bifolio
.\start.bat
```
Opens **`http://127.0.0.1:5173/`** automatically.

### Docker Compose (Self-Hosting / Server)
```bash
git clone --depth 1 --single-branch --branch main https://github.com/Miya555orz/Bifolio.git
cd Bifolio
docker compose up -d --build
```
Open **`http://localhost:8000`** — single container bundling the React UI, FastAPI backend, and `fonts-noto-cjk`, with persistent `./data` storage.

### Manual Dev Mode
```bash
# Backend (FastAPI on :8000)
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8000

# Frontend (React + Vite on :5173)
cd frontend && npm ci && npm run dev
```

### Configure AI (Optional — True Offline Local Mode Included)
Open **Settings (⚙️)** in the bottom-left activity rail:
- **Local Offline AI (No API Key)**: Manage `llama-server` and local `data/models/*.gguf` files directly, download the starter `Qwen2.5-1.5B-Instruct Q4_K_M` model in one click, and switch to loopback `127.0.0.1` with no API key (also works with Ollama / vLLM / LM Studio).
- **Cloud OpenAI-Compatible API**: Choose **DeepSeek / Qwen / SiliconFlow / OpenAI** or any compatible endpoint and click **Test Connection** — keys stay strictly in browser `localStorage`.

---

## 🏗 Architecture &amp; Verification

```mermaid
flowchart LR
  PDF["Local PDF / arXiv / MinerU"] --> Engine["PyMuPDF Layout Engine\n(Protect Figures · Equations · 3-Line Tables)"]
  Engine --> Cache["Local Workspace (data/papers/<id>)\nJSON · Crops · Bilingual PDF Cache"]
  Cache --> Reader["React 19 Spatial Workbench\nOriginal PDF · Split PDF · Annotations · Mindmap"]
  Engine -. "Optional OpenAI-Compatible API" .-> LLM["DeepSeek / Qwen / OpenAI / Local LLM"]
  LLM -. "Translated Blocks · Guide · Key Ideas" .-> Cache
  Cache --> Out["Side-by-Side Bilingual PDF · Native Annotated PDF · Obsidian MD · BibTeX"]
```

Verified with **27 automated backend tests** (including two-column equation/booktabs table protection, `NFKC` &amp; private-use glyph normalization, local `llama.cpp` server management &amp; keyless loopback, 2-up bilingual PDF export, native annotation write-back, and Zotero/BibTeX sync) and GitHub Actions CI:

```bash
python -m pytest -v
cd frontend && npm run build && npm run build:demo
```

---

## 🤝 Community &amp; Contributors

Every contribution matters — **even opening an Issue with a tricky two-column PDF whose layout broke helps make Bifolio sharper for everyone!**

- 💬 **Ideas &amp; Community**: [GitHub Discussions](https://github.com/Miya555orz/Bifolio/discussions)
- 🐛 **Bug Reports &amp; PDF Samples**: [GitHub Issues](https://github.com/Miya555orz/Bifolio/issues)
- 🛠 **Pull Requests**: [CONTRIBUTING.md](./CONTRIBUTING.md)

<a href="https://github.com/Miya555orz/Bifolio/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=Miya555orz/Bifolio&v=2" alt="Bifolio Contributors" />
</a>

---

## 📄 License

[MIT License](./LICENSE) © 2026 [Miya555orz](https://github.com/Miya555orz)

<div align="center">
  <br />
  If <strong>Bifolio</strong> helps you read papers faster with zero cloud lock-in, consider giving it a ⭐ <strong>Star</strong>!
</div>

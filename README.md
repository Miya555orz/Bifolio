<div align="center">

<h1>Bifolio</h1>

<p><strong>Bifolio：注重隐私，更适合科研工作者的本地 PDF 阅读器</strong></p>
<p><sub>100% 本地离线优先 · 排版保留的左右对照 PDF · 原生批注回写导出 · 内置 <code>llama.cpp</code> 本地 GGUF 模型（免 API Key）</sub></p>

<p>
  <a href="./README.md"><b>简体中文</b></a> ·
  <a href="./README_EN.md">English</a> ·
  <a href="#-为什么选-bifolio">为什么选它</a> ·
  <a href="#-30-秒启动">30 秒启动</a> ·
  <a href="#-核心工作流">核心工作流</a> ·
  <a href="https://github.com/Miya555orz/Bifolio/discussions">社区讨论</a>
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

<img src="https://raw.githubusercontent.com/Miya555orz/Bifolio/media/docs/assets/demo.gif" alt="Bifolio 功能演示动图：Obsidian 深色工作台、左右双语对照 PDF、AI 核心句与审稿人精讲、文件库与论文知识有向图、浅色模式" width="100%" />

<p><sub><b>Bifolio（对开双页）</b> · Obsidian 风格极简工作台 · 左右保排版双语 PDF · AI 核心句与审稿人精讲 · Vault 目录树与论文关系有向图 · 明暗双主题</sub></p>

</div>

---

## 🎯 为什么选 Bifolio？

科研人读论文时，很多 PDF 根本**不能上传到云端**——在投论文、审稿盲审稿、实验室内部技术报告、企业预研文档。但市面上大多数 AI 阅读工具都要求先上传云端；而传统本地阅读器又缺少排版保留的对照翻译与图表联动。

**Bifolio 坚持「本地离线优先，数据永远留在你的硬盘」**：

> **100% 本地离线可用 + 排版保留对照 PDF + 原生批注回写导出**

- **零 API 密钥也能完整精读**：原版 PDF 阅读、4 色划词高亮、区域框选、原生批注回写导出、图表公式固定对照、离线逻辑导图与 BM25 原文溯源问答全部本地运行，断网照常工作。
- **需要翻译/导读也能彻底不出内网**：设置页内置 **`llama.cpp` 本地离线推理管理**，支持一键下载入门模型（`Qwen2.5-1.5B-Instruct Q4_K_M`）、优先 GPU offload 失败自动回退 CPU，并兼容本机 **Ollama / vLLM / LM Studio**，全部本地回环地址**免填 API Key**，不经任何第三方中转服务器。

| 核心痛点 | 浏览器翻译插件<br><sub>(沉浸式翻译 / 知云)</sub> | 传统文献阅读器<br><sub>(Zotero / MarginNote)</sub> | 在线 PDF AI<br><sub>(ChatPDF 等 SaaS)</sub> | **Bifolio** |
| :--- | :---: | :---: | :---: | :---: |
| **100% 本地优先，未发表稿件与笔记绝不上传第三方云端** | 依赖插件云端 | ✅ | ❌ 强制上传云端 | **✅ 本地磁盘 / 内网 Docker 自托管** |
| **断网 / 零 API Key 离线可用（阅读 / 批注 / 导图 / BM25 问答）** | ❌ | ✅ | ❌ | **✅ 全链路离线降级 + 支持本地模型** |
| **左原 PDF + 右排版保留译文 PDF（护图/护公式/护三线表）** | 部分需付费 | ❌ | ❌ | **✅ 矢量级保留，7 语种任选** |
| **一键导出「左右对照 PDF」与「带原生批注 PDF」**<sub>（直入 GoodNotes/Notability）</sub> | 水印/限额 | 仅原版批注 | ❌ | **✅ 零水印原生 PDF 回写 + 中文附录** |
| **零月费订阅，MIT 开源可自审代码** | 会员订阅 | 买断/订阅 | 会员订阅 | **✅ MIT 开源免费** |

---

## 🔥 核心工作流：把精读一篇论文做到极致

### 1. 左原 PDF · 右排版保留译文 PDF（护图 · 护公式 · 护三线表）
- 点击顶部 **`对照 PDF`**，自动隐藏左右侧栏进入全宽双栏模式，**逐页严格对齐**。
- 底层基于 PyMuPDF 自动识别并保护 **图像、矢量架构图、LaTeX 数学字体公式与学术三线表（booktabs）**，只对正文段落执行无损文字层擦除（`PDF_REDACT_IMAGE_NONE + PDF_REDACT_LINE_ART_NONE`）并通过 `insert_htmlbox` 严控双栏边界写入译文；提取与回写全程执行 **`NFKC` 归一化并清理私用区字符**，保留含行内公式的正文句子，**生成真正可选中复制的矢量译文 PDF**。
- 支持 **简体中文 / English / 日本語 / 한국어 / Français / Deutsch / Español** 7 种语言任选，按页磁盘缓存（`v4`），重复打开零开销。
- 一键导出 **`导出左右对照 PDF`**（2-up 横版左原右译 + 原生批注回写，直接丢进 iPad GoodNotes / Notability 精读）或 **`导出译文 PDF`**。

### 2. Zotero 级原版 PDF 批注与原生 PDF 回写导出
- 在原版 PDF 上直接**划词 4 色高亮**、**划词即译并入卡**，或点 **`框选批注`** 框选图表与公式区域。
- **AI 自动高亮核心句**：原版 PDF 青色标出关键论点句，点击高亮或 **`↓ 下一处核心句`**，右侧自动定位对应的 **`✨ AI 核心句`** 卡片，直接给出 **原文 + 学术中文译文 + 高亮原因**，一键 **`转为我的批注`**。
- **`导出带批注原 PDF`** 会保留原版页面、写入可点击的原生高亮和区域批注，并附上自动分页的中文导读与批注汇总附录；同时支持 Obsidian 友好的 **`导出 Markdown`**。

<div align="center">
  <img src="docs/showcase/4%E5%8F%B7%E4%BD%8D_%E8%A7%86%E8%A7%89%E4%B8%8E%E7%AD%94%E8%BE%A9%E5%85%9C%E5%BA%95/01_%E9%AB%98%E6%B8%85%E6%88%AA%E5%9B%BE/02_%E6%B5%85%E8%89%B2%E5%B7%A5%E4%BD%9C%E5%8F%B0_%E4%B8%AD%E6%96%87%E5%AF%BC%E8%AF%BB%E7%BC%93%E5%AD%98%E4%B8%8E%E5%9B%BE%E8%A1%A8%E5%9B%BA%E5%AE%9A%E5%AF%B9%E7%85%A7.png" alt="Bifolio 浅色模式：Transformer 中文导读缓存与 Figure 1 固定对照" width="100%" />
  <p><sub>浅色精读模式 · 顶部 AI 中文导读摘要（核心结论 / 背景痛点 / 核心方法 / 实验结论）与右栏图表固定对照</sub></p>
</div>

[答辩素材与断网演示](docs/showcase/4%E5%8F%B7%E4%BD%8D_%E8%A7%86%E8%A7%89%E4%B8%8E%E7%AD%94%E8%BE%A9%E5%85%9C%E5%BA%95)

---

## 🧩 围绕精读的延伸能力（按需使用，不打扰主线）

<details>
<summary><b>展开查看全部延伸工作流（双语导图 · 图表对照 · 跨文献检索 · Zotero / BibTeX · MinerU）</b></summary>

- **双语交互式逻辑导图**：自动生成五段式科研逻辑树，支持拖拽平移、滚轮缩放、`双语 / 原文 / 中文` 一键切换与点击跳转章节。
- **图表与公式固定对照**：悬停或点击正文 `Fig. / Table / Eq.` 引用，右栏即时固定显示高清裁剪原图与图注，无需反复翻页。
- **离线精读卡与 BM25 原文溯源问答**：无 API 密钥时也支持英文词元 + 中文双字 BM25 跨段检索并定位原文。
- **多论文标签库与跨文献语义检索**：在顶栏 **`文献库管理`** 中给论文打标签、编辑书目元信息，支持跨全库论文的离线 BM25 / AI 跨语种语义检索与一键跳页。
- **Zotero / BibTeX 双向同步**：支持单篇/全库 `.bib` 导出与导入，以及 Zotero Web API v3 双向同步（标签、元信息、Bifolio 精读笔记子条目与 arXiv 候选导入）。
- **arXiv 直连 & MinerU 精度升级**：输入 arXiv 编号（如 `1706.03762`）直接拉取；扫描件或复杂版式可用本地/云端 MinerU 重解析并启用 KaTeX 公式渲染。

</details>

---

## 🚀 30 秒启动

> **💡 轻量化下载提示**：大体积演示视频和动图已移至独立的 [`media`](https://github.com/Miya555orz/Bifolio/tree/media) 分支。仅需运行代码时，推荐使用浅克隆单分支拉取（更快、更省空间）：
> ```bash
> git clone --depth 1 --single-branch --branch main https://github.com/Miya555orz/Bifolio.git
> ```
> 如需离线演示视频/动图，可按需再拉取 `media` 分支：`git fetch origin media && git checkout origin/media -- docs/`。

### 方式一：macOS / Linux 一键快捷版（推荐，无需 Docker，自动处理旧版 Python）
macOS 自带的 Python 3.9 版本过低？**不用手动装 Python，脚本会自动通过 `uv` 拉取独立 Python 3.11 并使用国内镜像加速安装依赖**：
```bash
git clone --depth 1 --single-branch --branch main https://github.com/Miya555orz/Bifolio.git
cd Bifolio
chmod +x start.sh start_mac.command
./start.sh
```
> 之后在 Mac 访达（Finder）里直接双击 **`start_mac.command`** 即可一键启动并自动打开 **`http://127.0.0.1:5173/`**（仅需本机已装 Node.js，未装时运行 `brew install node` 即可）。

### 方式二：Windows 一键启动（最简单）
需要 Python `3.10+` 与 Node.js `20.19+` / `22.12+`：
```powershell
git clone --depth 1 --single-branch --branch main https://github.com/Miya555orz/Bifolio.git
cd Bifolio
.\start.bat
```
首次运行自动安装依赖并打开 **`http://127.0.0.1:5173/`**。

### 方式三：Docker Compose 一键部署（服务器 / 自托管推荐）
```bash
git clone --depth 1 --single-branch --branch main https://github.com/Miya555orz/Bifolio.git
cd Bifolio
docker compose up -d --build
```
启动后直接访问 **`http://localhost:8000`**（内置前端静态资源、后端 API 与 `fonts-noto-cjk` 中日韩字体，文献与缓存持久化在 `./data`；可选复制 `.env.example` 为 `.env` 注入默认密钥）。

### 方式四：手动启动开发模式（macOS / Linux / Windows）
```bash
# 1. 后端（FastAPI，端口 8000）
python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8000

# 2. 前端（React + Vite，端口 5173）
cd frontend && npm ci && npm run dev
```

### 配置 AI 接口（可选，支持真·离线本地模型）
点左下角 **⚙️ 设置**：
- **本地离线模式（零 API Key）**：内置 **`llama.cpp` 本地推理管理**，可直接扫描本机 `llama-server` 与 `data/models/*.gguf`，支持一键下载 `Qwen2.5-1.5B-Instruct Q4_K_M`、启停服务并一键切换为默认后端（`127.0.0.1` 回环地址自动免填密钥，兼容 Ollama / vLLM / LM Studio）。
- **云端兼容 API**：一键选择 **DeepSeek / 通义千问 Qwen / 硅基流动 / OpenAI** 等任意 OpenAI 兼容接口并点击 **「测试连接」**。密钥仅保存在当前浏览器 `localStorage`，不经过任何第三方中转。

---

## 🏗 架构与验证

```mermaid
flowchart LR
  PDF["Local PDF / arXiv / MinerU"] --> Engine["PyMuPDF Layout Engine\n(Protect Figures · Equations · 3-Line Tables)"]
  Engine --> Cache["Local Workspace (data/papers/<id>)\nJSON · Crops · Bilingual PDF Cache"]
  Cache --> Reader["React 19 Spatial Workbench\nOriginal PDF · Split PDF · Annotations · Mindmap"]
  Engine -. "Optional OpenAI-Compatible API" .-> LLM["DeepSeek / Qwen / OpenAI / Local LLM"]
  LLM -. "Translated Blocks · Guide · Key Ideas" .-> Cache
  Cache --> Out["Side-by-Side Bilingual PDF · Native Annotated PDF · Obsidian MD · BibTeX"]
```

项目包含 **27 项自动化后端测试**（覆盖双栏/公式/三线表保护、`NFKC`/私用区字符归一化、本地 `llama.cpp` 服务管理与免密回环、左右对照 PDF 与原生批注回写、arXiv 安全校验、CJK BM25 检索与 Zotero/BibTeX 同步）与 GitHub Actions 自动 CI：

```bash
python -m pytest -v
cd frontend && npm run build && npm run build:demo
```

---

## 🤝 社区与贡献者 · Community & Contributors

我们非常欢迎你的参与——**哪怕只是在 Issue 里丢一篇「排版翻车了」的双栏 PDF，或提一个改进建议，都是对 Bifolio 极有价值的贡献！**

- 💬 **交流反馈与需求投票**：前往 [GitHub Discussions](https://github.com/Miya555orz/Bifolio/discussions)（也欢迎在这里分享你的难解析 PDF 样例）
- 🐛 **提交 Bug 或功能建议**：打开 [Issues](https://github.com/Miya555orz/Bifolio/issues)
- 🛠 **参与代码贡献**：阅读 [CONTRIBUTING.md](./CONTRIBUTING.md)

<a href="https://github.com/Miya555orz/Bifolio/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=Miya555orz/Bifolio&v=2" alt="Bifolio Contributors" />
</a>

---

## 📄 License

[MIT License](./LICENSE) © 2026 [Miya555orz](https://github.com/Miya555orz)

<div align="center">
  <br />
  如果 <strong>Bifolio</strong> 让你读英文论文少翻了一半页、批注能直接带走，欢迎点个 ⭐ <strong>Star</strong>！
</div>

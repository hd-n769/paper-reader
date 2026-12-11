# Paper Reader

本地优先的论文阅读平台：**解析 → 翻译 → 划选引用 → AI 问答 → 归档**，底层直接使用 Obsidian 论文库，不另建一套数据。

![阅读器](docs/reader.png)

## 功能

| 模块 | 说明 |
| --- | --- |
| 论文库 | 扫描 `~/通用项目/Papers/10 Sources`，读取 frontmatter，支持搜索、主题、状态、成熟度 |
| 导入 | 粘贴 arXiv 链接/ID、任意网页地址（博客/项目发布页，正文自动提取）或 PDF 直链；也支持上传本地 PDF |
| 解析 | PDF → Markdown + 图片 + 页码锚点，自动检查解析质量；质量低可切 MinerU |
| 翻译 | 段落级中英双语，支持单段/全文；翻译结果按内容哈希缓存，不重复计费 |
| AI 侧栏 | 基于全文 + 你框选的段落回答，SSE 流式输出，引用带页码 |
| 引用 | 划选正文任意段落 → 浮条“引用到 AI” → 进入侧栏上下文 |
| 归档 | “标为已读/归档”会回写 Obsidian 笔记的 `status` 与 `read_at` |

## 命名与显示

- **文件夹 / 笔记文件名 = 论文标题原文**，只替换文件系统和双链不允许的字符（`/ \ # [ ] |`）。
- arXiv ID、作者、日期只放 frontmatter 与 `meta.json`，不再占用文件名。
- 英文标题在导入时自动生成中文标题，写入 `title_zh`；论文库、阅读器顶栏、AI 侧栏都优先显示中文，英文原文作为副标题。
- 中文标题生成失败（模型未配置/超时）时留空，界面回退显示英文标题，不影响阅读。

## 技术栈

- 后端：FastAPI + PyMuPDF4LLM + SQLite 之外的文件缓存（翻译 JSON）
- 前端：React 19 + Vite + TypeScript + ReactMarkdown + KaTeX
- 模型：任意 OpenAI 兼容 / Anthropic 兼容接口；内置 `mock` 演示模式
- 数据：Obsidian vault 是唯一事实来源，应用只读 `paper.md`，只写笔记 frontmatter 的状态字段

```
Projects/paper-reader/
├── backend/
│   ├── app/
│   │   ├── main.py        # API、SSE、静态站点
│   │   ├── vault.py       # 扫描论文库、切块、目录、上下文
│   │   ├── ingest.py      # arXiv 导入 / PDF 上传 / 解析 / MinerU
│   │   ├── translator.py  # 批量翻译 + 缓存
│   │   ├── llm.py         # OpenAI/Anthropic/mock 适配
│   │   └── config.py      # 设置、路径
│   └── pyproject.toml
├── frontend/
│   └── src/
│       ├── pages/Library.tsx
│       ├── pages/Reader.tsx
│       ├── components/AiSidebar.tsx
│       └── components/SettingsModal.tsx
├── data/                  # settings.json、翻译缓存（gitignored）
├── docs/
├── start.sh               # 生产：构建好的前端 + 后端
└── dev.sh                 # 开发：Vite 5173 + 后端 8787
```

## 快速开始

```bash
cd ~/通用项目/Projects/paper-reader
./start.sh
# 打开 http://127.0.0.1:8787
```

首次启动会在右上角显示“演示模式”。此时：

- 论文库、解析、划选、侧栏交互都可以完整体验；
- 翻译和问答返回占位内容，不会调用真实模型。

### 配置真实模型

点右上角 **模型设置**，填 Base URL、模型名、API Key，选择协议，然后“保存并测试”。

常用配置：

| 服务 | 协议 | Base URL | 模型 |
| --- | --- | --- | --- |
| DeepSeek | openai | `https://api.deepseek.com` | `deepseek-chat` |
| OpenAI | openai | `https://api.openai.com/v1` | `gpt-4.1-mini` |
| Ollama | openai | `http://127.0.0.1:11434/v1` | `qwen2.5:14b` |
| vLLM / LM Studio | openai | `http://127.0.0.1:8000/v1` | 本地模型名 |
| Anthropic | anthropic | `https://api.anthropic.com` | `claude-sonnet-4-5` |

也可以用环境变量（优先级高于设置文件）：

```bash
LLM_PROTOCOL=openai \
LLM_BASE_URL=https://api.deepseek.com \
LLM_MODEL=deepseek-chat \
LLM_API_KEY=... \
./start.sh
```

> `data/settings.json` 含明文 Key，已在 `.gitignore` 中排除；不要把该文件提交或外传。

## 使用流程

1. **导入**：论文库顶部粘贴 arXiv 链接、网页地址或 PDF 直链，或“上传 PDF”。
2. **读**：左侧目录跳转，正文按页分隔；公式、表格、图片都来自解析结果。
3. **翻译**：顶部切“原文 / 双语 / 译文”，或点“翻译全文”。默认双语，逐段对照。
4. **问**：框选任意段落后点“引用到 AI”，右侧会带上原文与页码；也可以在输入框直接问整篇。
5. **归档**：点“标为已读”，笔记 `status: archived`、`read_at` 写回 Obsidian。

## 数据流

```
arXiv / PDF
   │ ingest
   ▼
Obsidian vault: 10 Sources/<id>/paper.pdf, paper.md, figures/, meta.json, 笔记.md
   │ 读 paper.md（只读）
   ▼
后端切块（页码 / 标题 / 段落 / 表格 / 图片）
   │
   ├── 翻译：块级批量 → data/translations/<paper>.json
   └── 问答：全文 + 引用 → SSE 流式回答
```

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/papers` | 论文列表 |
| GET | `/api/papers/{id}` | 论文详情 + 切块 + 目录 + 已缓存翻译 |
| POST | `/api/ingest` | 导入 arXiv |
| POST | `/api/upload` | 上传 PDF |
| POST | `/api/translate` | 翻译一组块（≤ 一批，前端负责分批） |
| POST | `/api/chat` | SSE 问答 |
| POST | `/api/papers/{id}/status` | 回写归档状态 |
| POST | `/api/papers/{id}/reparse?engine=pymupdf\|mineru` | 重新解析 |
| GET/POST | `/api/settings` | 模型设置（不返回 Key） |

## 开发

```bash
./dev.sh
# 前端 http://localhost:5173（/api 代理到 8787）
```

单独跑：

```bash
cd backend && uv run uvicorn app.main:app --reload --port 8787
cd frontend && npm run dev
```

构建前端后，后端会直接托管 `frontend/dist`，单进程即可部署。

## OpenCode MCP

已经接入 `~/.config/opencode/opencode.json`，模型可以在 harness 里直接调用：

| MCP | 状态 | 工具 |
| --- | --- | --- |
| `paper-reader` | connected | `list_papers` `search_library` `get_paper` `read_paper` `import_arxiv` |
| `semantic-scholar` | connected | 检索、标题匹配、引用/参考文献、作者、推荐，共 16 个工具 |
| `pdfmathtranslate` | disabled | 排版保真双语 PDF，安装 `pdf2zh` 后启用 |
| `academic-tools` | disabled | fro-wang 的 OCR/元数据/Zotero，需要 MinerU token 与 LLM key |

改完配置后重启 OpenCode，用 `opencode mcp list` 确认。细节见 [`mcp/README.md`](mcp/README.md)。

OpenCode skills：论文库工作流已合并为一个 `paper` skill（入库/精读/概念/体检/趋势五合一，实体在 `~/通用项目/SKILLs/paper/`），另有 `code-jump`；通过软链接入 `~/.config/opencode/skills/`。旧命令行脚本归档在本仓库 `scripts/legacy-paper`。

## 已知限制

- **扫描件/复杂公式**：默认 PyMuPDF4LLM 对 born-digital 论文效果好；扫描件需要安装 MinerU CLI（`uv tool install "mineru[core]"`），质量提示条里可直接切换。
- **翻译粒度**：按段落翻译，跨段指代和术语一致性弱于整节翻译；长论文建议先翻关键章节。
- **问答上下文**：默认塞入全文（约 6 万字符），超长论文会截断中间部分；需要精确问答时优先用划选引用。
- **单用户、无鉴权**：只监听 `127.0.0.1`，不要暴露到公网。
- **状态回写**：仅更新 `status`/`read_at`，不改动笔记正文与 Obsidian 结构。

## 后续可做

- 翻译术语表（全文统一术语）
- 按章节生成导读与“读前问题”
- 引用片段高亮持久化到 Obsidian
- 论文对比阅读（双栏）
- 导出带批注的 Markdown / PDF

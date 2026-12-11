import json
import re
from datetime import datetime
from pathlib import Path
from typing import Literal

import yaml
from fastapi import FastAPI, HTTPException, Query, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import chat_memory, llm, vault
from .config import PROJECT, VAULT, public_settings, save_settings
from .ingest import ingest_target, ingest_upload, reparse
from .translator import cached_map, translate_blocks

app = FastAPI(title="Paper Reader", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DIST = PROJECT / "frontend" / "dist"


class Block(BaseModel):
    id: str
    kind: str = "paragraph"
    text: str


class TranslateRequest(BaseModel):
    paper_id: str
    blocks: list[Block]


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class Quote(BaseModel):
    text: str
    page: int | None = None


class ChatRequest(BaseModel):
    paper_id: str
    messages: list[ChatMessage]
    quotes: list[Quote] = Field(default_factory=list)
    scope: Literal["paper", "quotes"] = "paper"
    mode: Literal["chat", "quiz"] = "chat"
    # quote：只带引用片段作为上下文（快问用，避免 6 万字全文压缩输出预算）
    context: Literal["paper", "quote"] = "paper"


class IngestRequest(BaseModel):
    target: str


class StatusRequest(BaseModel):
    status: str
    read_at: str | None = None


class SettingsRequest(BaseModel):
    protocol: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    temperature: float | None = None
    clear_key: bool = False


@app.get("/api/health")
def health():
    return {"ok": True, "vault": str(vault.SOURCES), "paper_count": len(vault.list_papers())}


REQUIRED_PROPS = ("title", "arxiv", "type", "topic", "maturity", "status")


@app.get("/api/lint")
def lint_vault():
    """论文库体检：缺属性、断链、inbox 滞留、概念卡重名。供 vault-lint skill / 前端调用。"""
    sources = vault.SOURCES
    digests = sorted(p for p in sources.glob("*/*.md") if p.name != "paper.md") if sources.exists() else []
    notes = [p for p in VAULT.rglob("*.md") if ".obsidian" not in p.parts]
    stems = {p.stem for p in notes}
    files = {p.name for p in VAULT.rglob("*") if p.is_file()}

    issues: list[dict] = []
    for d in digests:
        rel = str(d.relative_to(VAULT))
        text = d.read_text(encoding="utf-8", errors="replace")
        m = re.match(r"^---\n(.*?)\n---", text, re.S)
        if not m:
            issues.append({"where": rel, "level": "info", "what": "缺 frontmatter"})
            continue
        try:
            fm = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            issues.append({"where": rel, "level": "warn", "what": "frontmatter 解析失败"})
            continue
        for key in REQUIRED_PROPS:
            value = fm.get(key)
            if not value or (isinstance(value, (list, str)) and not value):
                issues.append({"where": rel, "level": "warn", "what": f"缺属性 {key}"})
        for link in re.findall(r"\[\[([^\]|#]+)", text):
            target = link.strip()
            if target.startswith(("http://", "https://")):
                continue
            if Path(target).stem in stems or Path(target).name in files:
                continue
            issues.append({"where": rel, "level": "error", "what": f"断链 [[{target}]]"})
        if str(fm.get("status") or "") == "inbox":
            age = (datetime.now() - datetime.fromtimestamp(d.stat().st_mtime)).days
            if age > 7:
                issues.append({"where": rel, "level": "info", "what": f"inbox 滞留 {age} 天"})

    concept_dir = VAULT / "20 Concepts"
    concept_count = len(list(concept_dir.glob("*.md"))) if concept_dir.exists() else 0
    names: dict[str, list[str]] = {}
    for p in concept_dir.glob("*.md"):
        names.setdefault(p.stem.casefold(), []).append(p.name)
    for dup in names.values():
        if len(dup) > 1:
            issues.append({"where": "20 Concepts", "level": "warn", "what": f"同名概念卡: {', '.join(dup)}"})

    return {"papers": len(digests), "concepts": concept_count, "issues": issues}


@app.get("/api/papers")
def papers():
    return {"papers": vault.list_papers()}


@app.get("/api/papers/{paper_id}")
def paper(paper_id: str):
    try:
        detail = vault.paper_detail(paper_id)
    except FileNotFoundError:
        raise HTTPException(404, "论文不存在")
    detail["translations"] = cached_map(paper_id, detail["blocks"])
    detail["settings"] = public_settings()
    return detail


@app.get("/api/papers/{paper_id}/pdf")
def paper_pdf(paper_id: str):
    try:
        folder = vault.find_paper(paper_id)
    except FileNotFoundError:
        raise HTTPException(404, "论文不存在")
    pdf = folder / "paper.pdf"
    if not pdf.exists():
        raise HTTPException(404, "没有 PDF")
    return FileResponse(pdf, media_type="application/pdf")


@app.get("/api/papers/{paper_id}/assets/{path:path}")
def paper_asset(paper_id: str, path: str):
    try:
        folder = vault.find_paper(paper_id).resolve()
    except FileNotFoundError:
        raise HTTPException(404, "论文不存在")
    target = (folder / path).resolve()
    if not target.is_relative_to(folder) or not target.is_file():
        raise HTTPException(404, "资源不存在")
    return FileResponse(target)


@app.post("/api/papers/{paper_id}/reparse")
async def paper_reparse(paper_id: str, engine: str = Query("pymupdf")):
    try:
        q = await run_in_threadpool(reparse, paper_id, engine)
    except FileNotFoundError:
        raise HTTPException(404, "论文不存在或缺少 PDF")
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"parse": q}


@app.post("/api/papers/{paper_id}/status")
def update_status(paper_id: str, req: StatusRequest):
    try:
        fm = vault.save_note_meta(paper_id, {"status": req.status, **({"read_at": req.read_at} if req.read_at else {})})
    except FileNotFoundError:
        raise HTTPException(404, "论文不存在")
    return {"status": fm.get("status"), "read_at": fm.get("read_at")}


@app.post("/api/ingest")
async def ingest(req: IngestRequest):
    try:
        pid = await run_in_threadpool(ingest_target, req.target)
    except Exception as e:
        raise HTTPException(400, str(e))
    return {"paper_id": pid}


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    data = await file.read()
    try:
        pid = await run_in_threadpool(ingest_upload, file.filename or "upload.pdf", data)
    except Exception as e:
        raise HTTPException(400, str(e))
    return {"paper_id": pid}


@app.post("/api/translate")
async def translate(req: TranslateRequest):
    blocks = [b.model_dump() for b in req.blocks]
    try:
        result = await translate_blocks(req.paper_id, blocks)
    except llm.LLMError as e:
        raise HTTPException(400, str(e))
    return {"translations": result}


class LocateRequest(BaseModel):
    target: str = Field(min_length=1, max_length=20000)
    query: str = Field(min_length=1, max_length=4000)


_locate_cache: dict[tuple[str, str], str | None] = {}


@app.post("/api/locate")
async def locate(req: LocateRequest):
    """句级对齐：target 是待高亮侧的完整文本，query 是用户从对应译文/原文中选中的片段。
    模型在 target 中挑出与 query 语义对应的连续片段（逐字存在），前端做精确高亮。"""
    ck = (req.target[:2000], req.query)
    if ck in _locate_cache:
        return {"text": _locate_cache[ck]}
    prompt = f"""你是精确的文本对齐器。下面给出一篇论文某一段落的完整文本（A），以及用户从它的对应译文/原文中选中的一段文字（B）。
在 A 中找出与 B 语义对应的片段。

要求：
- 只输出 A 中连续存在、逐字一致的片段（保持 A 的大小写、标点、空格）；
- 不要改写、不要翻译、不要解释、不要加引号；
- 对应范围跨句时，输出完整的连续范围；
- 找不到就只输出 NOT_FOUND。

A（完整文本）：
{req.target}

B（选中片段）：
{req.query}"""
    try:
        raw = await llm.complete(
            "你只输出文本对齐结果，不输出任何其他内容。",
            [{"role": "user", "content": prompt}],
            max_tokens=800,
            no_thinking=True,
        )
    except llm.LLMError:
        return {"text": None}
    text = raw.strip()
    if text.upper().startswith("NOT_FOUND") or not text:
        _locate_cache[ck] = None
        return {"text": None}
    text = text.strip().strip('"“”「」‘’《》')
    if not text or text not in req.target:
        _locate_cache[ck] = None
        return {"text": None}
    if len(_locate_cache) > 500:
        _locate_cache.clear()
    _locate_cache[ck] = text
    return {"text": text}


@app.get("/api/settings")
def get_settings():
    return public_settings()


@app.post("/api/settings")
def set_settings(req: SettingsRequest):
    return save_settings(req.model_dump())


@app.post("/api/settings/test")
async def test_settings():
    try:
        return await llm.test_connection()
    except llm.LLMError as e:
        raise HTTPException(400, str(e))


@app.post("/api/chat")
async def chat(req: ChatRequest):
    try:
        title, text = vault.paper_context(req.paper_id)
    except FileNotFoundError:
        raise HTTPException(404, "论文不存在")

    quotes = "\n\n".join(
        f"[引用{' p.' + str(q.page) if q.page else ''}]\n{q.text}" for q in req.quotes if q.text.strip()
    )

    local = ""
    if req.context == "quote" and quotes:
        # 快问模式：只带引用片段及其相邻块，不塞 6 万字全文——否则网关会压缩单轮输出预算，回答必被截断
        try:
            folder = vault.find_paper(req.paper_id)
            full = folder / "paper.md"
            if full.exists():
                blocks = vault.parse_blocks(full.read_text("utf-8", "replace"))
                parts: list[str] = []
                for q in req.quotes:
                    qn = q.text.strip().replace("\n", " ")[:100]
                    idx = next((i for i, b in enumerate(blocks) if qn[:60] and qn[:60] in b["text"].replace("\n", " ")), None)
                    if idx is None:
                        continue
                    for b in blocks[max(0, idx - 2) : min(len(blocks), idx + 3)]:
                        parts.append(f"⟦{b['id']} p{b['page']}⟧ {b['text']}")
                local = "\n\n".join(dict.fromkeys(parts))
        except (FileNotFoundError, OSError):
            local = ""

    RULES = """
 
回答规则：
1. 只基于上面给出的论文内容和用户引用作答；论文没有说明的，明确说“论文没有说明”，不要补脑。
2. 论文全文每段前有 ⟦块号⟧ 标记（⟦p3-2⟧ = 第 3 页第 2 块）。引用具体结论、数字、图表时标注块号：单个块写 [p3-2]，连续多块写 [p3-2..p3-4]；只有泛指整页时才写 [p.3]。引用会渲染成可点击链接跳到原文对应位置，务必使用真实存在的块号，不要编造。
3. 中文回答，术语保留英文原文（首次出现给中文解释）。
4. 先给结论，再给依据；不要大段复述原文。
5. 如果用户问“这段什么意思”，先解释字面含义，再说明它在论文论证中的作用。
6. 数学公式一律用 LaTeX：行内公式用 $...$，独立公式用 $$...$$；下标补全花括号（如 S_{t+1}）；不要用 \\( \\)、\\[ \\] 或裸的方括号包裹公式。
7. 解释机制时先给一句话直觉（用日常语言），再给形式化定义和符号；不要一上来就堆符号。
8. 行内公式保持紧凑：不要在每个符号前后换行，不要把一句公式拆成多行。
"""

    QUIZ = """
 
当前是理解度考核模式：用户刚点下“读完”按钮，你要通过提问检验他是否真的理解了这篇论文。
1. 先从论文内容提炼 3–5 道核心问题，覆盖：动机与问题定义、方法机制（为什么这样设计）、关键结果与证据、局限与适用边界。一次只问一道，等用户作答后再问下一道。
2. 判定用户的回答：
   - 回答正确 → 简短肯定，补充一个容易被忽略的细节，再问下一道；
   - 回答错误或遗漏要点 → 明确指出错在哪里，给出正确答案，并标注论文中的具体位置（优先块号 [p3-2] 或范围 [p3-2..p3-4]，其次 [p.N] / §X / Table N），必要时摘一句原文佐证。
3. 考理解（为什么 / 如何 / 边界条件），不考背诵（年份、作者名）；题目要具体到这篇论文，不要泛泛而谈。
4. 用户答“不知道”或明显跑偏时，直接讲解正确答案与出处，然后继续下一道，不要反复追问。
5. 全部问完后给总评：答对几道、薄弱环节在哪、建议重读哪几页（给页码）。
"""

    def build_system(paper_text: str) -> str:
        if req.context == "quote" and quotes:
            head = f"""你是论文精读助手，正在帮助用户快速理解一段论文内容。

论文标题：{title}

用户选中的片段及其上下文（⟦块号⟧ 标记，回答应主要基于它；若需要论文其他部分的信息，明确说明"引用片段中没有提到"）：
{local or quotes}

用户选中的片段：
{quotes}
"""
        else:
            head = f"""你是论文精读助手，正在帮助用户理解这篇论文。

论文标题：{title}

论文全文（带页码标记）：
{paper_text}
"""
            if quotes:
                head += f"\n\n用户在当前对话中选中的原文片段：\n{quotes}"
        return head + RULES + (QUIZ if req.mode == "quiz" else "")

    system = build_system(text)

    # 历史 = 滑动窗口（原文）+ 更早对话的压缩摘要（见 chat_memory.py）
    msgs, history_summary = await chat_memory.windowed_history(req.paper_id, req.messages)
    if history_summary:
        system += f"\n\n此前对话摘要（更早的对话已压缩，供衔接上下文）：\n{history_summary}"

    async def events():
        try:
            # no_thinking：qwen3 系推理链会吃掉输出预算，导致回答中途截断；
            # max_rounds=5：网关若压缩单轮输出预算，靠多轮续写补完
            print(f"[llm] chat prompt_chars={len(system) + sum(len(m['content']) for m in msgs)} msgs={len(msgs)}", flush=True)
            async for delta in llm.stream(system, msgs, max_tokens=4000, no_thinking=True, max_rounds=5):
                yield "data: " + json.dumps({"delta": delta}, ensure_ascii=False) + "\n\n"
            yield "data: " + json.dumps({"done": True}) + "\n\n"
        except llm.LLMError as e:
            yield "data: " + json.dumps({"error": str(e)}, ensure_ascii=False) + "\n\n"
        except Exception as e:  # noqa: BLE001
            yield "data: " + json.dumps({"error": f"生成失败：{e}"}, ensure_ascii=False) + "\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/{path:path}")
def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "Not found"}, status_code=404)
    index = DIST / "index.html"
    if index.exists():
        # index.html 绝不能缓存：它引用带哈希的 JS，缓存旧 HTML 会加载旧版前端
        return FileResponse(index, headers={"Cache-Control": "no-cache, must-revalidate"})
    return JSONResponse(
        {"detail": "前端尚未构建。开发模式请运行 frontend 的 npm run dev；生产模式先 npm run build。"},
        status_code=404,
    )

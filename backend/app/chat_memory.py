"""对话记忆：滑动窗口 + 旧消息压缩摘要。

参考：
- KnowBase：上下文按字符预算裁剪，finish_reason=length 时标注 truncated；
- saas-system-rag-agent：working memory（最近 N 轮原文）+ session summary（更早对话的压缩摘要）。

策略：
1. 最近的消息保留原文（条数 + 字符双预算）；
2. 更早的消息用 LLM 压缩成一段摘要，注入 system；
3. 摘要按内容哈希落盘缓存，历史增长时才重算，正常请求零额外开销；
4. 摘要失败时静默降级为纯窗口，不影响主流程。
"""

from __future__ import annotations

import hashlib
import json

from . import llm
from .config import DATA

SUMMARY_DIR = DATA / "chat_summaries"
SUMMARY_DIR.mkdir(parents=True, exist_ok=True)

WINDOW_MSGS = 10
WINDOW_CHARS = 6000
PER_MSG_CHARS = 1500
SUMMARY_MAX_CHARS = 500


def _cache_path(paper_id: str, key: str):
    pid = hashlib.sha1(paper_id.encode()).hexdigest()[:16]
    return SUMMARY_DIR / f"{pid}-{key}.json"


def _load_cached(paper_id: str, key: str) -> str | None:
    p = _cache_path(paper_id, key)
    try:
        return json.loads(p.read_text("utf-8")).get("summary") or None
    except (OSError, json.JSONDecodeError):
        return None


def _save_cached(paper_id: str, key: str, summary: str) -> None:
    try:
        _cache_path(paper_id, key).write_text(json.dumps({"summary": summary}, ensure_ascii=False), "utf-8")
    except OSError:
        pass


def split_window(messages: list, budget: int = WINDOW_CHARS, max_msgs: int = WINDOW_MSGS):
    """从新到旧装入预算，返回 (窗口内消息, 窗口外的旧消息)。"""
    picked: list[dict] = []
    used = 0
    start = len(messages)
    for i in range(len(messages) - 1, -1, -1):
        content = (messages[i].content or "")[:PER_MSG_CHARS]
        if picked and (used + len(content) > budget or len(picked) >= max_msgs):
            break
        picked.append({"role": messages[i].role, "content": content})
        used += len(content)
        start = i
    picked.reverse()
    return picked, list(messages[:start])


async def _summarize(older: list, prev_summary: str = "") -> str:
    lines = []
    for m in older[-40:]:
        role = "用户" if m.role == "user" else "助手"
        lines.append(f"{role}: {(m.content or '')[:800]}")
    history = "\n".join(lines)[:12000]
    prev = f"\n\n已有摘要（在它基础上更新）：\n{prev_summary}" if prev_summary else ""
    prompt = f"""把下面这段论文问答对话压缩成不超过 {SUMMARY_MAX_CHARS} 字的中文摘要。

要求：
- 保留：用户关注的主题、已确认的结论（含关键块号引用）、未解决的问题、用户的偏好或要求；
- 丢弃：寒暄、重复内容、大段原文复述；
- 不要虚构对话中没有的内容；
- 直接输出摘要正文，不要任何前后缀。{prev}

对话历史：
{history}"""
    raw = await llm.complete(
        "你是对话摘要器，只输出压缩后的摘要正文。",
        [{"role": "user", "content": prompt}],
        max_tokens=800,
        no_thinking=True,
    )
    return raw.strip()[: SUMMARY_MAX_CHARS * 2]


async def windowed_history(paper_id: str, messages: list) -> tuple[list[dict], str]:
    """返回 (窗口内消息, 更早对话的压缩摘要)。摘要带缓存，失败时降级为空。"""
    window, older = split_window(messages)
    if not older:
        return window, ""
    raw = "|".join(f"{m.role}:{m.content or ''}" for m in older)
    key = hashlib.sha1(raw.encode()).hexdigest()[:20]
    cached = _load_cached(paper_id, key)
    if cached is not None:
        return window, cached
    try:
        summary = await _summarize(older)
    except llm.LLMError:
        return window, ""
    if summary:
        _save_cached(paper_id, key, summary)
    return window, summary

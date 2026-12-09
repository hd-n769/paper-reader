import hashlib
import json
import re
from pathlib import Path

from .config import TRANSLATIONS, load_settings
from . import llm

SKIP_KINDS = {"code", "math", "image"}
SEG_RE = re.compile(r"<(\d+)>(.*?)</\1>", re.S)
OUT_RE = re.compile(r"<out\s+id=\"?(\d+)\"?>(.*?)</out>", re.S)


def _cache_file(paper_id: str) -> Path:
    return TRANSLATIONS / (hashlib.sha1(paper_id.encode()).hexdigest()[:16] + ".json")


def load_cache(paper_id: str) -> dict:
    path = _cache_file(paper_id)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_cache(paper_id: str, cache: dict) -> None:
    _cache_file(paper_id).write_text(json.dumps(cache, ensure_ascii=False), "utf-8")


def key(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:20]


def batches(items: list[tuple[str, str]], limit: int = 6000):
    batch: list[tuple[str, str]] = []
    size = 0
    for item in items:
        n = len(item[1])
        if batch and size + n > limit:
            yield batch
            batch, size = [], 0
        batch.append(item)
        size += n
    if batch:
        yield batch


PROMPT = """把下面编号片段逐段翻译成简体中文。

要求：
- 保留 Markdown 标记、LaTeX 公式、引用编号、表格竖线；
- 作者姓名、机构名、邮箱、URL、arXiv 编号保持原文，不要翻译成人名；
- 论文标题要翻译成中文（专有名词保留英文）；
- 公式内的符号和变量不翻译；
- 术语首次出现写成“中文（English）”，之后只用中文；
- 部分片段前有 <ctx>：那是上一段结尾的原文，仅用于衔接语气和指代，不要翻译、不要输出；
- 片段以半句开头（承接上文）时，译文直接顺势译出，不要自行补主语；
- 不增删内容，不合并段落，不解释；
- 只输出 <编号>译文</编号>，编号必须与输入一致。

{segments}
"""


def _segments(items: list[tuple[str, str, str]]) -> str:
    parts = []
    for i, (_, text, ctx) in enumerate(items, start=1):
        head = f"<ctx>{ctx}</ctx>\n" if ctx else ""
        parts.append(f"<{i}>\n{head}{text}\n</{i}>")
    return "\n\n".join(parts)


def parse_translation(raw: str, count: int) -> list[str] | None:
    matches = OUT_RE.findall(raw)
    if len(matches) != count:
        matches = SEG_RE.findall(raw)
    if len(matches) == count:
        ordered = {int(i): text.strip() for i, text in matches}
        if all(i in ordered for i in range(1, count + 1)):
            return [ordered[i] for i in range(1, count + 1)]
    # some models return a bare JSON object
    cleaned = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict) and len(data) == count:
            return [str(data[str(i)]).strip() for i in range(1, count + 1)]
        if isinstance(data, list) and len(data) == count:
            return [str(x).strip() for x in data]
    except (json.JSONDecodeError, KeyError):
        pass
    return None


async def translate_batch(items: list[tuple[str, str, str]]) -> dict[str, str]:
    if load_settings().get("protocol") == "mock":
        out = {}
        for bid, text, _ctx in items:
            m = re.match(r"^(#{1,6}\s*)(.*)$", text, re.S)
            out[bid] = f"{m.group(1)}【演示译文】{m.group(2)}" if m else f"【演示译文】{text}"
        return out
    prompt = PROMPT.format(segments=_segments(items))
    raw = await llm.complete(
        "你是严谨的学术论文译者。", [{"role": "user", "content": prompt}], max_tokens=6000, no_thinking=True
    )
    if not raw.strip():
        raw = await llm.complete(
            "你是严谨的学术论文译者。", [{"role": "user", "content": prompt}], max_tokens=8000, no_thinking=True
        )
    parsed = parse_translation(raw, len(items))
    if parsed:
        return {bid: text for (bid, _, _), text in zip(items, parsed)}

    # fallback: translate one by one, preserving order
    out: dict[str, str] = {}
    for bid, text, _ctx in items:
        one = PROMPT.format(segments=f"<1>\n{text}\n</1>")
        raw_one = await llm.complete(
            "你是严谨的学术论文译者。", [{"role": "user", "content": one}], max_tokens=4000, no_thinking=True
        )
        parsed_one = parse_translation(raw_one, 1)
        if parsed_one:
            out[bid] = parsed_one[0]
        else:
            out[bid] = text
    return out


async def translate_blocks(paper_id: str, blocks: list[dict], skip_cached: bool = True) -> dict[str, str]:
    cache = load_cache(paper_id)
    result: dict[str, str] = {}
    pending: list[tuple[str, str, str]] = []
    prev_text = ""
    for b in blocks:
        if b.get("kind") in SKIP_KINDS or b.get("ut") or not b.get("text", "").strip():
            continue
        k = key(b["text"])
        if skip_cached and k in cache:
            result[b["id"]] = cache[k]
        else:
            # 附上一段结尾帮助模型衔接（跨段/跨页的半句开头），仅作上下文不输出
            ctx = prev_text[-160:] if prev_text else ""
            pending.append((b["id"], b["text"], ctx))
        prev_text = b["text"]

    for batch in batches(pending):
        out = await translate_batch(batch)
        for bid, text in out.items():
            result[bid] = text
            source = next(t for i, t, _ in batch if i == bid)
            # 回显（译文==原文）不缓存：多半是模型偶发抽风，缓存住会永久污染这篇论文
            if text.strip() != source.strip():
                cache[key(source)] = text
        save_cache(paper_id, cache)
    return result


def cached_map(paper_id: str, blocks: list[dict]) -> dict[str, str]:
    cache = load_cache(paper_id)
    return {b["id"]: cache[key(b["text"])] for b in blocks if key(b["text"]) in cache}

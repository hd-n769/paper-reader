import json
import re
from datetime import date, datetime
from pathlib import Path

import yaml

from .config import VAULT

SOURCES = VAULT / "10 Sources"
PAGE_RE = re.compile(r"<!--\s*page:\s*(\d+)\s*-->")
FM_RE = re.compile(r"^---\n(.*?)\n---\n?", re.S)


def jsonable(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [jsonable(v) for v in value]
    return value


def read_frontmatter(text: str) -> tuple[dict, str]:
    m = FM_RE.match(text)
    if not m:
        return {}, text
    try:
        data = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        data = {}
    return jsonable(data), text[m.end():]


def find_paper(paper_id: str) -> Path:
    folder = (SOURCES / paper_id).resolve()
    if SOURCES.resolve() not in folder.parents or not folder.is_dir():
        raise FileNotFoundError(paper_id)
    return folder


def note_path(folder: Path) -> Path:
    preferred = folder / f"{folder.name}.md"
    if preferred.exists():
        return preferred
    for p in folder.glob("*.md"):
        if p.name not in {"paper.md", "digest.md"}:
            return p
    raise FileNotFoundError(f"笔记不存在: {folder}")


def meta_path(folder: Path) -> Path:
    return folder / "meta.json"


def load_meta(folder: Path) -> dict:
    try:
        return json.loads(meta_path(folder).read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def list_papers() -> list[dict]:
    if not SOURCES.exists():
        return []
    papers = []
    for folder in sorted(SOURCES.iterdir(), reverse=True):
        if not folder.is_dir():
            continue
        try:
            note = note_path(folder)
        except FileNotFoundError:
            continue
        meta, _ = read_frontmatter(note.read_text("utf-8", "replace"))
        parse = (load_meta(folder).get("parse") or {})
        papers.append(
            {
                "id": folder.name,
                "title": meta.get("title") or folder.name,
                "title_zh": meta.get("title_zh") or "",
                "authors": meta.get("authors") or [],
                "published": str(meta.get("published") or ""),
                "arxiv": meta.get("arxiv") or "",
                "topics": meta.get("topic") or [],
                "type": meta.get("type") or "",
                "maturity": meta.get("maturity") or "",
                "status": meta.get("status") or "inbox",
                "relevance": meta.get("relevance"),
                "read_at": str(meta.get("read_at") or ""),
                "pages": parse.get("pages"),
                "quality": parse.get("quality"),
                "has_pdf": (folder / "paper.pdf").exists(),
            }
        )
    papers.sort(key=lambda p: (p["published"] or "", p["read_at"] or ""), reverse=True)
    return papers


def _clean_page_headers(text: str) -> str:
    lines = [line.rstrip() for line in text.splitlines()]
    removed = 0
    while lines and removed < 3:
        line = lines[0].strip()
        if not line:
            lines.pop(0)
            continue
        if re.match(r"^(?:#{1,6}\s*)?\d+\s+[A-Z]\.\s+[A-Za-z].*et al\.$", line) or re.match(
            r"^(?:#{1,6}\s*)?[A-Z][A-Za-z\-–— ,:]{8,}\s+\d+$", line
        ):
            lines.pop(0)
            removed += 1
            continue
        break
    return "\n".join(lines)


def _is_special_start(line: str) -> bool:
    s = line.lstrip()
    return bool(
        s.startswith(("#", "```", "$$", "|", "![", "<!--"))
        or re.match(r"^([-*+]|\d+\.)\s+", s)
    )


def parse_pages(md: str) -> list[tuple[int, str]]:
    md = re.sub(r"^<!--[^>]*-->\s*", "", md)
    parts = PAGE_RE.split(md)
    pages: list[tuple[int, str]] = []
    if len(parts) == 1:
        pages.append((1, parts[0]))
    else:
        # parts = [before, page, text, page, text...]
        for i in range(1, len(parts), 2):
            pages.append((int(parts[i]), parts[i + 1]))
    return [(n, _clean_page_headers(t)) for n, t in pages]


def _is_cross_page_continuation(prev: dict, cur: dict) -> bool:
    """页尾句子被 PDF 分页截断时，下一页第一段是半句话。判断当前块是否承接上一块。"""
    if cur["kind"] != "paragraph" or prev["kind"] != "paragraph":
        return False
    prev_text = prev["text"].rstrip()
    first = cur["text"].lstrip()
    if not prev_text or not first:
        return False
    if prev_text.endswith("-"):
        return True  # 连字符断词，如 produc-\ntivity
    # 双重信号都满足才合并，避免误合：上文无句末标点 + 下文以小写/数字开头
    ends_open = prev_text[-1] not in ".。!?？;；:：”\"')）】]"
    starts_lower = bool(re.match(r"^[a-z0-9(]", first))
    return ends_open and starts_lower


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _cjk_ratio(text: str) -> float:
    stripped = re.sub(r"\s+", "", text)
    if not stripped:
        return 0.0
    return len(CJK_RE.findall(stripped)) / len(stripped)


def is_untranslatable(text: str) -> bool:
    """作者行、邮箱行、人名列表这类块：翻译只会得到原文，不进翻译管线。"""
    t = text.strip()
    if not t:
        return True
    if len(EMAIL_RE.findall(t)) >= 2:
        return True
    if t.count("<sup>") >= 4:  # 上标密密麻麻的作者/机构行
        return True
    # 逗号分隔的大写人名列表，没有成句的小写英文（如 "Xiaokai Zhou, Qihang He, ..."）
    words = re.findall(r"[A-Za-z']+", t)
    if words:
        caps = sum(1 for w in words if w[0].isupper())
        has_sentence = re.search(r"[a-z]{3,}\s+[a-z]{3,}", t) is not None
        if not has_sentence and caps >= 6 and t.count(",") >= 3:
            return True
    return False


def merge_cross_page(blocks: list[dict]) -> list[dict]:
    out: list[dict] = []
    for b in blocks:
        if out and out[-1]["page"] != b["page"] and _is_cross_page_continuation(out[-1], b):
            prev_text = out[-1]["text"].rstrip()
            if prev_text.endswith("-"):
                out[-1]["text"] = prev_text[:-1] + b["text"].lstrip()
            else:
                out[-1]["text"] = prev_text + " " + b["text"].lstrip()
            continue
        out.append(b)
    return out


def parse_blocks(md: str) -> list[dict]:
    blocks: list[dict] = []
    for page, text in parse_pages(md):
        lines = text.splitlines()
        i = 0
        idx = 0
        while i < len(lines):
            line = lines[i]
            if not line.strip():
                i += 1
                continue
            start = i
            kind = "paragraph"
            s = line.lstrip()
            if "<!-- Start of picture text" in s:
                # pymupdf4llm 把 PDF 图片里的文字抽成 <!-- Start/End of picture text --> 块，
                # 通常是 q/e/r 之类的交互记录；单独成块并保留换行，否则是一团挤在一起的文字。
                rest = s.split("<!-- Start of picture text -->", 1)[-1]
                buf = [rest.strip()] if rest.strip() else []
                i += 1
                while i < len(lines):
                    ln = lines[i]
                    if "<!-- End of picture text" in ln:
                        head = ln.split("<!-- End of picture text")[0]
                        if head.strip():
                            buf.append(head.strip())
                        i += 1
                        break
                    buf.append(ln.strip())
                    i += 1
                body = "\n".join(x for x in buf if x).replace("<br>", "\n")
                body = re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()
                if body:
                    idx += 1
                    blocks.append(
                        {"id": f"p{page}-{idx}", "page": page, "kind": "figure_text", "level": 0, "text": body}
                    )
                continue
            if s.startswith("<!--"):
                i += 1
                continue
            if s.startswith("#"):
                kind = "heading"
                i += 1
            elif s.startswith("```"):
                kind = "code"
                i += 1
                while i < len(lines) and not lines[i].lstrip().startswith("```"):
                    i += 1
                i = min(i + 1, len(lines))
            elif s.startswith("$$"):
                kind = "math"
                i += 1
                while i < len(lines) and "$$" not in lines[i]:
                    i += 1
                i = min(i + 1, len(lines))
            elif s.startswith("|"):
                kind = "table"
                i += 1
                while i < len(lines):
                    if lines[i].lstrip().startswith("|"):
                        i += 1
                    elif not lines[i].strip() and i + 1 < len(lines) and lines[i + 1].lstrip().startswith("|"):
                        i += 1
                    else:
                        break
            elif s.startswith("!["):
                kind = "image"
                i += 1
            elif re.match(r"^([-*+]|\d+\.)\s+", s):
                kind = "list"
                i += 1
                while i < len(lines):
                    nxt = lines[i]
                    if not nxt.strip():
                        break
                    if _is_special_start(nxt) and not re.match(r"^([-*+]|\d+\.)\s+", nxt.lstrip()):
                        break
                    i += 1
            else:
                i += 1
                while i < len(lines) and lines[i].strip() and not _is_special_start(lines[i]):
                    i += 1

            body = "\n".join(lines[start:i]).strip()
            body = re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()
            if not body:
                continue
            idx += 1
            level = 0
            if kind == "heading":
                level = len(body) - len(body.lstrip("#"))
            blocks.append(
                {
                    "id": f"p{page}-{idx}",
                    "page": page,
                    "kind": kind,
                    "level": level,
                    "text": body,
                }
            )
    blocks = merge_cross_page(blocks)
    # 标题块（首个一级标题）和作者/邮箱行不进翻译管线（合并后再判定，避免漏判）
    if blocks and blocks[0]["kind"] == "heading" and blocks[0]["level"] == 1:
        blocks[0]["ut"] = True
    for b in blocks:
        if b["kind"] == "paragraph" and "ut" not in b and is_untranslatable(b["text"]):
            b["ut"] = True
    # 语言检测：整篇以中文为主 → 全文不翻译；混合文档按块跳过已是中文的块
    body_blocks = [b for b in blocks if b["kind"] not in ("code", "math", "image")]
    total = sum(len(re.sub(r"\s+", "", b["text"])) for b in body_blocks) or 1
    cjk = sum(len(CJK_RE.findall(b["text"])) for b in body_blocks)
    if cjk / total >= 0.25:
        for b in blocks:
            b["ut"] = True
    else:
        for b in body_blocks:
            if "ut" not in b and _cjk_ratio(b["text"]) >= 0.3:
                b["ut"] = True
    return blocks


def outline(blocks: list[dict]) -> list[dict]:
    out = []
    for b in blocks:
        if b["kind"] == "heading" and 1 <= b["level"] <= 3:
            text = re.sub(r"^#+\s*", "", b["text"]).strip().strip("*").strip()
            # 解析器偶尔会把行间公式识别成标题，过滤掉这类“标题”
            if "=" in text or sum(text.count(ch) for ch in "_Γγπ≤⪯→") >= 3:
                continue
            if not text:
                continue
            out.append({"id": b["id"], "text": text, "level": b["level"], "page": b["page"]})
    return out


def paper_detail(paper_id: str) -> dict:
    folder = find_paper(paper_id)
    note = note_path(folder)
    fm, body = read_frontmatter(note.read_text("utf-8", "replace"))
    pdf = folder / "paper.pdf"
    full = folder / "paper.md"
    md = full.read_text("utf-8", "replace") if full.exists() else body
    blocks = parse_blocks(md)
    return {
        "paper": {
            **fm,
            "topics": fm.get("topic") or [],
            "id": paper_id,
            "folder": str(folder),
            "has_pdf": pdf.exists(),
            "pdf_size": pdf.stat().st_size if pdf.exists() else 0,
            "meta": load_meta(folder),
            "body": body,
        },
        "blocks": blocks,
        "outline": outline(blocks),
    }


_CTX_CACHE: dict[tuple, tuple[str, str]] = {}


def paper_context(paper_id: str, limit: int = 60000) -> tuple[str, str]:
    folder = find_paper(paper_id)
    note = note_path(folder)
    full = folder / "paper.md"
    try:
        key = (
            str(full),
            full.stat().st_mtime_ns if full.exists() else 0,
            note.stat().st_mtime_ns if note.exists() else 0,
            limit,
        )
    except OSError:
        key = (str(full), 0, 0, limit)
    if key in _CTX_CACHE:
        return _CTX_CACHE[key]
    fm, _ = read_frontmatter(note.read_text("utf-8", "replace"))
    title = fm.get("title") or paper_id
    if full.exists():
        # 块号标注的全文：模型引用时可以精确到块（如 [p3-2]、范围 [p3-2..p3-4]），
        # 前端点击引用直接跳到对应块，比整页粒度具体得多
        parts = []
        for b in parse_blocks(full.read_text("utf-8", "replace")):
            t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "[图]", b["text"])
            parts.append(f"⟦{b['id']}⟧ {t}")
        text = "\n\n".join(parts)
    else:
        _, text = read_frontmatter(note_path(folder).read_text("utf-8", "replace"))
    if len(text) > limit:
        head = int(limit * 0.7)
        tail = limit - head
        text = text[:head] + "\n\n...[中间内容因长度省略]...\n\n" + text[-tail:]
    if len(_CTX_CACHE) > 24:
        _CTX_CACHE.clear()
    _CTX_CACHE[key] = (title, text)
    return title, text


def save_note_meta(paper_id: str, patch: dict) -> dict:
    folder = find_paper(paper_id)
    note = note_path(folder)
    text = note.read_text("utf-8", "replace")
    fm, body = read_frontmatter(text)
    fm.update(patch)
    dumped = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False).strip()
    note.write_text(f"---\n{dumped}\n---\n{body}", "utf-8")
    return fm

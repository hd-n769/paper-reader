import asyncio
import json
import re
import shutil
from datetime import date
from pathlib import Path

import httpx
import pymupdf
import pymupdf4llm
import yaml

from . import llm
from .config import VAULT, load_settings
from .vault import SOURCES, find_paper, load_meta, meta_path, note_path, read_frontmatter

ARXIV_NEW = re.compile(r"(\d{4}\.\d{4,5})(v\d+)?")
ARXIV_OLD = re.compile(r"([a-z\-]+(?:\.[A-Z]{2})?/\d{7})(v\d+)?")
UA = {"User-Agent": "paper-reader/0.1 (local research app)"}


def safe_title(title: str) -> str:
    """文件夹/笔记名与论文标题保持一致，仅替换文件系统和双链不允许的字符。"""
    t = re.sub(r"\s+", " ", title).strip()
    t = re.sub(r"[/\\\x00]", "-", t)
    for a, b in {"#": "＃", "[": "［", "]": "］", "|": "｜"}.items():
        t = t.replace(a, b)
    return t.strip(" .") or "Untitled"


def _zh_title(title: str) -> str:
    if re.search(r"[\u4e00-\u9fff]", title):
        return ""
    if load_settings().get("protocol") == "mock":
        return ""
    prompt = (
        "把下面的学术论文标题翻译成简洁、准确、自然的简体中文。"
        "只输出译文，不要引号，不要解释，不要保留 arXiv 编号：\n" + title
    )
    try:
        text = asyncio.run(
            llm.complete("你是严谨的学术翻译。", [{"role": "user", "content": prompt}], max_tokens=120, no_thinking=True)
        )
    except Exception:
        return ""
    text = text.strip().strip('"“”').strip()
    if not text or text.startswith("【演示") or len(text) > 120:
        return ""
    return text


def _find_existing(base_id: str) -> Path | None:
    if not SOURCES.exists():
        return None
    for folder in SOURCES.iterdir():
        if not folder.is_dir():
            continue
        meta = load_meta(folder)
        if str(meta.get("base_id") or "") == base_id or str(meta.get("arxiv") or "").startswith(base_id):
            return folder
        try:
            fm, _ = read_frontmatter(note_path(folder).read_text("utf-8", "replace"))
            if str(fm.get("arxiv") or "").startswith(base_id):
                return folder
        except (FileNotFoundError, OSError):
            continue
    return None


def slugify(text: str, limit: int = 120) -> str:
    text = re.sub(r"[^\w\s\u4e00-\u9fff\-]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return (text[:limit].rsplit(" ", 1)[0] if len(text) > limit else text) or "paper"


def _note_file(folder: Path) -> Path:
    return folder / f"{folder.name}.md"


def _is_complete(folder: Path) -> bool:
    # 网页导入没有 paper.pdf，fulltext + 笔记齐全即视为完整
    return (folder / "paper.md").exists() and _note_file(folder).exists()


def parse_target(target: str) -> tuple[str, str | None]:
    m = ARXIV_NEW.search(target) or ARXIV_OLD.search(target)
    if not m:
        raise ValueError(f"无法识别 arXiv ID：{target}")
    return m.group(1), m.group(2)


def fetch_arxiv_meta(base_id: str) -> dict:
    url = "https://export.arxiv.org/api/query"
    r = httpx.get(url, params={"id_list": base_id, "max_results": 1}, headers=UA, timeout=60, follow_redirects=True)
    r.raise_for_status()
    import xml.etree.ElementTree as ET

    ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(r.text)
    entry = root.find("a:entry", ns)
    if entry is None:
        raise RuntimeError(f"arXiv 未返回条目：{base_id}")

    def text(tag: str, prefix: str = "a") -> str:
        node = entry.find(f"{prefix}:{tag}", ns)
        return " ".join(node.text.split()) if node is not None and node.text else ""

    primary = entry.find("x:primary_category", ns)
    return {
        "base_id": base_id,
        "title": text("title"),
        "abstract": text("summary"),
        "authors": [a.find("a:name", ns).text.strip() for a in entry.findall("a:author", ns)],
        "published": text("published")[:10],
        "updated": text("updated")[:10],
        "arxiv_cats": [c.get("term") for c in entry.findall("a:category", ns)],
        "primary_cat": primary.get("term") if primary is not None else "",
        "comment": text("comment", "x"),
        "doi": text("doi", "x"),
    }


def download_pdf(base_id: str, version: str | None, dest: Path) -> None:
    url = f"https://arxiv.org/pdf/{base_id}{version or ''}"
    with httpx.stream("GET", url, headers=UA, timeout=180, follow_redirects=True) as r:
        r.raise_for_status()
        if "pdf" not in r.headers.get("content-type", "").lower():
            raise RuntimeError("arXiv 返回的不是 PDF，可能被限流，请稍后再试")
        with dest.open("wb") as f:
            for chunk in r.iter_bytes(1 << 16):
                f.write(chunk)
    if dest.stat().st_size < 50_000:
        raise RuntimeError("PDF 过小，下载可能失败")


def _quality(md: str, pages: int, folder: Path) -> dict:
    chars = len(md)
    headings = len(re.findall(r"^#{1,6} ", md, re.M))
    bad = md.count("\ufffd")
    flags = []
    if chars / max(pages, 1) < 500:
        flags.append("text-per-page-low")
    if bad > chars * 0.002:
        flags.append("replacement-chars")
    if headings < 3:
        flags.append("no-headings")
    figures = folder / "figures"
    return {
        "pages": pages,
        "chars": chars,
        "chars_per_page": round(chars / max(pages, 1)),
        "headings": headings,
        "replacement_chars": bad,
        "images": [str(p.relative_to(folder)) for p in figures.glob("*") if p.is_file()] if figures.exists() else [],
        "quality": "low" if flags else "ok",
        "flags": flags,
        "suggest_engine": "mineru" if flags else "",
    }


def parse_pdf(pdf: Path, folder: Path) -> dict:
    import os

    figures = folder / "figures"
    shutil.rmtree(figures, ignore_errors=True)
    figures.mkdir(parents=True, exist_ok=True)
    cwd = Path.cwd()
    try:
        os.chdir(folder)
        with pymupdf.open(pdf.name) as doc:
            pages = doc.page_count
            chunks = pymupdf4llm.to_markdown(
                doc,
                write_images=True,
                image_path="figures",
                image_format="png",
                dpi=150,
                page_chunks=True,
            )
    finally:
        os.chdir(cwd)

    parts = []
    for i, ch in enumerate(chunks, start=1):
        page = ch.get("metadata", {}).get("page_number", i)
        parts.append(f"<!-- page: {page} -->\n\n{ch.get('text', '').strip()}")
    md = "<!-- 自动解析生成，请勿手改 -->\n\n" + "\n\n".join(parts) + "\n"
    (folder / "paper.md").write_text(md, "utf-8")
    q = _quality(md, pages, folder)
    q["engine"] = "pymupdf4llm"
    return q


def parse_mineru(pdf: Path, folder: Path) -> dict:
    import subprocess
    import tempfile

    exe = shutil.which("mineru") or shutil.which("magic-pdf")
    if not exe:
        raise RuntimeError(
            "未安装 MinerU 命令行。先执行 `uv tool install 'mineru[core]'`，"
            "或用 MinerU.app 导出 Markdown 后在终端处理。"
        )
    out = Path(tempfile.mkdtemp(prefix="mineru-"))
    proc = subprocess.run(
        [exe, "-p", str(pdf), "-o", str(out), "-b", "pipeline"],
        capture_output=True,
        text=True,
        timeout=1800,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"MinerU 失败：{(proc.stderr or proc.stdout)[-500:]}")
    mds = sorted(out.rglob("*.md"))
    if not mds:
        raise RuntimeError("MinerU 未产出 Markdown")
    md = mds[0].read_text("utf-8", "replace")
    figures = folder / "figures"
    shutil.rmtree(figures, ignore_errors=True)
    figures.mkdir(parents=True, exist_ok=True)
    for img in mds[0].parent.rglob("*"):
        if img.is_file() and img.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            shutil.copy2(img, figures / img.name)
            md = md.replace(f"{img.parent.name}/{img.name}", f"figures/{img.name}")
            md = md.replace(f"./{img.name}", f"figures/{img.name}")
    md = "<!-- 自动解析生成（MinerU），请勿手改 -->\n\n" + md
    (folder / "paper.md").write_text(md, "utf-8")
    with pymupdf.open(pdf) as doc:
        pages = doc.page_count
    q = _quality(md, pages, folder)
    q["engine"] = "mineru"
    return q


def _write_note(folder: Path, fm: dict, body: str) -> None:
    note = _note_file(folder)
    note.write_text("---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False) + "---\n" + body, "utf-8")


def _base_fm(title: str, **extra) -> dict:
    fm = {
        "title": title,
        "title_zh": "",
        "authors": [],
        "published": date.today().isoformat(),
        "source_url": "",
        "type": "",
        "topic": [],
        "topic_secondary": [],
        "maturity": "",
        "status": "inbox",
        "relevance": None,
        "novelty": None,
        "actionable": None,
        "pdf": "[[paper.pdf]]",
        "fulltext": "[[paper.md]]",
        "concepts": [],
        "related": [],
        "read_at": None,
        "created": date.today().isoformat(),
    }
    fm.update(extra)
    return fm


def ingest_arxiv(target: str) -> str:
    base_id, version = parse_target(target)
    SOURCES.mkdir(parents=True, exist_ok=True)

    existing = _find_existing(base_id)
    if existing is not None:
        if _is_complete(existing):
            return existing.name
        # 上次导入中断会留下半成品目录；重试时清掉重建，避免“导入成功但打不开”
        shutil.rmtree(existing, ignore_errors=True)

    meta = fetch_arxiv_meta(base_id)
    title = meta["title"]
    name = safe_title(title)
    folder = SOURCES / name
    if folder.exists():
        folder = SOURCES / f"{name} ({base_id}{version or ''})"
    folder.mkdir(parents=True, exist_ok=False)
    download_pdf(base_id, version, folder / "paper.pdf")
    q = parse_pdf(folder / "paper.pdf", folder)
    arxiv_label = f"{base_id}{version or ''}"
    title_zh = _zh_title(title)
    fm = _base_fm(
        title,
        title_zh=title_zh,
        arxiv=arxiv_label,
        authors=meta["authors"],
        published=meta["published"],
        arxiv_cats=meta["arxiv_cats"],
        primary_cat=meta["primary_cat"],
        source_url=f"https://arxiv.org/abs/{arxiv_label}",
        parser=q["engine"],
    )
    abstract = meta.get("abstract", "")
    body = f"""# {title}

> [!info] 元信息
> {', '.join(meta['authors'][:4])} · {meta['published']} · {meta['primary_cat']} · [arXiv]({fm['source_url']})

## 摘要
{abstract}

## 我的批注
"""
    _write_note(folder, fm, body)
    meta_path(folder).write_text(
        json.dumps({**meta, "arxiv": arxiv_label, "title_zh": title_zh, "parse": q}, ensure_ascii=False, indent=2)
        + "\n",
        "utf-8",
    )
    return folder.name


def _norm_url(url: str) -> str:
    """归一化 URL 用于去重：去掉查询参数和锚点（OSS 签名链接每次不同）。"""
    from urllib.parse import urlsplit, urlunsplit

    u = urlsplit(url if re.match(r"^https?://", url, re.I) else "https://" + url)
    return urlunsplit((u.scheme.lower(), u.netloc.lower(), u.path.rstrip("/"), "", ""))


def ingest_url(url: str) -> str:
    """导入任意网页（博客/项目页/论文发布页）或直链 PDF：正文提取为 paper.md。"""
    import hashlib
    from urllib.parse import unquote, urlsplit

    import trafilatura

    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    norm = _norm_url(url)
    base_id = "web-" + hashlib.sha1(norm.encode()).hexdigest()[:12]

    SOURCES.mkdir(parents=True, exist_ok=True)
    existing = _find_existing(base_id)
    if existing is not None:
        if _is_complete(existing):
            return existing.name
        shutil.rmtree(existing, ignore_errors=True)

    try:
        r = httpx.get(url, headers=UA, timeout=90, follow_redirects=True)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise ValueError(f"抓取网页失败：{e}") from e

    ctype = r.headers.get("content-type", "").lower()
    if "pdf" in ctype:
        # 链接直接指向 PDF：走 PDF 解析
        import tempfile

        path_stem = unquote(Path(urlsplit(url).path).stem) or "Untitled"
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(r.content)
            tmp_path = Path(tmp.name)
        try:
            with pymupdf.open(tmp_path) as doc:
                title = (doc.metadata or {}).get("title") or path_stem
        finally:
            tmp_path.unlink(missing_ok=True)
        title = re.sub(r"\s+", " ", title).strip() or path_stem
        folder = SOURCES / safe_title(title)
        i = 2
        while folder.exists():
            folder = SOURCES / f"{safe_title(title)} ({i})"
            i += 1
        folder.mkdir(parents=True)
        (folder / "paper.pdf").write_bytes(r.content)
        q = parse_pdf(folder / "paper.pdf", folder)
        title_zh = _zh_title(title)
        fm = _base_fm(title, title_zh=title_zh, source_url=url, parser=q["engine"])
        body = f"""# {title}

> [!info] 元信息
> 来自 [网页 PDF]({url})

## 摘要

## 我的批注
"""
        _write_note(folder, fm, body)
        meta_path(folder).write_text(
            json.dumps({"base_id": base_id, "title": title, "title_zh": title_zh, "source_url": url, "parse": q}, ensure_ascii=False, indent=2) + "\n",
            "utf-8",
        )
        return folder.name

    html = r.text
    meta = trafilatura.extract_metadata(html, default_url=url)
    title = (getattr(meta, "title", None) or "").strip()
    if not title:
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        title = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    if not title:
        title = url.rstrip("/").rsplit("/", 1)[-1] or "Untitled"
    title = re.sub(r"\s*[|–—-]\s*[^|–—-]{0,40}$", "", title).strip() or title

    body_md = trafilatura.extract(
        html,
        url=url,
        output_format="markdown",
        include_links=True,
        include_formatting=True,
        favor_recall=True,
    )
    if not body_md or len(body_md) < 400:
        raise ValueError("未能从该网页提取到足够正文（可能是纯 JS 渲染页面），请换一篇或提供 PDF 链接")

    authors = [a.strip() for a in re.split(r"\s*(?:,|;| and )\s*", (getattr(meta, "author", "") or "")) if a.strip()][:12]
    published = (getattr(meta, "date", "") or "")[:10] or date.today().isoformat()

    name = safe_title(title)
    folder = SOURCES / name
    if folder.exists():
        folder = SOURCES / f"{name} ({base_id})"
    folder.mkdir(parents=True, exist_ok=False)

    md = "<!-- page: 1 -->\n\n" + body_md.strip() + "\n"
    (folder / "paper.md").write_text(md, "utf-8")
    q = _quality(md, 1, folder)
    q["engine"] = "web"
    # 网页正文提取不走 PDF 解析质量评估（无分页/无图表），避免误报"质量偏低"引导重解析
    q["quality"] = "ok"
    q["flags"] = []

    title_zh = _zh_title(title)
    fm = _base_fm(
        title,
        title_zh=title_zh,
        authors=authors,
        published=published,
        source_url=url,
        parser="web",
        pdf="",
    )
    body = f"""# {title}

> [!info] 元信息
> {'、'.join(authors[:4]) + ' · ' if authors else ''}{published} · [原文链接]({url})

## 我的批注
"""
    _write_note(folder, fm, body)
    meta_path(folder).write_text(
        json.dumps(
            {
                "base_id": base_id,
                "title": title,
                "title_zh": title_zh,
                "authors": authors,
                "published": published,
                "source_url": url,
                "parse": q,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        "utf-8",
    )
    return folder.name


def ingest_target(target: str) -> str:
    """统一入口：arXiv ID/链接走 arXiv，普通网页走网页抓取。"""
    t = target.strip()
    if re.match(r"^https?://", t, re.I) and not re.search(r"arxiv\.org", t, re.I):
        return ingest_url(t)
    try:
        return ingest_arxiv(t)
    except ValueError:
        if re.match(r"^https?://", t, re.I):
            return ingest_url(t)
        raise


def ingest_upload(filename: str, data: bytes) -> str:
    if not data.startswith(b"%PDF"):
        raise ValueError("只支持 PDF 文件")
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(data)
        tmp_path = Path(tmp.name)
    try:
        with pymupdf.open(tmp_path) as doc:
            title = (doc.metadata or {}).get("title") or Path(filename).stem
            pages = doc.page_count
    finally:
        tmp_path.unlink(missing_ok=True)

    name = safe_title(title)
    folder = SOURCES / name
    i = 2
    while folder.exists():
        folder = SOURCES / f"{name} ({i})"
        i += 1
    folder.mkdir(parents=True)
    (folder / "paper.pdf").write_bytes(data)
    q = parse_pdf(folder / "paper.pdf", folder)
    q["uploaded_at"] = date.today().isoformat()

    title_zh = _zh_title(title)
    fm = _base_fm(title, title_zh=title_zh, parser=q["engine"])
    body = f"""# {title}

> [!info] 元信息
> 上传于 {date.today().isoformat()} · {pages} 页

## 一句话结论

## 我的批注
"""
    _write_note(folder, fm, body)
    meta_path(folder).write_text(
        json.dumps({"title": title, "title_zh": title_zh, "pages": pages, "parse": q}, ensure_ascii=False, indent=2)
        + "\n",
        "utf-8",
    )
    return folder.name


def reparse(paper_id: str, engine: str = "pymupdf") -> dict:
    folder = find_paper(paper_id)
    pdf = folder / "paper.pdf"
    if not pdf.exists():
        raise FileNotFoundError("缺少 paper.pdf")
    if engine == "mineru":
        q = parse_mineru(pdf, folder)
    else:
        q = parse_pdf(pdf, folder)
    meta = load_meta(folder)
    meta["parse"] = q
    meta_path(folder).write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", "utf-8")
    return q

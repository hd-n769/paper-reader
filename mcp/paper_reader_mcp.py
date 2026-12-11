#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "mcp>=1.2,<2",
#   "httpx>=0.28",
# ]
# ///
"""Paper Reader MCP server.

Exposes the local Paper Reader library to the OpenCode harness:
list/search papers, read paper text, import arXiv, inspect metadata.
The web service must be running: ./start.sh (default http://127.0.0.1:8787).
"""

import json
import os
import urllib.parse

import httpx
from mcp.server.fastmcp import FastMCP

BASE = os.environ.get("PAPER_READER_URL", "http://127.0.0.1:8787").rstrip("/")
mcp = FastMCP("paper-reader")


def _get(path: str, timeout: float = 60) -> dict:
    try:
        r = httpx.get(BASE + path, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(
            f"无法连接 Paper Reader ({BASE})：{e}. 请先运行 ~/通用项目/Projects/paper-reader/start.sh"
        ) from e


@mcp.tool()
def list_papers() -> str:
    """List all papers in the local Obsidian paper library with id, title, title_zh, authors, topics, status, pages."""
    data = _get("/api/papers")
    return json.dumps(data.get("papers", []), ensure_ascii=False, indent=2)


@mcp.tool()
def search_library(query: str) -> str:
    """Search the local paper library by title, Chinese title, author, topic or arXiv id."""
    q = query.strip().lower()
    papers = _get("/api/papers").get("papers", [])
    hits = [
        p
        for p in papers
        if q
        in " ".join(
            [
                str(p.get("title", "")),
                str(p.get("title_zh", "")),
                str(p.get("arxiv", "")),
                " ".join(p.get("authors") or []),
                " ".join(p.get("topics") or []),
            ]
        ).lower()
    ]
    return json.dumps(hits, ensure_ascii=False, indent=2)


@mcp.tool()
def get_paper(paper_id: str) -> str:
    """Get one paper's metadata, abstract/body and table of contents. paper_id comes from list_papers/search_library."""
    data = _get("/api/papers/" + urllib.parse.quote(paper_id, safe=""))
    paper = data["paper"]
    return json.dumps(
        {
            "id": paper.get("id"),
            "title": paper.get("title"),
            "title_zh": paper.get("title_zh"),
            "authors": paper.get("authors"),
            "published": paper.get("published"),
            "arxiv": paper.get("arxiv"),
            "topics": paper.get("topics") or paper.get("topic"),
            "status": paper.get("status"),
            "pages": (paper.get("meta") or {}).get("parse", {}).get("pages"),
            "quality": (paper.get("meta") or {}).get("parse", {}).get("quality"),
            "abstract_note": paper.get("body", "")[:4000],
            "outline": data.get("outline", []),
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
def read_paper(paper_id: str, page_start: int = 1, page_end: int = 999, max_chars: int = 40000) -> str:
    """Read parsed paper text between page_start and page_end. Page numbers refer to the PDF pages shown in the reader."""
    data = _get("/api/papers/" + urllib.parse.quote(paper_id, safe=""))
    parts = []
    size = 0
    for block in data.get("blocks", []):
        page = int(block.get("page") or 1)
        if page < page_start or page > page_end:
            continue
        text = f"[p.{page}] {block.get('text', '')}"
        if size + len(text) > max_chars:
            parts.append("\n...[truncated by max_chars]")
            break
        parts.append(text)
        size += len(text)
    return "\n\n".join(parts) or "该页范围内没有可读文本。"


@mcp.tool()
def import_arxiv(target: str) -> str:
    """Import a paper into the local library from an arXiv URL/id, an arbitrary web page (blog/project release page), or a direct PDF URL. Downloads/parses to Markdown and creates a Chinese title. May take 10-60 seconds."""
    try:
        r = httpx.post(BASE + "/api/ingest", json={"target": target}, timeout=600)
        r.raise_for_status()
        return json.dumps(r.json(), ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"导入失败：{e}") from e


if __name__ == "__main__":
    mcp.run()

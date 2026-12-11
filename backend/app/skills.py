"""技能管理：从对话生成技能草稿（P1）+ 纠错回流补丁（P3）。

设计原则（参考 Hermes Agent 的 skill_manage，但收窄为人工审核门控）：
- 草稿写入 SKILLs/_drafts/，不进入 OpenCode 扫描目录，审核后一键启用（移动 + 建软链）；
- 修正补丁用旧文/新文精确替换（不用 LLM 产 diff），应用前预览，应用前自动备份；
- 论文内容是不可信输入：草稿和补丁都必须人工在 UI 上确认才会生效。
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from . import llm

SKILLS_DIR = Path("~/通用项目/SKILLs").expanduser()
DRAFTS_DIR = SKILLS_DIR / "_drafts"
HARNESS_SKILLS = Path("~/.config/opencode/skills").expanduser()

SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,49}$")


def _read_skill(path: Path) -> str:
    return (path / "SKILL.md").read_text("utf-8")


def _split_frontmatter(text: str) -> tuple[str, str]:
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.S)
    if not m:
        return "", text
    return m.group(1), text[m.end():]


def list_skills() -> list[dict]:
    out = []
    if not SKILLS_DIR.exists():
        return out
    for d in sorted(SKILLS_DIR.iterdir()):
        if not d.is_dir() or d.name.startswith("_"):
            continue
        f = d / "SKILL.md"
        if not f.exists():
            continue
        fm, _ = _split_frontmatter(f.read_text("utf-8"))
        name = ""
        desc = ""
        for line in fm.splitlines():
            if line.startswith("name:"):
                name = line[5:].strip()
            elif line.startswith("description:"):
                desc = line[12:].strip()
        out.append({"slug": d.name, "name": name or d.name, "description": desc, "installed": True})
    if DRAFTS_DIR.exists():
        for d in sorted(DRAFTS_DIR.iterdir()):
            f = d / "SKILL.md"
            if d.is_dir() and f.exists():
                fm, _ = _split_frontmatter(f.read_text("utf-8"))
                out.append({"slug": d.name, "name": d.name, "description": "", "installed": False})
    return out


def _tokens(text: str) -> set[str]:
    text = text.lower()
    words = set(re.findall(r"[a-z]{3,}", text))
    cjk = set(re.findall(r"[\u4e00-\u9fff]{2}", text))
    return words | cjk


def similar_skills(content: str) -> list[dict]:
    base = _tokens(content)
    hits = []
    for s in list_skills():
        if not s["installed"]:
            continue
        other = _tokens(s["name"] + " " + s["description"])
        if not other:
            continue
        j = len(base & other) / max(1, len(base | other))
        if j >= 0.12:
            hits.append({"slug": s["slug"], "name": s["name"], "similarity": round(j, 2)})
    return sorted(hits, key=lambda x: -x["similarity"])[:3]


DRAFT_PROMPT = """你是技能库维护者。把下面这段论文问答对话沉淀成一个可复用的 OpenCode SKILL.md。

要求：
1. 只沉淀「非平凡、可复用」的方法论（分析套路、输出结构、避坑点），不要沉淀这次论文的具体内容；
2. 格式严格如下：
---
name: <小写英文连字符 slug，如 paper-experiment-audit>
description: <一句话说明做什么 + 一句触发词，如「审计论文实验设计…。触发词：实验审计、复现检查」>
---
# <中文标题>

## 何时使用
## 步骤
1. …
## 避坑
- …
## 验证
- …

3. 步骤要具体可执行，包含工具/接口名（如 paper-reader MCP、GET /api/papers）；不要写空话；
4. 不要包含任何论文原文大段引用、密钥、个人隐私；
5. 直接输出完整的 SKILL.md 内容，不要代码块包裹，不要额外解释。"""


def draft_from_conversation(messages: list[dict], hint: str = "") -> dict:
    convo = []
    for m in messages[-20:]:
        role = "用户" if m.get("role") == "user" else "助手"
        convo.append(f"{role}: {(m.get('content') or '')[:3000]}")
    body = "\n\n".join(convo)[:20000]
    prompt = DRAFT_PROMPT + (f"\n\n用户补充说明：{hint}" if hint else "") + f"\n\n对话：\n{body}"
    raw = llm_complete_sync(prompt)
    content = raw.strip()
    if content.startswith("```"):
        content = re.sub(r"^```[a-z]*\n|```$", "", content, flags=re.M).strip()
    m = re.search(r"^---\n(.*?)\n---\n", content, re.S)
    name = ""
    if m:
        for line in m.group(1).splitlines():
            if line.startswith("name:"):
                name = line[5:].strip().strip('"').strip("'")
    if not SLUG_RE.match(name or ""):
        name = "paper-skill-" + datetime.now().strftime("%m%d%H%M")
    draft_dir = DRAFTS_DIR / name
    draft_dir.mkdir(parents=True, exist_ok=True)
    (draft_dir / "SKILL.md").write_text(content, "utf-8")
    meta = {
        "created": datetime.now().isoformat(timespec="seconds"),
        "from": "paper-reader conversation",
        "similar": similar_skills(content),
    }
    (draft_dir / "draft.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")
    return {"slug": name, "path": str(draft_dir / "SKILL.md"), "similar": meta["similar"]}


def llm_complete_sync(prompt: str) -> str:
    """在同步端点里跑异步 LLM。"""
    import asyncio

    return asyncio.run(
        llm.complete("你是技能库维护者，只输出要求的文件内容。", [{"role": "user", "content": prompt}], max_tokens=3000, no_thinking=True)
    )


def activate_draft(slug: str) -> dict:
    if not SLUG_RE.match(slug):
        raise ValueError("非法技能名")
    src = DRAFTS_DIR / slug
    if not (src / "SKILL.md").exists():
        raise FileNotFoundError(slug)
    dst = SKILLS_DIR / slug
    if dst.exists():
        raise FileExistsError(slug)
    shutil.move(str(src), str(dst))
    # 建立 OpenCode 软链（已存在则跳过）
    link = HARNESS_SKILLS / slug
    if HARNESS_SKILLS.exists() and not link.exists():
        link.symlink_to(dst)
    return {"slug": slug, "path": str(dst), "linked": link.exists()}


PATCH_PROMPT = """你是技能库维护者。下面是一份 SKILL.md 和用户对助手的一次纠正/新要求。
请生成最小的修改补丁：用「旧文精确替换为新文」的方式表达（类似字符串 patch）。

要求：
- 只改需要改的地方，1–3 处；每处 old 必须是 SKILL.md 中逐字存在的连续文本（含换行）；
- new 是替换后的文本；不要输出 diff、不要输出解释；
- 只输出严格 JSON：{{"patches": [{{"old": "...", "new": "..."}}]}}

用户的要求：
{instruction}

SKILL.md 原文：
{content}"""


def _parse_patches(raw: str) -> list[dict]:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\n|```$", "", text, flags=re.M).strip()
    data = json.loads(text)
    patches = data.get("patches") or []
    return [p for p in patches if isinstance(p, dict) and p.get("old") and p.get("new") is not None]


def propose_patch(slug: str, instruction: str) -> dict:
    path = SKILLS_DIR / slug / "SKILL.md"
    if not path.exists():
        raise FileNotFoundError(slug)
    content = path.read_text("utf-8")
    prompt = PATCH_PROMPT.format(instruction=instruction, content=content)
    raw = llm_complete_sync(prompt)
    try:
        patches = _parse_patches(raw)
    except (json.JSONDecodeError, ValueError):
        return {"patches": [], "error": "模型没有返回合法 JSON，请换个说法重试"}
    valid = []
    for p in patches[:3]:
        if p["old"] in content:
            valid.append({"old": p["old"], "new": p["new"]})
    return {"patches": valid, "error": None if valid else "补丁未匹配到原文，请换个说法重试"}


def apply_patch(slug: str, patches: list[dict]) -> dict:
    if not SLUG_RE.match(slug):
        raise ValueError("非法技能名")
    path = SKILLS_DIR / slug / "SKILL.md"
    if not path.exists():
        raise FileNotFoundError(slug)
    content = path.read_text("utf-8")
    for p in patches:
        old, new = p.get("old", ""), p.get("new", "")
        if not old or old not in content:
            raise ValueError("补丁与当前文件不匹配，请重新生成")
        content = content.replace(old, new, 1)
    backup = SKILLS_DIR / "_drafts" / f"{slug}-{datetime.now().strftime('%m%d%H%M%S')}.bak.md"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_text(path.read_text("utf-8"), "utf-8")
    path.write_text(content, "utf-8")
    return {"slug": slug, "backup": str(backup), "patches": len(patches)}

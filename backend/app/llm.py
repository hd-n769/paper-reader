import asyncio
import json
from typing import AsyncIterator

import httpx

from .config import load_settings


class LLMError(RuntimeError):
    pass


def endpoints(settings: dict) -> tuple[str, dict]:
    protocol = settings.get("protocol", "openai")
    base = (settings.get("base_url") or "").rstrip("/")
    key = settings.get("api_key") or ""
    if protocol == "anthropic":
        url = base if base.endswith("/messages") else (base + "/messages" if base.endswith("/v1") else base + "/v1/messages")
        headers = {
            "content-type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        }
        return url, headers
    url = base if base.endswith("/chat/completions") else (base + "/chat/completions" if base.endswith("/v1") else base + "/v1/chat/completions")
    headers = {"content-type": "application/json", "authorization": f"Bearer {key}"}
    return url, headers


def _no_thinking_model(settings: dict) -> bool:
    model = (settings.get("model") or "").lower()
    return any(k in model for k in ("qwen3", "qwq", "reasoner", "thinking"))


def _payload(
    settings: dict,
    messages: list[dict],
    system: str | None,
    max_tokens: int,
    stream: bool,
    no_thinking: bool = False,
) -> dict:
    if settings.get("protocol") == "anthropic":
        body = {
            "model": settings.get("model"),
            "max_tokens": max_tokens,
            "temperature": settings.get("temperature", 0.2),
            "messages": messages,
            "stream": stream,
        }
        if system:
            body["system"] = system
        return body
    msgs = ([{"role": "system", "content": system}] if system else []) + messages
    body = {
        "model": settings.get("model"),
        "messages": msgs,
        "temperature": settings.get("temperature", 0.2),
        "max_tokens": max_tokens,
        "stream": stream,
    }
    # Qwen3 / 推理模型默认会先生成一大段 reasoning，长段落翻译会把 token 预算吃光，
    # 导致 content 为空。vLLM 兼容网关用 chat_template_kwargs 关掉思考链。
    if no_thinking and _no_thinking_model(settings):
        body["chat_template_kwargs"] = {"enable_thinking": False}
    return body


def _extract_text(data: dict) -> str:
    if "choices" in data:
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        content = msg.get("content")
        if isinstance(content, list):
            return "".join(p.get("text", "") for p in content if isinstance(p, dict))
        return content or ""
    if "content" in data and isinstance(data["content"], list):
        return "".join(p.get("text", "") for p in data["content"] if isinstance(p, dict) and p.get("type") == "text")
    return ""


async def complete(system: str, messages: list[dict], max_tokens: int = 2000, no_thinking: bool = False) -> str:
    settings = load_settings()
    protocol = settings.get("protocol", "openai")
    if protocol == "mock":
        last = messages[-1]["content"] if messages else ""
        return "【演示模式】已收到：" + str(last)[:120] + "\n\n配置真实模型后，这里会返回真实结果。"
    if not settings.get("base_url") or not settings.get("model"):
        raise LLMError("尚未配置模型：请打开右上角“模型设置”填写 Base URL、模型名和 API Key。")

    url, headers = endpoints(settings)
    convo = list(messages)
    parts: list[str] = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=20)) as client:
        for _round in range(3):
            body = _payload(settings, convo, system, max_tokens, False, no_thinking)
            try:
                r = await client.post(url, headers=headers, json=body)
            except httpx.HTTPError as e:
                raise LLMError(f"连接模型服务失败：{e}") from e
            if r.status_code >= 400:
                detail = r.text[:300]
                raise LLMError(f"模型返回 {r.status_code}：{detail}")
            try:
                data = r.json()
            except json.JSONDecodeError as e:
                raise LLMError("无法解析模型响应") from e
            text = _extract_text(data)
            parts.append(text)
            finish = (data.get("choices") or [{}])[0].get("finish_reason") if "choices" in data else None
            if finish != "length" or not text:
                break
            # 截断续写：翻译长批次也能拿完整结果
            convo = convo + [
                {"role": "assistant", "content": text},
                {"role": "user", "content": "你的输出因长度限制被截断了。从中断处直接继续，不要重复已有内容，不要任何解释。"},
            ]
    return "".join(parts)


async def stream(
    system: str,
    messages: list[dict],
    max_tokens: int = 3000,
    no_thinking: bool = False,
    max_rounds: int = 3,
) -> AsyncIterator[str]:
    settings = load_settings()
    protocol = settings.get("protocol", "openai")
    if protocol == "mock":
        text = "【演示模式】这是本地占位回答。请在右上角“模型设置”中配置 OpenAI 兼容或 Anthropic 兼容服务，之后这里会基于论文真实作答。"
        for i in range(0, len(text), 6):
            await asyncio.sleep(0.02)
            yield text[i : i + 6]
        return
    if not settings.get("base_url") or not settings.get("model"):
        raise LLMError("尚未配置模型：请打开右上角“模型设置”。")

    url, headers = endpoints(settings)
    convo = list(messages)
    for _round in range(max_rounds):
        body = _payload(settings, convo, system, max_tokens, True, no_thinking)
        finish = None
        collected: list[str] = []
        # 临时调试：记录每轮轮次、提示长度、finish_reason
        try:
            from .config import DATA
            _plen = sum(len(m.get("content") or "") for m in convo) + len(system or "")
            (DATA / "llm_debug.log").open("a", encoding="utf-8").write(
                f"[stream] round={_round + 1} prompt_chars={_plen} max_tokens={max_tokens}\n"
            )
        except Exception:
            pass
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=20)) as client:
                async with client.stream("POST", url, headers=headers, json=body) as r:
                    if r.status_code >= 400:
                        detail = (await r.aread())[:300].decode("utf-8", "replace")
                        raise LLMError(f"模型返回 {r.status_code}：{detail}")
                    async for line in r.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            obj = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if protocol == "anthropic":
                            if obj.get("type") == "content_block_delta":
                                text = (obj.get("delta") or {}).get("text")
                                if text:
                                    collected.append(text)
                                    yield text
                            if obj.get("type") == "message_delta":
                                finish = obj.get("delta", {}).get("stop_reason") or finish
                        else:
                            choice = (obj.get("choices") or [{}])[0]
                            delta = choice.get("delta") or {}
                            text = delta.get("content")
                            if text:
                                collected.append(text)
                                yield text
                            if choice.get("finish_reason"):
                                finish = choice["finish_reason"]
        except httpx.HTTPError as e:
            raise LLMError(f"连接模型服务失败：{e}") from e
        try:
            from .config import DATA
            (DATA / "llm_debug.log").open("a", encoding="utf-8").write(
                f"[stream] round done finish={finish} got_chars={len(''.join(collected))}\n"
            )
        except Exception:
            pass
        if finish != "length" or not collected:
            return
        # 输出被 max_tokens 截断：带上已有内容让模型接着写，避免半句话戛然而止
        partial = "".join(collected)
        convo = convo + [
            {"role": "assistant", "content": partial},
            {"role": "user", "content": "你的输出因长度限制被截断了。从中断处直接继续，不要重复已有内容，不要重新开头，也不要任何解释。"},
        ]


async def test_connection() -> dict:
    await complete("You are a health check.", [{"role": "user", "content": "Reply with OK."}], max_tokens=8)
    return {"ok": True}

import { useEffect, useRef, useState } from "react";
import { Loader2, Send, Square, X, Zap } from "lucide-react";
import { streamChat } from "../api";
import type { ChatMsg, CitationTarget, Quote } from "../types";
import Markdown from "./Markdown";

type Props = {
  paperId: string;
  quote: Quote;
  x: number;
  y: number;
  onClose: () => void;
  onCitation?: (target: CitationTarget) => void;
};

/**
 * 快问：划选文字旁的独立小聊窗。
 * 上下文 = 论文全文 + 选中的引用 + 主助手最近对话（静默注入，不展示）；
 * 它自己的问答不写回主助手，两边互不污染。
 */
export default function QuickAsk({ paperId, quote, x, y, onClose, onCitation }: Props) {
  const storageKey = `pr-quick:${paperId}`;
  const [msgs, setMsgs] = useState<ChatMsg[]>(() => {
    try {
      return JSON.parse(localStorage.getItem(storageKey) || "[]");
    } catch {
      return [];
    }
  });
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    localStorage.setItem(storageKey, JSON.stringify(msgs.slice(-30)));
  }, [msgs, storageKey]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [msgs, streaming]);

  useEffect(() => {
    const t = setTimeout(() => taRef.current?.focus(), 60);
    return () => clearTimeout(t);
  }, []);

  // 主助手最近对话作为静默上下文（只读，不展示，也不会被本窗口改写）
  const readMainHistory = (): ChatMsg[] => {
    try {
      const main = JSON.parse(localStorage.getItem(`pr-chat:${paperId}`) || "[]") as ChatMsg[];
      return main
        .filter((m) => m.content?.trim() && m.content !== "（已停止）" && !m.content.startsWith("⚠️"))
        .slice(-6);
    } catch {
      return [];
    }
  };

  const send = async () => {
    const content = input.trim();
    if (!content || streaming) return;
    const mini = [...msgs, { role: "user" as const, content }];
    // 静默注入主助手最近 6 条，让快问知道你们聊过什么
    const silent = readMainHistory().map((m) => ({ ...m, content: `[此前主对话·仅供参考] ${m.content}` }));
    setMsgs([...mini, { role: "assistant", content: "" }]);
    setInput("");
    setStreaming(true);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamChat(
        paperId,
        [...silent, ...mini],
        [quote],
        {
          signal: controller.signal,
          onDelta: (delta) => {
            setMsgs((prev) => {
              const next = [...prev];
              const last = next[next.length - 1];
              next[next.length - 1] = { ...last, content: last.content + delta };
              return next;
            });
          },
          onError: (message) => {
            setMsgs((prev) => {
              const next = [...prev];
              const last = next[next.length - 1];
              next[next.length - 1] = {
                ...last,
                content: (last.content ? last.content + "\n\n" : "") + "⚠️ " + message,
              };
              return next;
            });
          },
        },
        "chat",
      );
    } catch (e: any) {
      if (e?.name !== "AbortError") {
        setMsgs((prev) => {
          const next = [...prev];
          const last = next[next.length - 1];
          next[next.length - 1] = { ...last, content: last.content + `\n\n⚠️ ${e.message || e}` };
          return next;
        });
      }
    } finally {
      setStreaming(false);
      abortRef.current = null;
    }
  };

  const left = Math.max(12, Math.min(x - 40, window.innerWidth - 404));
  const top = Math.max(12, Math.min(y + 14, window.innerHeight - 540));

  return (
    <div className="quick-ask" style={{ left, top }}>
      <div className="qa-head">
        <span className="qa-title">
          <Zap size={14} /> 快问 · 独立上下文
        </span>
        <button className="qa-close" onClick={onClose} title="关闭">
          <X size={14} />
        </button>
      </div>
      <div className="qa-quote" title={quote.text}>
        {quote.page ? <b>p.{quote.page}</b> : null} {quote.text.slice(0, 110)}
        {quote.text.length > 110 ? "…" : ""}
      </div>
      <div className="qa-scroll" ref={scrollRef}>
        {msgs.length === 0 && (
          <div className="qa-empty">针对选中内容直接提问；不会影响主助手对话，主对话内容会静默作为背景。</div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`qa-msg ${m.role}`}>
            {m.role === "assistant" ? (
              m.content ? (
                <Markdown paperId={paperId} compact onCitation={onCitation}>
                  {m.content}
                </Markdown>
              ) : (
                <span className="typing">
                  <Loader2 size={13} className="spin" /> 思考中…
                </span>
              )
            ) : (
              m.content
            )}
          </div>
        ))}
      </div>
      <div className="qa-composer">
        <textarea
          ref={taRef}
          rows={2}
          value={input}
          placeholder="就这段内容提问…"
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send();
            }
          }}
        />
        {streaming ? (
          <button
            className="qa-send stop"
            onClick={() => {
              abortRef.current?.abort();
              abortRef.current = null;
              setStreaming(false);
            }}
            title="停止"
          >
            <Square size={13} />
          </button>
        ) : (
          <button className="qa-send" onClick={() => void send()} disabled={!input.trim()} title="发送">
            <Send size={13} />
          </button>
        )}
      </div>
    </div>
  );
}

import { useEffect, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent } from "react";
import {
  Bot,
  Loader2,
  Quote as QuoteIcon,
  Send,
  Settings2,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { streamChat } from "../api";
import type { ChatMsg, Quote, Settings } from "../types";
import Markdown from "./Markdown";

type Props = {
  paperId: string;
  title: string;
  quotes: Quote[];
  onRemoveQuote: (index: number) => void;
  onClearQuotes: () => void;
  open: boolean;
  onClose: () => void;
  settings: Settings | null;
  onOpenSettings: () => void;
  onJumpToPage?: (page: number) => void;
  width?: number;
  onResize?: (width: number) => void;
  /** Reader 里点“读完”时递增，触发理解度考核 */
  quizTrigger?: number;
};

const QUIZ_OPENING =
  "我已通读这篇论文，现在开始理解度考核：请从论文内容提炼 3–5 道核心问题逐一考我（一次只问一道）。我作答后请判定对错；答错或不完整时给出正确答案并标注论文中的具体位置（[p.N] / §X / Table N）。";

const SUGGESTIONS = [
  "这篇论文的核心贡献是什么？用三句话说明。",
  "解释一下 completion-aware authorization 的判定过程。",
  "它的实验设计和证据边界有什么问题？",
  "如果我要在工程里落地，最小实现是什么？",
];

export default function AiSidebar({
  paperId,
  title,
  quotes,
  onRemoveQuote,
  onClearQuotes,
  open,
  onClose,
  settings,
  onOpenSettings,
  onJumpToPage,
  width,
  onResize,
  quizTrigger,
}: Props) {
  const storageKey = `pr-chat:${paperId}`;
  const [messages, setMessages] = useState<ChatMsg[]>(() => {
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
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  const dragInfo = useRef<{ startX: number; startW: number } | null>(null);
  const [resizing, setResizing] = useState(false);
  // 对话内划选浮层：选中 AI 回答的一部分 → 引用到输入框 / 复制
  const [selPopup, setSelPopup] = useState<{ x: number; y: number; text: string } | null>(null);
  // 理解度考核模式：点“读完”触发，会话保持，可手动退出
  const [quizMode, setQuizMode] = useState(false);
  const quizModeRef = useRef(false);
  const quizBusy = useRef(false);

  useEffect(() => {
    if (!quizTrigger || quizTrigger <= 0 || quizBusy.current) return;
    quizBusy.current = true;
    quizModeRef.current = true;
    setQuizMode(true);
    void send(
      "我已通读这篇论文，现在开始理解度考核：请从论文内容提炼 3–5 道核心问题逐一考我（一次只问一道）。我作答后请判定对错；答错或不完整时给出正确答案并标注论文中的具体位置（[p.N] / §X / Table N）。",
    );
  }, [quizTrigger]);

  const clearSelPopup = () => setSelPopup(null);

  const onMouseUp = () => {
    const sel = window.getSelection();
    const text = sel?.toString().trim() ?? "";
    if (!sel || sel.isCollapsed || !text) {
      clearSelPopup();
      return;
    }
    const range = sel.getRangeAt(0);
    // 只在 AI 回答里生效，且必须是本面板内的选区
    const msg = range.startContainer.parentElement?.closest(".msg.assistant");
    if (!msg || !msg.contains(range.endContainer.parentElement) || !panelRef.current?.contains(msg)) {
      clearSelPopup();
      return;
    }
    const panelRect = panelRef.current.getBoundingClientRect();
    const rect = range.getBoundingClientRect();
    setSelPopup({
      x: Math.min(Math.max(8, rect.left - panelRect.left), panelRect.width - 150),
      y: rect.bottom - panelRect.top + 6,
      text: text.slice(0, 2000),
    });
  };

  const quoteSelection = () => {
    if (!selPopup) return;
    const quoted = `> ${selPopup.text.replace(/\n+/g, "\n> ")}`;
    setInput((prev) => (prev.trim() ? `${prev.trimEnd()}\n\n${quoted}\n\n` : `${quoted}\n\n`));
    clearSelPopup();
    window.getSelection()?.removeAllRanges();
    window.setTimeout(() => textareaRef.current?.focus(), 0);
  };

  const copySelection = async () => {
    if (selPopup) await navigator.clipboard.writeText(selPopup.text).catch(() => {});
    clearSelPopup();
    window.getSelection()?.removeAllRanges();
  };

  const startResize = (e: ReactPointerEvent<HTMLDivElement>) => {
    dragInfo.current = { startX: e.clientX, startW: width ?? 384 };
    setResizing(true);
    document.body.classList.add("col-resizing");
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      /* 合成事件/旧内核下可能失败，忽略 */
    }
  };
  const moveResize = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!dragInfo.current) return;
    const w = Math.min(720, Math.max(280, dragInfo.current.startW + (dragInfo.current.startX - e.clientX)));
    onResize?.(w);
  };
  const endResize = (e: ReactPointerEvent<HTMLDivElement>) => {
    dragInfo.current = null;
    setResizing(false);
    document.body.classList.remove("col-resizing");
    try {
      e.currentTarget.releasePointerCapture?.(e.pointerId);
    } catch {
      /* ignore */
    }
  };

  useEffect(() => {
    localStorage.setItem(storageKey, JSON.stringify(messages));
  }, [messages, storageKey]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, streaming]);

  useEffect(() => {
    if (!open) return;
    const t = setTimeout(() => textareaRef.current?.focus(), 80);
    return () => clearTimeout(t);
  }, [open]);

  // 滚动、收消息、切换流式状态时收起划选浮层
  useEffect(() => {
    clearSelPopup();
  }, [messages, streaming]);

  const stop = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
  };

  const send = async (preset?: string) => {
    const content = (preset ?? input).trim();
    if (!content || streaming) return;
    const history = [...messages, { role: "user" as const, content }];
    setMessages([...history, { role: "assistant", content: "" }]);
    setInput("");
    setStreaming(true);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamChat(paperId, history, quotes, {
        signal: controller.signal,
        onDelta: (delta) => {
          setMessages((prev) => {
            const next = [...prev];
            const last = next[next.length - 1];
            next[next.length - 1] = { ...last, content: last.content + delta };
            return next;
          });
        },
        onError: (message) => {
          setMessages((prev) => {
            const next = [...prev];
            const last = next[next.length - 1];
            next[next.length - 1] = {
              ...last,
              content: (last.content ? last.content + "\n\n" : "") + "⚠️ " + message,
            };
            return next;
          });
        },
      }, quizModeRef.current ? "quiz" : "chat");
    } catch (e: any) {
      if (e?.name !== "AbortError") {
        setMessages((prev) => {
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

  const configured = settings?.protocol === "mock" || !!settings?.has_key;

  return (
    <aside
      ref={panelRef}
      className={`ai-panel ${open ? "open" : ""} ${resizing ? "dragging" : ""}`}
      style={{ "--ai-w": `${width ?? 384}px` } as CSSProperties}
    >
      {open && (
        <div
          className="ai-resizer"
          title="拖拽调整宽度，双击恢复默认"
          onPointerDown={startResize}
          onPointerMove={moveResize}
          onPointerUp={endResize}
          onDoubleClick={() => onResize?.(384)}
        />
      )}
      <div className="ai-head">
        <div className="ai-title">
          <Bot size={17} />
          <span>AI 精读助手</span>
          {quizMode && (
            <button
              className="quiz-badge"
              title="考核模式：点击退出，恢复正常问答"
              onClick={() => {
                quizModeRef.current = false;
                setQuizMode(false);
              }}
            >
              理解度考核中 ✕
            </button>
          )}
        </div>
        <div className="ai-head-actions">
          <button className="icon-btn" onClick={onOpenSettings} title="模型设置">
            <Settings2 size={16} />
          </button>
          <button
            className="icon-btn"
            title="清空对话"
            onClick={() => {
              stop();
              setMessages([]);
              localStorage.removeItem(storageKey);
            }}
          >
            <Trash2 size={16} />
          </button>
          <button className="icon-btn" onClick={onClose} title="收起">
            <X size={17} />
          </button>
        </div>
      </div>

      {!configured && (
        <button className="ai-setup" onClick={onOpenSettings}>
          尚未配置模型，问答与翻译不可用 <span>去配置 →</span>
        </button>
      )}

      <div className="ai-scroll" ref={scrollRef} onMouseUp={onMouseUp}>
        {messages.length === 0 && (
          <div className="ai-empty">
            <div className="ai-empty-icon">
              <QuoteIcon size={20} />
            </div>
            <p>
              正在读：<strong>{title}</strong>
            </p>
            <p className="muted">选中正文任意段落后点“引用”，再提问；也可以直接问整篇。</p>
            <div className="suggestions">
              {SUGGESTIONS.map((s) => (
                <button key={s} className="suggestion" onClick={() => send(s)}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>
            <div className="msg-role">{m.role === "user" ? "你" : "AI"}</div>
            <div className="msg-body">
              {m.role === "assistant" ? (
                m.content ? (
                  <Markdown paperId={paperId} compact onCitation={onJumpToPage}>
                    {m.content}
                  </Markdown>
                ) : (
                  <span className="typing">
                    <Loader2 size={14} className="spin" /> 思考中…
                  </span>
                )
              ) : (
                <div className="user-text">{m.content}</div>
              )}
            </div>
          </div>
        ))}
        {selPopup && (
          <div className="sel-popup" style={{ left: selPopup.x, top: selPopup.y }}>
            <button onClick={quoteSelection} title="以引用格式插入输入框">
              <QuoteIcon size={12} /> 引用
            </button>
            <button onClick={copySelection} title="复制所选文字">
              复制
            </button>
          </div>
        )}
      </div>

      <div className="ai-foot">
        {quotes.length > 0 && (
          <div className="quote-strip">
            <div className="quote-strip-head">
              <span>
                <QuoteIcon size={13} /> 已引用 {quotes.length} 段
              </span>
              <button className="link-btn" onClick={onClearQuotes}>
                清空
              </button>
            </div>
            {quotes.map((q, i) => (
              <div className="quote-chip" key={i}>
                <span className="quote-page">{q.page ? `p.${q.page}` : "引用"}</span>
                <span className="quote-text">{q.text}</span>
                <button className="quote-x" onClick={() => onRemoveQuote(i)} title="移除">
                  <X size={12} />
                </button>
              </div>
            ))}
          </div>
        )}

        <div className="composer">
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
            placeholder={quotes.length ? "针对引用提问，Enter 发送…" : "就这篇论文提问，Enter 发送…"}
            rows={2}
          />
          {streaming ? (
            <button className="send stop" onClick={stop} title="停止">
              <Square size={16} />
            </button>
          ) : (
            <button className="send" onClick={() => send()} disabled={!input.trim()} title="发送">
              <Send size={16} />
            </button>
          )}
        </div>
        <div className="ai-model">
          {settings?.protocol === "mock"
            ? "演示模式"
            : `${settings?.model || "未配置模型"} · ${settings?.protocol || ""}`}
        </div>
      </div>
    </aside>
  );
}

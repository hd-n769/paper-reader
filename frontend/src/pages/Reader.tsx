import { Fragment, memo, useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  ArrowLeft,
  Bot,
  Check,
  Copy,
  ExternalLink,
  FileWarning,
  Languages,
  Loader2,
  PanelRightOpen,
  Quote as QuoteIcon,
  Settings2,
  TriangleAlert,
  X,
  Zap,
} from "lucide-react";
import { api } from "../api";
import type { Block, CitationTarget, PaperDetail, Quote, Settings } from "../types";
import Markdown from "../components/Markdown";
import Outline from "../components/Outline";
import AiSidebar from "../components/AiSidebar";
import QuickAsk from "../components/QuickAsk";
import { rangeText } from "../text";

type Props = {
  settings: Settings | null;
  onSettings: () => void;
  onSettingsChange: (s: Settings) => void;
};

type Mode = "original" | "bilingual" | "translated";
type Selection = { text: string; page?: number; x: number; y: number };

const SKIP_TRANSLATE = new Set(["code", "math", "image"]);

function ScrollProgress({ targetRef }: { targetRef: React.RefObject<HTMLDivElement | null> }) {
  const [pct, setPct] = useState(0);
  useEffect(() => {
    const el = targetRef.current;
    if (!el) return;
    const update = () => {
      const max = el.scrollHeight - el.clientHeight;
      setPct(max > 0 ? Math.min(100, (el.scrollTop / max) * 100) : 0);
    };
    el.addEventListener("scroll", update, { passive: true });
    update();
    return () => el.removeEventListener("scroll", update);
  }, [targetRef]);
  return <div className="progress-line" style={{ width: `${pct}%` }} />;
}

type BlockItemProps = {
  block: Block;
  mode: Mode;
  translated: string | undefined;
  paperId: string;
  onTranslate: (b: Block) => void;
  onQuote: (text: string, page?: number) => void;
};

const noTranslate = (b: Block) => SKIP_TRANSLATE.has(b.kind) || !!b.ut;

/** 可见文本：剔除 KaTeX 的隐藏 MathML 副本（textContent 会把公式文本算两遍，导致定位错位） */
function isVisibleNode(n: Node): boolean {
  const el = n.parentElement;
  return !el?.closest('.katex-mathml, [aria-hidden="true"], .tr-mark');
}

function visibleText(el: HTMLElement): string {
  let out = "";
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    if (isVisibleNode(walker.currentNode)) out += walker.currentNode.textContent ?? "";
  }
  return out;
}

/** 在元素可见文本内定位 text，用 CSS Highlight API 高亮（跨节点、不改 DOM）。成功返回 true。 */
function highlightSentence(el: HTMLElement, text: string): boolean {
  const w = window as any;
  if (!w.Highlight || !CSS.highlights) return false;
  const all = visibleText(el);
  const idx = all.indexOf(text);
  if (idx < 0) return false;
  const end = idx + text.length;
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  let pos = 0;
  let startNode: Text | null = null;
  let endNode: Text | null = null;
  let startOff = 0;
  let endOff = 0;
  while (walker.nextNode()) {
    const n = walker.currentNode as Text;
    if (!isVisibleNode(n)) continue;
    const len = n.textContent?.length ?? 0;
    if (!startNode && pos + len > idx) {
      startNode = n;
      startOff = idx - pos;
    }
    if (pos + len >= end) {
      endNode = n;
      endOff = end - pos;
      break;
    }
    pos += len;
  }
  if (!startNode || !endNode) return false;
  const range = document.createRange();
  range.setStart(startNode, startOff);
  range.setEnd(endNode, endOff);
  CSS.highlights.set("sync-sentence", new w.Highlight(range));
  return true;
}

function clearSentenceHighlight() {
  CSS.highlights?.delete("sync-sentence");
}

// memo 化：滚动进度等父级状态更新时，未变化的块不重渲染，避免图片/KaTeX 闪屏
const BlockItem = memo(function BlockItem({
  block,
  mode,
  translated,
  paperId,
  onTranslate,
  onQuote,
}: BlockItemProps) {
  const translatedClean = translated?.trim() ?? "";
  // 译文模式下原文始终保留：已翻译的块以「参照」样式高亮显示，便于对照
  const showOriginal = true;
  const showTranslation = mode !== "original" && !!translatedClean && translatedClean !== block.text.trim();
  const originalRef = mode === "translated" && showTranslation;
  return (
    <div
      id={block.id}
      data-block-id={block.id}
      data-page={block.page}
      className={`block block-${block.kind} ${showTranslation ? "has-translation" : ""}`}
    >
      <div className="block-actions">
        {!noTranslate(block) && (
          <button onClick={() => onTranslate(block)} title={translated ? "重新翻译" : "翻译本段"}>
            <Languages size={13} />
            {translated ? "重译" : "译"}
          </button>
        )}
        <button onClick={() => onQuote(block.text, block.page)} title="引用到 AI">
          <QuoteIcon size={13} />
        </button>
      </div>

      {mode === "translated" && !translated && !noTranslate(block) && (
        <div className="untranslated">
          <span>未翻译</span>
          <button onClick={() => onTranslate(block)}>翻译本段</button>
        </div>
      )}
      {showOriginal && (
        <div className={`block-original ${originalRef ? "ref" : ""}`}>
          {block.kind === "figure_text" ? (
            <div className="figuretext-card">
              <div className="figuretext-label">图中文字（自动识别）</div>
              <div className="figuretext-body">{block.text}</div>
            </div>
          ) : (
            <Markdown paperId={paperId}>{block.text}</Markdown>
          )}
        </div>
      )}
      {showTranslation && (
        <div className="block-translation">
          <span className="tr-mark">译</span>
          {block.kind === "figure_text" ? (
            <div className="figuretext-card">
              <div className="figuretext-body">{translatedClean}</div>
            </div>
          ) : (
            <Markdown paperId={paperId}>{translatedClean}</Markdown>
          )}
        </div>
      )}
    </div>
  );
});

export default function Reader({ settings, onSettings }: Props) {
  const { id = "" } = useParams();
  const paperId = decodeURIComponent(id);
  const nav = useNavigate();

  const [detail, setDetail] = useState<PaperDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [mode, setMode] = useState<Mode>(() => (localStorage.getItem("pr-mode") as Mode) || "bilingual");
  const [translations, setTranslations] = useState<Record<string, string>>({});
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(() => window.innerWidth > 1180);
  const [quotes, setQuotes] = useState<Quote[]>([]);
  const [selection, setSelection] = useState<Selection | null>(null);
  const [toast, setToast] = useState("");
  const [reparsing, setReparsing] = useState<string | null>(null);
  const [aiWidth, setAiWidth] = useState(() => {
    const w = Number(localStorage.getItem("pr-ai-width"));
    return w >= 280 && w <= 720 ? w : 384;
  });
  const [quizTrigger, setQuizTrigger] = useState(0);
  const [quickAsk, setQuickAsk] = useState<{ quote: Quote; x: number; y: number } | null>(null);

  const articleRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const cancelTranslate = useRef(false);
  const autoTranslate = useRef(false);
  const scrollTimer = useRef<number | null>(null);
  const saveTimer = useRef<number | null>(null);
  const lastRestored = useRef(-1);
  const locateReq = useRef(0);

  // ---- 阅读位置记忆：按块锚点保存（比纯 scrollTop 抗图片加载位移） ----
  const scrollKey = `pr-scroll:${paperId}`;

  const saveScrollPos = useCallback(() => {
    const sc = scrollRef.current;
    const art = articleRef.current;
    if (!sc || !art || !detail) return;
    const scTop = sc.getBoundingClientRect().top;
    let anchor: HTMLElement | null = null;
    art.querySelectorAll<HTMLElement>(".block").forEach((b) => {
      if (b.getBoundingClientRect().top <= scTop + 120) anchor = b;
    });
    const a = anchor as HTMLElement | null;
    if (a?.dataset.blockId) {
      localStorage.setItem(
        scrollKey,
        JSON.stringify({ id: a.dataset.blockId, top: Math.round(sc.scrollTop) }),
      );
    }
  }, [detail, scrollKey]);

  const restoreScrollPos = useCallback(() => {
    if (/^#p\d+$/.test(window.location.hash)) return true; // 深链跳转优先
    const sc = scrollRef.current;
    if (!sc) return false;
    let saved: { id?: string; top?: number } | null = null;
    try {
      saved = JSON.parse(localStorage.getItem(scrollKey) || "null");
    } catch {
      /* ignore */
    }
    if (!saved) return true;
    let target: number | null = null;
    const el = saved.id ? document.getElementById(saved.id) : null;
    if (el && sc) {
      target = sc.scrollTop + el.getBoundingClientRect().top - sc.getBoundingClientRect().top - 72;
    } else if (typeof saved.top === "number") {
      target = saved.top;
    }
    if (target === null || target < 0) return true;
    // 用户已经开始自己滚动（不在我们上次恢复的位置、也不在顶部）就不再干预
    if (sc.scrollTop > 0 && sc.scrollTop !== lastRestored.current) return true;
    // .paper-scroll 是 smooth 滚动，恢复位置必须瞬时，否则刷新后会从顶部滑下去
    const prevBehavior = sc.style.scrollBehavior;
    sc.style.scrollBehavior = "auto";
    sc.scrollTop = target;
    sc.style.scrollBehavior = prevBehavior;
    lastRestored.current = target;
    return false;
  }, [scrollKey]);

  const load = () => {
    setLoading(true);
    setError("");
    lastRestored.current = -1;
    api
      .paper(paperId)
      .then((d) => {
        setDetail(d);
        setTranslations(d.translations || {});
        const m = /^#p(\d+)$/.exec(window.location.hash);
        if (m) {
          window.setTimeout(() => jumpToCitation({ page: Number(m[1]) }), 200);
        } else {
          // 块渲染后先恢复一次；图片陆续加载改变布局后再校正一次
          window.setTimeout(() => {
            if (!restoreScrollPos()) window.setTimeout(restoreScrollPos, 900);
          }, 250);
        }
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(load, [paperId]);

  // 离开页面 / 刷新前兜底保存
  useEffect(() => {
    const h = () => saveScrollPos();
    window.addEventListener("beforeunload", h);
    return () => {
      window.removeEventListener("beforeunload", h);
      h();
    };
  }, [saveScrollPos]);

  useEffect(() => {
    localStorage.setItem("pr-mode", mode);
  }, [mode]);

  const notify = (message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(""), 6000);
  };

  const addQuote = useCallback(
    (text: string, page?: number) => {
      const clean = text.replace(/^#{1,6}\s*/gm, "").trim().slice(0, 2000);
      if (!clean) return;
      setQuotes((prev) => {
        if (prev.some((q) => q.text === clean)) return prev;
        return [...prev, { text: clean, page }].slice(-6);
      });
      setSidebarOpen(true);
      setSelection(null);
      window.getSelection()?.removeAllRanges();
    },
    [],
  );

  const translateOne = useCallback(
    async (block: Block) => {
      try {
        const res = await api.translate(paperId, [block]);
        const got = res.translations[block.id];
        if (got && got.trim() === block.text.trim()) {
          notify("该段译文与原文一致（多为标题、姓名、邮箱、编号类内容），不重复显示。");
        }
        setTranslations((prev) => ({ ...prev, ...res.translations }));
      } catch (e: any) {
        notify(e.message || "翻译失败");
      }
    },
    [paperId],
  );

  const pendingBlocks = () =>
    detail
      ? detail.blocks.filter((b) => !noTranslate(b) && !translations[b.id] && b.text.trim())
      : [];

  const runTranslation = async (blocks: Block[]) => {
    if (!blocks.length || progress) return;
    cancelTranslate.current = false;
    let done = 0;
    setProgress({ done, total: blocks.length });
    try {
      for (let i = 0; i < blocks.length; i += 6) {
        if (cancelTranslate.current) break;
        const batch = blocks.slice(i, i + 6);
        const res = await api.translate(paperId, batch);
        setTranslations((prev) => ({ ...prev, ...res.translations }));
        done += batch.length;
        setProgress({ done: Math.min(done, blocks.length), total: blocks.length });
      }
    } catch (e: any) {
      notify(e.message || "翻译中断");
    } finally {
      setProgress(null);
      cancelTranslate.current = false;
    }
  };

  const translateAll = async () => {
    const pending = pendingBlocks();
    if (pending.length === 0) {
      notify("所有段落都已翻译。");
      return;
    }
    await runTranslation(pending);
  };

  // 切换“双语/译文”时先把当前屏幕内的段落翻译出来，避免按钮看起来没反应
  const translateVisible = async (fallback = true) => {
    if (!detail || progress) return;
    const pending = pendingBlocks();
    if (pending.length === 0) return;
    const container = scrollRef.current;
    let visible = pending;
    if (container) {
      const box = container.getBoundingClientRect();
      visible = pending.filter((b) => {
        const el = document.getElementById(b.id);
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        return rect.bottom > box.top && rect.top < box.bottom;
      });
    }
    if (visible.length === 0) {
      if (!fallback) return;
      visible = pending.slice(0, 12);
    }
    await runTranslation(visible.slice(0, 24));
  };

  const selectMode = (next: Mode) => {
    setMode(next);
    autoTranslate.current = next !== "original";
    if (next !== "original") {
      window.setTimeout(() => void translateVisible(true), 80);
    }
  };

  const changeAiWidth = useCallback((w: number) => {
    setAiWidth(w);
    localStorage.setItem("pr-ai-width", String(w));
  }, []);

  // 跳到引用位置（AI 回答里的块级引用 [p3-2] / 范围 [p3-2..p3-4]、页级 [p.N]、深链 #pN），
  // 高亮涉及的所有块；设置开启时自动翻译目标范围（未翻译的块）
  const jumpToCitation = useCallback(
    (target: CitationTarget) => {
      let els: HTMLElement[] = [];
      if (target.block) {
        const startEl = document.getElementById(target.block);
        if (!startEl) {
          notify(`未找到引用位置 ${target.block}`);
          return;
        }
        els = [startEl];
        if (target.end) {
          let el = startEl.nextElementSibling as HTMLElement | null;
          let n = 0;
          while (el && el.id !== target.end && n < 80) {
            if (el.classList.contains("block")) els.push(el);
            el = el.nextElementSibling as HTMLElement | null;
            n++;
          }
          if (el && el.id === target.end) els.push(el);
        }
      } else if (target.page) {
        els = [...document.querySelectorAll<HTMLElement>(`[data-page="${target.page}"]`)];
        if (!els.length) {
          notify(`第 ${target.page} 页不存在`);
          return;
        }
      }
      if (!els.length) return;
      els[0].scrollIntoView({ behavior: "smooth", block: "start" });
      els.forEach((el) => {
        el.classList.remove("page-jump");
        // 强制 reflow，连续两次跳同一位置也能重新播放高亮
        void el.offsetWidth;
        el.classList.add("page-jump");
        window.setTimeout(() => el.classList.remove("page-jump"), 4000);
      });
      // 自动翻译跳转目标（设置里可关）
      if (settings?.auto_translate_jump !== false && detail) {
        const toTranslate = els
          .map((el) => detail.blocks.find((b) => b.id === el.dataset.blockId))
          .filter(
            (b): b is Block =>
              !!b && !noTranslate(b) && !!b.text.trim() && !translations[b.id],
          );
        if (toTranslate.length) {
          void api
            .translate(paperId, toTranslate)
            .then((res) => setTranslations((prev) => ({ ...prev, ...res.translations })))
            .catch(() => {});
        }
      }
    },
    [detail, translations, paperId, settings],
  );

  const onMouseUp = () => {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || !articleRef.current) {
      setSelection(null);
      return;
    }
    const range = sel.getRangeAt(0);
    if (!articleRef.current.contains(range.commonAncestorContainer)) return;
    const text = rangeText(range);
    if (text.length < 2) return;
    const rect = range.getBoundingClientRect();
    const node = range.startContainer instanceof Element ? range.startContainer : range.startContainer.parentElement;
    const block = node?.closest("[data-block-id]") as HTMLElement | null;

    // 划选译文 → 同步标亮对应原文；划选原文 → 标亮对应译文（直接句级对齐，不先框整块）
    const selBlock = node?.closest(".block") as HTMLElement | null;
    if (selBlock) {
      const inTranslation = !!node?.closest(".block-translation");
      const target = inTranslation
        ? selBlock.querySelector(".block-original")
        : selBlock.querySelector(".block-translation");
      if (target) {
        // 句级精确对齐：后台调 /api/locate，高亮对应句子；对齐失败才退回块级高亮
        const sourceEl = (inTranslation
          ? selBlock.querySelector(".block-translation")
          : selBlock.querySelector(".block-original")) as HTMLElement | null;
        const myReq = ++locateReq.current;
        clearSentenceHighlight();
        void api
          .locate(visibleText(target as HTMLElement).slice(0, 12000), text)
          .then((res) => {
            if (myReq !== locateReq.current) return;
            if (res.text && highlightSentence(target as HTMLElement, res.text)) {
              window.setTimeout(clearSentenceHighlight, 8000);
              return;
            }
            // 降级：块级高亮
            target.classList.remove("sync-flash");
            void (target as HTMLElement).offsetWidth;
            target.classList.add("sync-flash");
            window.setTimeout(() => target.classList.remove("sync-flash"), 2600);
          })
          .catch(() => {
            target.classList.remove("sync-flash");
            void (target as HTMLElement).offsetWidth;
            target.classList.add("sync-flash");
            window.setTimeout(() => target.classList.remove("sync-flash"), 2600);
          });
      }
      // 划选的是译文时不弹引用浮层（引用原文更有意义），只做对照高亮
      if (inTranslation) {
        setSelection(null);
        return;
      }
    }

    setSelection({
      text: text.slice(0, 4000),
      page: block?.dataset.page ? Number(block.dataset.page) : undefined,
      x: rect.left + rect.width / 2,
      y: rect.top,
    });
  };

  useEffect(() => {
    const hide = () => setSelection(null);
    document.addEventListener("mousedown", hide);
    return () => document.removeEventListener("mousedown", hide);
  }, []);

  const onScroll = () => {
    if (saveTimer.current) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(saveScrollPos, 400);
    if (!autoTranslate.current || progress) return;
    if (scrollTimer.current) window.clearTimeout(scrollTimer.current);
    scrollTimer.current = window.setTimeout(() => void translateVisible(false), 700);
  };

  const toggleArchive = async () => {
    if (!detail) return;
    const wasArchived = detail.paper.status === "archived";
    const target = wasArchived ? "digested" : "archived";
    try {
      await api.status(paperId, target, new Date().toISOString().slice(0, 10));
      setDetail({ ...detail, paper: { ...detail.paper, status: target } });
      if (target === "archived") {
        // 读完 → 触发 AI 理解度考核
        setSidebarOpen(true);
        setQuizTrigger((t) => t + 1);
        notify("已归档，AI 助手开始考核你对这篇论文的理解。");
      } else {
        notify("已取消归档。");
      }
    } catch (e: any) {
      notify(e.message || "更新失败");
    }
  };

  const reparse = async (engine: "pymupdf" | "mineru") => {
    setReparsing(engine);
    try {
      await api.reparse(paperId, engine);
      load();
      notify(engine === "mineru" ? "MinerU 解析完成。" : "重新解析完成。");
    } catch (e: any) {
      notify(e.message || "解析失败");
    } finally {
      setReparsing(null);
    }
  };

  const outline = useMemo(() => detail?.outline || [], [detail]);

  if (loading) {
    return (
      <div className="reader-loading">
        <Loader2 className="spin" size={22} /> 正在加载论文…
      </div>
    );
  }

  if (error || !detail) {
    return (
      <div className="reader-loading">
        <TriangleAlert size={22} />
        <div>{error || "论文不存在"}</div>
        <Link className="btn ghost" to="/">
          返回论文库
        </Link>
      </div>
    );
  }

  const quality = detail.paper.meta?.parse?.quality;

  return (
    <div className="reader" style={{ "--ai-w": `${aiWidth}px` } as CSSProperties}>
      <ScrollProgress targetRef={scrollRef} />

      <header className="reader-top">
        <Link className="icon-btn" to="/" title="返回">
          <ArrowLeft size={18} />
        </Link>

        <div className="reader-title">
          <div className="rt-main">{detail.paper.title_zh || detail.paper.title}</div>
          <div className="rt-sub">
            {detail.paper.authors?.slice(0, 3).join(", ")}
            {detail.paper.published ? ` · ${detail.paper.published}` : ""}
            {detail.paper.pages ? ` · ${detail.paper.pages} 页` : ""}
          </div>
        </div>

        <div className="reader-actions">
          <div className="segmented">
            {(["original", "bilingual", "translated"] as Mode[]).map((m) => (
              <button key={m} className={mode === m ? "active" : ""} onClick={() => selectMode(m)}>
                {m === "original" ? "原文" : m === "bilingual" ? "双语" : "译文"}
              </button>
            ))}
          </div>

          {progress ? (
            <button className="btn ghost sm" onClick={() => (cancelTranslate.current = true)}>
              <Loader2 className="spin" size={14} />
              {progress.done}/{progress.total} · 停止
            </button>
          ) : (
            <button className="btn ghost sm" onClick={translateAll} disabled={!detail.blocks.length}>
              <Languages size={15} /> 翻译全文
            </button>
          )}

          <button
            className={`btn ghost sm ${detail.paper.status === "archived" ? "is-archived" : ""}`}
            onClick={toggleArchive}
            title="归档 / 取消归档"
          >
            <Check size={15} />
            {detail.paper.status === "archived" ? "已归档" : "标为已读"}
          </button>

          <a className="icon-btn" href={`/api/papers/${encodeURIComponent(paperId)}/pdf`} target="_blank" rel="noreferrer" title="打开 PDF">
            <ExternalLink size={17} />
          </a>

          {!sidebarOpen && (
            <button className="icon-btn" onClick={() => setSidebarOpen(true)} title="AI 助手">
              <PanelRightOpen size={18} />
            </button>
          )}
          <button className="icon-btn" onClick={onSettings} title="模型设置">
            <Settings2 size={17} />
          </button>
        </div>
      </header>

      {quality === "low" && (
        <div className="quality-bar">
          <FileWarning size={15} />
          解析质量偏低，公式/表格可能缺失。建议用 MinerU 重新解析后再翻译。
          <button className="link-btn" onClick={() => reparse("pymupdf")} disabled={!!reparsing}>
            {reparsing === "pymupdf" ? "解析中…" : "重新解析"}
          </button>
          <button className="link-btn" onClick={() => reparse("mineru")} disabled={!!reparsing}>
            {reparsing === "mineru" ? "MinerU 解析中…" : "用 MinerU 解析"}
          </button>
        </div>
      )}

      <div className={`reader-body ${sidebarOpen ? "with-ai" : ""}`}>
        <Outline paper={detail.paper} outline={outline} />

        <main className="paper-scroll" ref={scrollRef} onScroll={onScroll}>
          <article className="paper" ref={articleRef} onMouseUp={onMouseUp}>
            {detail.blocks.map((b, i) => {
              const newPage = i === 0 || detail.blocks[i - 1].page !== b.page;
              return (
                <Fragment key={b.id}>
                  {newPage && <div className="page-sep">第 {b.page} 页</div>}
                  <BlockItem
                    block={b}
                    mode={mode}
                    translated={translations[b.id]}
                    paperId={paperId}
                    onTranslate={translateOne}
                    onQuote={addQuote}
                  />
                </Fragment>
              );
            })}
            {detail.blocks.length === 0 && (
              <div className="empty">
                <TriangleAlert size={22} /> 没有解析到正文，可能 PDF 是扫描件。
              </div>
            )}
            <div className="paper-end">— 全文完 —</div>
          </article>
        </main>

        <AiSidebar
          key={paperId}
          paperId={paperId}
          title={detail.paper.title_zh || detail.paper.title}
          quotes={quotes}
          onRemoveQuote={(i) => setQuotes((q) => q.filter((_, idx) => idx !== i))}
          onClearQuotes={() => setQuotes([])}
          open={sidebarOpen}
          onClose={() => setSidebarOpen(false)}
          settings={settings}
          onOpenSettings={onSettings}
          onCitation={jumpToCitation}
          width={aiWidth}
          onResize={changeAiWidth}
          quizTrigger={quizTrigger}
        />
      </div>

      {selection && (
        <div
          className="selection-toolbar"
          style={{ left: selection.x, top: selection.y }}
          onMouseDown={(e) => {
            e.preventDefault();
            e.stopPropagation();
          }}
        >
          <button onClick={() => addQuote(selection.text, selection.page)}>
            <QuoteIcon size={14} /> 引用到 AI
          </button>
          <button
            onClick={() => {
              setQuickAsk({ quote: { text: selection.text, page: selection.page }, x: selection.x, y: selection.y });
              setSelection(null);
            }}
            title="打开独立小窗快速问答，不影响主助手对话"
          >
            <Zap size={14} /> 快问
          </button>
          <button
            onClick={() => {
              navigator.clipboard.writeText(selection.text);
              notify("已复制。");
              setSelection(null);
            }}
          >
            <Copy size={14} /> 复制
          </button>
          <button className="close" onClick={() => setSelection(null)}>
            <X size={14} />
          </button>
        </div>
      )}

      {quickAsk && (
        <QuickAsk
          paperId={paperId}
          quote={quickAsk.quote}
          x={quickAsk.x}
          y={quickAsk.y}
          onClose={() => setQuickAsk(null)}
          onCitation={jumpToCitation}
        />
      )}

      {toast && <div className="toast">{toast}</div>}

      {!sidebarOpen && (
        <button className="ai-fab" onClick={() => setSidebarOpen(true)} title="打开 AI 助手">
          <Bot size={18} />
        </button>
      )}
    </div>
  );
}

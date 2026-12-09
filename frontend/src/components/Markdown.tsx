import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import rehypeRaw from "rehype-raw";
import { assetUrl } from "../api";
import type { CitationTarget } from "../types";

type Props = {
  children: string;
  paperId?: string;
  compact?: boolean;
  onCitation?: (target: CitationTarget) => void;
};

// 把引用标记变成可点击的站内跳转链接：
//   [p.7] / (p.7)          → 整页
//   [p3-2]                 → 第 3 页第 2 块
//   [p3-2..p3-4]           → 连续多块范围
function linkifyCitations(src: string): string {
  return src
    .replace(/\[(p\d+-\d+)\.\.p(\d+)-(\d+)\]/g, "[$1..p$2-$3](#blk-$1..p$2-$3)")
    .replace(/\[(p\d+-\d+)\]/g, "[$1](#blk-$1)")
    .replace(/\[p\.(\d+)\]/g, "[p.$1](#paper-p$1)")
    .replace(/\(p\.(\d+)\)/g, "[p.$1](#paper-p$1)");
}

// 模型常用 \( ... \) / \[ ... \] 写 LaTeX，remark-math 只认 $ / $$，这里统一归一化
function normalizeMath(src: string): string {
  return src
    .replace(/\\\(([\s\S]*?)\\\)/g, (_m, inner) => `$${inner}$`)
    .replace(/\\\[([\s\S]*?)\\\]/g, (_m, inner) => `$$${inner}$$`)
    // 有些模型会把 \[ \] 的反斜杠吞掉，输出成 [ ... ] 但内容是 LaTeX
    .replace(/\[((?:[^\[\]\\]|\\[a-zA-Z]+)+?)\]/g, (m, inner) =>
      /\\[a-zA-Z]+/.test(inner) ? `$$${String(inner).trim()}$$` : m,
    );
}

export default function Markdown({ children, paperId, compact, onCitation }: Props) {
  const prepared = onCitation ? linkifyCitations(normalizeMath(children)) : normalizeMath(children);
  return (
    <div className={compact ? "markdown compact" : "markdown"}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeRaw, rehypeKatex]}
        components={{
          a: ({ href, children }) => {
            const pageM = /^#paper-p(\d+)$/.exec(href || "");
            const blkM = /^#blk-(p\d+-\d+)(?:\.\.p(\d+)-(\d+))?$/.exec(href || "");
            if (onCitation && (pageM || blkM)) {
              const target: CitationTarget = blkM
                ? { block: blkM[1], end: blkM[2] ? `${blkM[2]}-${blkM[3]}` : undefined }
                : { page: Number(pageM![1]) };
              return (
                <a
                  href={href}
                  className="citation-link"
                  title={blkM ? `跳到块 ${blkM[1]}${blkM[2] ? ` → ${blkM[2]}-${blkM[3]}` : ""}` : `跳到第 ${pageM![1]} 页`}
                  onClick={(e) => {
                    e.preventDefault();
                    onCitation(target);
                  }}
                >
                  {children}
                </a>
              );
            }
            return (
              <a href={href} target="_blank" rel="noreferrer">
                {children}
              </a>
            );
          },
          img: ({ src, alt }) => (
            <img src={paperId ? assetUrl(paperId, src) : src} alt={alt || ""} loading="lazy" decoding="async" />
          ),
          table: ({ children }) => (
            <div className="table-wrap">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {prepared}
      </ReactMarkdown>
    </div>
  );
}

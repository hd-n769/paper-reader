import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import rehypeRaw from "rehype-raw";
import { assetUrl } from "../api";

type Props = {
  children: string;
  paperId?: string;
  compact?: boolean;
  onCitation?: (page: number) => void;
};

// 把 [p.7] / (p.7) 这类页码引用变成可点击的站内跳转链接
function linkifyCitations(src: string): string {
  return src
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
            const m = /^#paper-p(\d+)$/.exec(href || "");
            if (m && onCitation) {
              return (
                <a
                  href={`#paper-p${m[1]}`}
                  className="citation-link"
                  title={`跳到第 ${m[1]} 页`}
                  onClick={(e) => {
                    e.preventDefault();
                    onCitation(Number(m[1]));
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

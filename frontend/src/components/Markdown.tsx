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
};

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

export default function Markdown({ children, paperId, compact }: Props) {
  return (
    <div className={compact ? "markdown compact" : "markdown"}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeRaw, rehypeKatex]}
        components={{
          img: ({ src, alt }) => (
            <img src={paperId ? assetUrl(paperId, src) : src} alt={alt || ""} loading="lazy" decoding="async" />
          ),
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer">
              {children}
            </a>
          ),
          table: ({ children }) => (
            <div className="table-wrap">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {normalizeMath(children)}
      </ReactMarkdown>
    </div>
  );
}

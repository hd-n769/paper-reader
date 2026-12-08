import type { OutlineItem, Paper } from "../types";

type Props = {
  paper: Paper;
  outline: OutlineItem[];
};

export default function Outline({ paper, outline }: Props) {
  const jump = (id: string) => {
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <aside className="outline">
      <div className="meta-card">
        <div className="meta-title">{paper.title_zh || paper.title}</div>
        {paper.title_zh && <div className="meta-sub">{paper.title}</div>}
        <div className="meta-row">
          {(paper.authors || []).slice(0, 4).join(", ")}
          {(paper.authors || []).length > 4 ? " 等" : ""}
        </div>
        <div className="meta-row muted">
          {paper.published || "—"}
          {paper.arxiv ? ` · arXiv:${paper.arxiv}` : ""}
        </div>
        <div className="meta-tags">
          {(paper.topics || []).map((t) => (
            <span className="tag" key={t}>
              {t}
            </span>
          ))}
          {paper.maturity && <span className="tag ghost">{paper.maturity}</span>}
          {paper.pages ? <span className="tag ghost">{paper.pages} 页</span> : null}
        </div>
      </div>

      <div className="outline-head">目录</div>
      <nav className="outline-list">
        {outline.length === 0 && <div className="muted small">没有识别到标题</div>}
        {outline.map((item) => (
          <button
            key={item.id}
            className={`outline-item lv${item.level}`}
            onClick={() => jump(item.id)}
            title={`第 ${item.page} 页`}
          >
            <span>{item.text}</span>
            <em>p.{item.page}</em>
          </button>
        ))}
      </nav>
    </aside>
  );
}

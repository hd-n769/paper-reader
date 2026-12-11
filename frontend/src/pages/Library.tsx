import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  FileUp,
  Loader2,
  Plus,
  Search,
  Settings2,
  Sparkles,
  TriangleAlert,
} from "lucide-react";
import { api } from "../api";
import type { Paper, Settings } from "../types";

type Props = { settings: Settings | null; onSettings: () => void };

const STATUS_LABEL: Record<string, string> = {
  inbox: "待读",
  skimmed: "略读",
  digested: "已精读",
  linked: "已关联",
  archived: "已归档",
};

export default function Library({ settings, onSettings }: Props) {
  const nav = useNavigate();
  const [papers, setPapers] = useState<Paper[]>([]);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState<"arxiv" | "upload" | null>(null);
  const [error, setError] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const load = () => {
    setLoading(true);
    api
      .papers()
      .then((r) => setPapers(r.papers))
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(load, []);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return papers;
    return papers.filter((p) =>
      [p.title, p.title_zh, p.arxiv, ...(p.authors || []), ...(p.topics || [])]
        .join(" ")
        .toLowerCase()
        .includes(q),
    );
  }, [papers, query]);

  const stats = useMemo(
    () => ({
      total: papers.length,
      read: papers.filter((p) => ["digested", "linked", "archived"].includes(p.status || "")).length,
      inbox: papers.filter((p) => (p.status || "inbox") === "inbox").length,
    }),
    [papers],
  );

  const importArxiv = async () => {
    if (!target.trim() || busy) return;
    setBusy("arxiv");
    setError("");
    try {
      const r = await api.ingest(target.trim());
      nav(`/paper/${encodeURIComponent(r.paper_id)}`);
    } catch (e: any) {
      const message =
        e?.name === "TypeError"
          ? "无法连接本地服务，请确认 paper-reader 已启动（./start.sh）后重试。"
          : e.message || "导入失败";
      setError(message);
    } finally {
      setBusy(null);
    }
  };

  const upload = async (file?: File) => {
    if (!file || busy) return;
    setBusy("upload");
    setError("");
    try {
      const r = await api.upload(file);
      nav(`/paper/${encodeURIComponent(r.paper_id)}`);
    } catch (e: any) {
      setError(e.message || "上传失败");
    } finally {
      setBusy(null);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  return (
    <div className="library">
      <header className="lib-head">
        <div className="brand">
          <div className="brand-icon">
            <BookOpen size={20} />
          </div>
          <div>
            <h1>Paper Reader</h1>
            <p>本地论文库 · 解析 · 翻译 · 划线问答</p>
          </div>
        </div>

        <div className="lib-head-actions">
          <button className="model-status" onClick={onSettings} title={settings?.base_url || "模型设置"}>
            <span className={`dot ${settings?.protocol === "mock" ? "warn" : settings?.has_key ? "ok" : "bad"}`} />
            {settings?.protocol === "mock"
              ? "演示模式"
              : settings?.has_key
                ? settings.model
                : "未配置模型"}
          </button>
          <button className="icon-btn" onClick={onSettings} title="模型设置">
            <Settings2 size={18} />
          </button>
        </div>
      </header>

      {settings?.protocol === "mock" && (
        <button className="demo-banner" onClick={onSettings}>
          <Sparkles size={15} />
          当前是演示模式：翻译与问答返回占位内容。配置真实模型后即可用于日常阅读 →
        </button>
      )}

      <section className="lib-hero">
        <div className="stats">
          <div className="stat">
            <strong>{stats.total}</strong>
            <span>论文总数</span>
          </div>
          <div className="stat">
            <strong>{stats.read}</strong>
            <span>已精读</span>
          </div>
          <div className="stat">
            <strong>{stats.inbox}</strong>
            <span>待读</span>
          </div>
        </div>

        <div className="import-row">
          <div className="search-box">
            <Search size={16} />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="搜索标题、作者、主题、arXiv ID" />
          </div>

          <div className="arxiv-box">
            <Sparkles size={16} />
            <input
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && importArxiv()}
              placeholder="粘贴 arXiv 链接/ID、网页地址或 PDF 直链，回车导入"
            />
            <button className="btn primary sm" onClick={importArxiv} disabled={busy === "arxiv"}>
              {busy === "arxiv" ? <Loader2 size={14} className="spin" /> : <Plus size={14} />}
              {busy === "arxiv" ? "导入中…" : "导入"}
            </button>
          </div>

          <button className="btn ghost" onClick={() => fileRef.current?.click()} disabled={busy === "upload"}>
            {busy === "upload" ? <Loader2 size={15} className="spin" /> : <FileUp size={15} />}
            上传 PDF
          </button>
          <input ref={fileRef} type="file" accept="application/pdf" hidden onChange={(e) => upload(e.target.files?.[0])} />
        </div>

        {busy === "arxiv" && (
          <div className="import-hint">
            <Loader2 size={14} className="spin" />
            正在抓取并解析内容（arXiv / 网页 / PDF 直链），通常需要 10–60 秒，请保持页面打开；完成后会自动跳转。
          </div>
        )}

        {error && (
          <div className="notice bad">
            <TriangleAlert size={15} /> {error}
            <button className="link-btn" onClick={() => setError("")}>
              关闭
            </button>
          </div>
        )}
      </section>

      <main className="lib-body">
        <div className="section-title">
          <span>论文库</span>
          <em>{filtered.length} 篇</em>
        </div>

        {loading ? (
          <div className="empty">
            <Loader2 className="spin" size={22} /> 正在读取 vault…
          </div>
        ) : filtered.length === 0 ? (
          <div className="empty">
            <BookOpen size={28} />
            <p>{papers.length === 0 ? "论文库还是空的" : "没有匹配的论文"}</p>
            <p className="muted">
              {papers.length === 0
                ? "在上方粘贴 arXiv 链接，或上传本地 PDF，解析后会出现在这里。"
                : "换个关键词试试。"}
            </p>
          </div>
        ) : (
          <div className="paper-grid">
            {filtered.map((p) => (
              <button className="paper-card" key={p.id} onClick={() => nav(`/paper/${encodeURIComponent(p.id)}`)}>
                <div className="card-top">
                  <span className={`pill ${p.status || "inbox"}`}>{STATUS_LABEL[p.status || "inbox"] || p.status}</span>
                  <span className="card-date">{p.published || ""}</span>
                </div>
                <h3>{p.title_zh || p.title}</h3>
                {p.title_zh && <div className="card-subtitle">{p.title}</div>}
                <div className="card-authors">
                  {(p.authors || []).slice(0, 3).join(", ")}
                  {(p.authors || []).length > 3 ? " 等" : ""}
                </div>
                <div className="card-tags">
                  {(p.topics || []).slice(0, 2).map((t) => (
                    <span className="tag" key={t}>
                      {t}
                    </span>
                  ))}
                  {p.maturity && <span className="tag ghost">{p.maturity}</span>}
                  {p.quality === "low" && (
                    <span className="tag warn">
                      <TriangleAlert size={11} /> 解析质量低
                    </span>
                  )}
                </div>
                <div className="card-foot">
                  <span>{p.pages ? `${p.pages} 页` : "页数未知"}</span>
                  <span className="open-link">
                    阅读 <ArrowRight size={14} />
                  </span>
                </div>
                {p.status === "archived" && <CheckCircle2 className="archived-mark" size={16} />}
              </button>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}

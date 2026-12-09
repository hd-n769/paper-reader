export type Paper = {
  id: string;
  title: string;
  title_zh?: string;
  authors?: string[];
  published?: string;
  arxiv?: string;
  topics?: string[];
  type?: string;
  maturity?: string;
  status?: string;
  relevance?: number | null;
  read_at?: string;
  pages?: number | null;
  quality?: string;
  has_pdf?: boolean;
};

export type Block = {
  id: string;
  page: number;
  kind: "heading" | "paragraph" | "list" | "table" | "code" | "math" | "image" | "figure_text";
  level: number;
  text: string;
  /** 标题/作者/邮箱等无需翻译的块 */
  ut?: boolean;
};

export type OutlineItem = { id: string; text: string; level: number; page: number };

export type Settings = {
  protocol: "openai" | "anthropic" | "mock" | string;
  base_url: string;
  model: string;
  temperature: number;
  has_key: boolean;
  vault: string;
  auto_translate_jump?: boolean;
};

export type PaperDetail = {
  paper: Paper & { folder: string; meta: any; body: string };
  blocks: Block[];
  outline: OutlineItem[];
  translations: Record<string, string>;
  settings: Settings;
};

export type Quote = { text: string; page?: number | null };

export type ChatMsg = { role: "user" | "assistant"; content: string };

/** AI 回答里的引用目标：精确到块（可带范围），或退化到整页 */
export type CitationTarget = { page?: number; block?: string; end?: string };

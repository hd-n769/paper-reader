# paper-vault

> **2026-12-09 状态更新**：导入/解析逻辑已统一到 `~/通用项目/Projects/paper-reader`（Web 后端）。
> - `paper-ingest`、`vault-lint`、`trend-radar` skills 已改为调用 paper-reader 的 API（或 `paper-reader` MCP），不再使用 `scripts/paper`；
> - `scripts/paper` 的 `ingest` / `parse` 属于遗留实现（旧命名规则 `arXiv ID - 标题`，与现库的「文件夹名=论文标题」不一致），**请勿再用**；`lint` / `list` 仍可用；
> - 数据层不变：`~/通用项目/Papers`。论文库体检改用 `GET http://127.0.0.1:8787/api/lint`。

论文阅读流水线：arXiv 抓取 → 本地 Obsidian 存档 → 结构化精读 → 概念/趋势沉淀。

设计原则：**确定性的事交给脚本，判断的事交给模型。** 抓取、去重、PDF 解析、元数据、断链检查全部由 `scripts/paper` 完成；模型只负责读全文和写判断。

## 组成
```
paper-vault/
├── scripts/paper          # 单文件 CLI（uv 内联依赖，无需建虚拟环境）
└── skills/
    ├── paper-ingest/      # 入库
    ├── paper-digest/      # 精读
    ├── concept-distill/   # 概念卡
    ├── vault-lint/        # 体检
    └── trend-radar/       # 趋势
```

## 安装状态
- 脚本已可执行：`scripts/paper`
- skills 已软链到 `~/.config/opencode/skills/`
- vault：`~/通用项目/Papers`

新机器上重建软链：
```bash
for s in paper-ingest paper-digest concept-distill vault-lint trend-radar; do
  ln -sfn "$HOME/通用项目/paper-vault/skills/$s" "$HOME/.config/opencode/skills/$s"
done
```

## 命令
```bash
paper ingest <arxiv-url-or-id>      # 抓取 + 解析 + 建笔记
paper ingest <id> --force           # 重新下载/解析（不覆盖已有笔记）
paper parse <id> --engine mineru    # 用 MinerU CLI 重新解析
paper parse <id> --from-md <path>   # 导入 MinerU.app 导出的 Markdown
paper lint                          # 缺属性/断链/滞留/重名
paper list                          # 列出论文与状态
```

`PAPERS_VAULT=/path/to/vault` 可覆盖默认库路径。

## MinerU 的调用方式
**不是让模型自由发挥**，而是脚本里的确定性分支：

1. 默认 `pymupdf4llm`，秒级完成。
2. 解析后计算质量指标（每页字符数、标题数、替换字符比例）。不达标时 `meta.json` 写入 `quality: low` 与 `suggest_engine: mineru`，stderr 提示。
3. 需要重解析时执行 `paper parse <id> --engine mineru`，脚本以子进程调用 `mineru` CLI；未安装则 exit 2，并给出两条明确路径（安装 CLI，或用 MinerU.app 导出 md 后 `--from-md` 导入）。
4. 模型只负责把“质量低”这个事实转告用户并执行上述命令，不负责猜测 MinerU 参数。

## 产出结构
```
10 Sources/<arXiv ID> - <标题>/
├── paper.pdf
├── paper.md          # 机器生成，只读
├── figures/
├── meta.json         # 元数据 + 解析质量 + sha256
└── <同名>.md         # 精读笔记（人 + 模型共同维护）
```

## 分类
文件夹只做物理边界，分类靠 frontmatter：`topic` / `type` / `maturity` / `status` / `relevance`。详见 vault 根目录 `README.md` 与 `论文索引.base`。

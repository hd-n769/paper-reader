# MCP 接入

OpenCode 的全局配置在 `~/.config/opencode/opencode.json`。本项目已经接入：

| 名称 | 状态 | 用途 |
| --- | --- | --- |
| `semantic-scholar` | 启用 | 搜论文、作者、引用网络（无需 key，限流较低） |
| `paper-reader` | 启用 | 让模型直接列论文、读正文、按页阅读、导入 arXiv（需要 Web 服务在跑） |
| `pdfmathtranslate` | 停用 | 保留排版的双语 PDF 翻译；体积大，按需安装后启用 |
| `academic-tools` | 停用 | fro-wang 的 OCR/元数据/Zotero；需要 MinerU token 与 LLM key |

## paper-reader

不需要额外安装，命令：

```json
{
  "paper-reader": {
    "type": "local",
    "command": [
      "/Users/lanwo/.local/bin/uv",
      "run",
      "--script",
      "/Users/lanwo/通用项目/Projects/paper-reader/mcp/paper_reader_mcp.py"
    ],
    "environment": { "PAPER_READER_URL": "http://127.0.0.1:8787" }
  }
}
```

工具：`list_papers`、`search_library`、`get_paper`、`read_paper`、`import_arxiv`。

## PDFMathTranslate

```bash
uv tool install "pdf2zh[backend]"
```

安装后把配置里的 `"disabled": true` 删掉或改为 `false`：

```json
{
  "pdfmathtranslate": {
    "type": "local",
    "command": ["/Users/lanwo/.local/bin/uvx", "--from", "pdf2zh", "pdf2zh", "--mcp"],
    "disabled": true
  }
}
```

许可证 AGPL-3.0；首次运行会下载版面模型，磁盘占用较大。

## fro-wang-academic-tools-mcp

需要先克隆并配置 `.env`（LLM key、MinerU token、Zotero）。配置示例：

```json
{
  "academic-tools": {
    "type": "local",
    "command": [
      "/Users/lanwo/.local/bin/uv",
      "--directory",
      "/absolute/path/to/fro-wang-academic-tools-mcp",
      "run",
      "fro-wang-academic-tools-mcp"
    ],
    "disabled": true
  }
}
```

当前仅 3 star 且未标 license，建议只作为可选工具，不做核心依赖。

## 生效方式

修改 `~/.config/opencode/opencode.json` 后，**重启 OpenCode**，再用 `opencode mcp list` 或新会话确认工具已加载。

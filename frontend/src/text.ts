/** 提取选区纯文本：剔除 KaTeX 隐藏 MathML 副本、「译」角标等装饰节点，避免公式复制成两份 */
export function rangeText(range: Range): string {
  const div = document.createElement("div");
  div.appendChild(range.cloneContents());
  // 注意：KaTeX 的可见部分 .katex-html 有时也带 aria-hidden，不能按 aria 删，
  // 只删无障碍用的 .katex-mathml 隐藏副本（否则两份都被删掉，公式整个消失）
  div.querySelectorAll(".katex-mathml, .tr-mark").forEach((n) => n.remove());
  return (div.textContent || "")
    .replace(/[ \t]+/g, " ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

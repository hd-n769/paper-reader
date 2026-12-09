import { useEffect, useState } from "react";
import { Check, Loader2, X, Zap } from "lucide-react";
import { api } from "../api";
import type { Settings } from "../types";

type Props = {
  open: boolean;
  settings: Settings | null;
  onClose: () => void;
  onSaved: (s: Settings) => void;
};

export default function SettingsModal({ open, settings, onClose, onSaved }: Props) {
  const [protocol, setProtocol] = useState("openai");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [temperature, setTemperature] = useState(0.2);
  const [autoTranslateJump, setAutoTranslateJump] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (!open) return;
    setProtocol(settings?.protocol || "openai");
    setBaseUrl(settings?.base_url || "");
    setModel(settings?.model || "");
    setTemperature(settings?.temperature ?? 0.2);
    setAutoTranslateJump(settings?.auto_translate_jump !== false);
    setApiKey("");
    setMessage(null);
  }, [open, settings]);

  if (!open) return null;

  const save = async (test = false) => {
    setBusy(true);
    setMessage(null);
    try {
      const saved = await api.saveSettings({
        protocol,
        base_url: baseUrl,
        model,
        temperature,
        auto_translate_jump: autoTranslateJump,
        ...(apiKey ? { api_key: apiKey } : {}),
      });
      onSaved(saved);
      setApiKey("");
      if (test) {
        await api.testSettings();
        setMessage({ ok: true, text: "连接成功，模型可用。" });
      } else {
        setMessage({ ok: true, text: "已保存到本地 data/settings.json。" });
      }
    } catch (e: any) {
      setMessage({ ok: false, text: e.message || "保存失败" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-mask" onMouseDown={onClose}>
      <div className="modal" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <h2>模型设置</h2>
            <p>翻译与问答都走这个模型。Key 只保存在本机，不会写入 Obsidian。</p>
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="关闭">
            <X size={18} />
          </button>
        </div>

        <div className="form-grid">
          <label>
            <span>协议</span>
            <select value={protocol} onChange={(e) => setProtocol(e.target.value)}>
              <option value="openai">OpenAI 兼容（DeepSeek / Qwen / vLLM / Ollama）</option>
              <option value="anthropic">Anthropic 兼容</option>
              <option value="mock">演示模式（不调用模型）</option>
            </select>
          </label>

          <label>
            <span>Base URL</span>
            <input
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://api.deepseek.com"
              disabled={protocol === "mock"}
            />
            <em>OpenAI 兼容填到域名或 /v1 即可，程序自动补 /chat/completions。</em>
          </label>

          <label>
            <span>模型名</span>
            <input
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder="deepseek-chat"
              disabled={protocol === "mock"}
            />
          </label>

          <label>
            <span>API Key</span>
            <input
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder={settings?.has_key ? "已保存，留空则不修改" : "sk-..."}
              disabled={protocol === "mock"}
              autoComplete="off"
            />
            <em>仅存于 data/settings.json；如使用公开仓库，请勿提交该文件。</em>
          </label>

          <label>
            <span>温度</span>
            <input
              type="number"
              min={0}
              max={1.5}
              step={0.1}
              value={temperature}
              onChange={(e) => setTemperature(Number(e.target.value))}
            />
          </label>

          <label className="check-row">
            <input
              type="checkbox"
              checked={autoTranslateJump}
              onChange={(e) => setAutoTranslateJump(e.target.checked)}
            />
            <span>点击引用跳转后自动翻译目标段落</span>
          </label>
        </div>

        {message && <div className={`notice ${message.ok ? "ok" : "bad"}`}>{message.text}</div>}

        <div className="modal-foot">
          <button
            className="btn ghost"
            onClick={() => {
              setProtocol("mock");
            }}
          >
            使用演示模式
          </button>
          <div className="spacer" />
          <button className="btn ghost" onClick={() => save(true)} disabled={busy}>
            {busy ? <Loader2 className="spin" size={15} /> : <Zap size={15} />} 保存并测试
          </button>
          <button className="btn primary" onClick={() => save(false)} disabled={busy}>
            {busy ? <Loader2 className="spin" size={15} /> : <Check size={15} />} 保存
          </button>
        </div>
      </div>
    </div>
  );
}

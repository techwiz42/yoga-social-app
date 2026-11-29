import { useEffect, useState } from "react";
import { api, type Role, type Settings as SettingsData } from "../api";
import { errorText, Notice } from "../components";
import { InstagramConnection } from "./Connection";

export function Settings({ role }: { role: Role }) {
  const [data, setData] = useState<SettingsData | null>(null);
  const [voice, setVoice] = useState("");
  const [days, setDays] = useState(7);
  const [message, setMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);

  useEffect(() => {
    api.settings().then((s) => {
      setData(s);
      setVoice(s.voice_guide);
      setDays(s.auto_approve_days);
    }).catch((e) => setMessage({ tone: "error", text: errorText(e) }));
  }, []);

  async function save() {
    try {
      const body: Partial<SettingsData> = { voice_guide: voice };
      if (role === "owner") body.auto_approve_days = days;
      const saved = await api.saveSettings(body);
      setData(saved);
      setMessage({ tone: "info", text: "Saved." });
    } catch (e) {
      setMessage({ tone: "error", text: errorText(e) });
    }
  }

  if (!data) return <p>Loading…</p>;
  return (
    <section className="settings">
      <h2>Voice</h2>
      <p className="muted">How captions should sound. Drafts follow this guide.</p>
      <textarea rows={8} value={voice} onChange={(e) => setVoice(e.target.value)} aria-label="Voice guide" />
      <h2>Review delay</h2>
      {role === "owner" ? (
        <label>
          Approve unreviewed drafts automatically after{" "}
          <input type="number" min={1} max={60} value={days} onChange={(e) => setDays(Number(e.target.value))} /> days
        </label>
      ) : (
        <p className="muted">Auto-approval after {data.auto_approve_days} days (set by the owner).</p>
      )}
      <div className="actions">
        <button className="primary" onClick={save}>Save</button>
      </div>
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <InstagramConnection role={role} />
    </section>
  );
}

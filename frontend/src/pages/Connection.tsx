import { useEffect, useState } from "react";
import { api, type Role } from "../api";
import { errorText, Notice } from "../components";

interface Status { connected: boolean; username: string | null; token_expires_at: string | null; configured: boolean }

export function InstagramConnection({ role }: { role: Role }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [message, setMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [learning, setLearning] = useState(false);

  function load() {
    api.instagramStatus().then(setStatus).catch((e) => setMessage({ tone: "error", text: errorText(e) }));
  }

  useEffect(load, []);

  async function learn() {
    setLearning(true);
    setMessage(null);
    try {
      const result = await api.learnStyle();
      setMessage({ tone: "info", text: `Read ${result.posts_read} posts and ${result.photos_read} photos.` });
    } catch (e) {
      setMessage({ tone: "error", text: errorText(e) });
    } finally {
      setLearning(false);
    }
  }

  if (message && !status) return <Notice tone={message.tone}>{message.text}</Notice>;
  if (!status) return <p>Loading…</p>;
  return (
    <div className="connection">
      <h2>Instagram</h2>
      {!status.configured && <Notice tone="info">Instagram is not set up on the server yet.</Notice>}
      {status.connected ? (
        <p>Connected as <strong>{status.username ?? "an account"}</strong>. The connection renews itself.</p>
      ) : (
        <p>Not connected. Connect the Instagram account that posts for the studio. You will be asked to sign in to Instagram.</p>
      )}
      <a className="button primary" href="/api/instagram/connect">{status.connected ? "Connect a different account" : "Connect Instagram"}</a>
      {status.connected && role === "owner" && (
        <div className="actions">
          <button disabled={learning} onClick={learn}>{learning ? "Reading posts…" : "Learn from my posts"}</button>
        </div>
      )}
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
    </div>
  );
}

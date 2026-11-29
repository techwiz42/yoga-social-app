import { useEffect, useState } from "react";
import { api } from "../api";
import { errorText, Notice } from "../components";

export function InstagramConnection() {
  const [status, setStatus] = useState<{ connected: boolean; token_expires_at: string | null; configured: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.instagramStatus().then(setStatus).catch((e) => setError(errorText(e)));
  }, []);

  if (error) return <Notice tone="error">{error}</Notice>;
  if (!status) return <p>Loading…</p>;
  return (
    <div className="connection">
      <h2>Instagram</h2>
      {!status.configured && <Notice tone="info">Instagram is not set up on the server yet.</Notice>}
      {status.connected ? (
        <p>Connected. The connection renews itself{status.token_expires_at ? ` (current token until ${status.token_expires_at.slice(0, 10)})` : ""}.</p>
      ) : (
        <p>Not connected. Connect the Instagram account that posts for the studio. You will be asked to sign in to Instagram.</p>
      )}
      <a className="button primary" href="/api/instagram/connect">{status.connected ? "Connect a different account" : "Connect Instagram"}</a>
    </div>
  );
}

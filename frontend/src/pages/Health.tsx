import { useEffect, useState } from "react";
import { api, type Health as HealthData } from "../api";
import { errorText, Notice } from "../components";

export function Health({ paused }: { paused: boolean }) {
  const [health, setHealth] = useState<HealthData | null>(null);
  const [message, setMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);

  async function load() {
    try {
      setHealth(await api.health());
    } catch (e) {
      setMessage({ tone: "error", text: errorText(e) });
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function run(label: string, action: () => Promise<unknown>) {
    try {
      await action();
      setMessage({ tone: "info", text: `${label} finished.` });
      await load();
    } catch (e) {
      setMessage({ tone: "error", text: errorText(e) });
    }
  }

  if (!health) return message ? <Notice tone="error">{message.text}</Notice> : <p>Loading…</p>;
  return (
    <section>
      <h2>Health</h2>
      <dl className="facts">
        <dt>Posting</dt>
        <dd>{paused ? "Paused" : "On"}</dd>
        <dt>Last publish run</dt>
        <dd>{health.last_publish_run ?? "None yet"}</dd>
        <dt>Open inbox items</dt>
        <dd>{health.open_inbox_items}</dd>
        <dt>Model tokens today</dt>
        <dd>{health.claude_tokens_today.toLocaleString()}</dd>
        <dt>Errors in the last 24 hours</dt>
        <dd>{health.errors_last_24h}</dd>
      </dl>
      <h2>Run now</h2>
      <div className="actions">
        <button onClick={() => run("Drafting", api.runDraft)}>Draft next month</button>
        <button onClick={() => run("Publishing", api.runPublish)} disabled={paused}>
          Publish due posts
        </button>
        <button onClick={() => run("Comment check", api.runComments)}>Check comments</button>
        <a className="button" href="/api/audit.csv">Download audit log</a>
      </div>
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
    </section>
  );
}

import { useState } from "react";
import { api, type ClassSetHit } from "../api";
import { errorText, Notice } from "../components";

export function Search() {
  const [intention, setIntention] = useState("");
  const [n, setN] = useState(5);
  const [hits, setHits] = useState<ClassSetHit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);

  async function search() {
    setBusy(true);
    setMessage(null);
    try {
      const found = await api.searchClassSets(intention, n);
      setHits(found);
      if (found.length === 0) setMessage({ tone: "info", text: "No class sets fit that intention." });
    } catch (e) {
      setMessage({ tone: "error", text: errorText(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <h2>Find a class set</h2>
      <p className="muted">Describe what you want the class to do. Results are matched by meaning, not by words.</p>
      <textarea
        rows={3}
        value={intention}
        onChange={(e) => setIntention(e.target.value)}
        placeholder="For example: quieting, not sleepy"
        aria-label="Intention"
      />
      <div className="toolbar">
        <label>
          Show{" "}
          <input type="number" min={1} max={50} value={n} onChange={(e) => setN(Number(e.target.value))} aria-label="Number of results" />{" "}
          best
        </label>
        <button className="primary" disabled={busy || intention.trim() === ""} onClick={search}>
          {busy ? "Searching…" : "Search"}
        </button>
      </div>
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      {hits && hits.length > 0 && (
        <ol className="list">
          {hits.map((hit) => (
            <li key={hit.id} className="card">
              <p className="kind">{hit.title}</p>
              <p>{hit.reason}</p>
              <a href={hit.link} target="_blank" rel="noreferrer">Open in Drive</a>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

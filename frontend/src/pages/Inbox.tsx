import { useEffect, useState } from "react";
import { api, type InboxItem } from "../api";
import { errorText, Notice } from "../components";

export function Inbox() {
  const [items, setItems] = useState<InboxItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      setItems(await api.inbox());
    } catch (e) {
      setError(errorText(e));
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function resolve(id: number) {
    try {
      await api.resolve(id);
      await load();
    } catch (e) {
      setError(errorText(e));
    }
  }

  if (items === null) return <p>Loading…</p>;
  return (
    <section>
      <h2>Needs you</h2>
      {error && <Notice tone="error">{error}</Notice>}
      {items.length === 0 && <p className="muted">Nothing waiting. Nice work.</p>}
      <ul className="list">
        {items.map((item) => (
          <li key={item.id} className="card">
            <p className="kind">{item.kind === "comment" ? "Comment" : item.kind === "owner_alert" ? "Alert" : "Item"}</p>
            <p>{item.detail}</p>
            <button onClick={() => resolve(item.id)}>Mark done</button>
          </li>
        ))}
      </ul>
    </section>
  );
}

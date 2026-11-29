import { useEffect, useState } from "react";
import { api, type MediaItem, type Post } from "../api";
import { errorText, Notice } from "../components";

export function ClassPost() {
  const [sets, setSets] = useState<{ id: number; title: string; summary: string }[]>([]);
  const [photos, setPhotos] = useState<MediaItem[]>([]);
  const [dates, setDates] = useState<string[]>([]);
  const [setId, setSetId] = useState<number | "">("");
  const [mediaId, setMediaId] = useState<number | "">("");
  const [date, setDate] = useState("");
  const [time, setTime] = useState("18:00");
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState<Post | null>(null);
  const [message, setMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);

  useEffect(() => {
    Promise.all([api.classSets(), api.media(), api.suggestedDates()])
      .then(([s, m, d]) => {
        setSets(s);
        setPhotos(m.filter((p) => p.score !== null && (!p.people_present || p.has_release)));
        setDates(d);
        setDate(d[0] ?? "");
      })
      .catch((e) => setMessage({ tone: "error", text: errorText(e) }));
  }, []);

  async function draft() {
    if (setId === "" || mediaId === "") return;
    setBusy(true);
    setMessage(null);
    try {
      const post = await api.createClassPost({ class_set_id: setId, media_id: mediaId, date, time });
      setMade(post);
      setMessage({ tone: "info", text: "Drafted. It is in Review for approval." });
    } catch (e) {
      setMessage({ tone: "error", text: errorText(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <h2>New class post</h2>
      <p className="muted">Pick the set and the photo, then the date and time of the class. Regular days are Wednesday and Saturday; enter any other date for a substitution.</p>
      <label className="field">Class set
        <select value={setId} onChange={(e) => setSetId(e.target.value === "" ? "" : Number(e.target.value))} aria-label="Class set">
          <option value="">Choose a class set</option>
          {sets.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
        </select>
      </label>
      <label className="field">Photo
        <select value={mediaId} onChange={(e) => setMediaId(e.target.value === "" ? "" : Number(e.target.value))} aria-label="Photo">
          <option value="">Choose a photo</option>
          {photos.map((p) => <option key={p.id} value={p.id}>Photo {p.id}{p.notes ? ` — ${p.notes}` : ""}</option>)}
        </select>
      </label>
      <div className="toolbar">
        <label className="field">Date
          <input type="date" value={date} onChange={(e) => setDate(e.target.value)} aria-label="Class date" />
        </label>
        <label className="field">Time
          <input type="time" value={time} onChange={(e) => setTime(e.target.value)} aria-label="Class time" />
        </label>
      </div>
      {dates.length > 0 && (
        <p className="muted">Next regular days: {dates.map((d) => (
          <button key={d} className="chip" onClick={() => setDate(d)}>{d}</button>
        ))}</p>
      )}
      <button className="primary" disabled={busy || setId === "" || mediaId === "" || !date || !time} onClick={draft}>
        {busy ? "Drafting…" : "Draft the post"}
      </button>
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      {made && (
        <article className="card">
          <p className="caption">{made.caption}</p>
          {made.flag_reason && <p className="flag">Held: {made.flag_reason}</p>}
        </article>
      )}
    </section>
  );
}

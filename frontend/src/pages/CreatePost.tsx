import { useEffect, useState } from "react";
import { api, ApiError, type MediaItem, type Post, type Role } from "../api";
import { errorText, Notice } from "../components";
import { PostCard, Thumbnail } from "./Review";
import { PhotoLibrary } from "./PhotoLibrary";

interface SetHit { id: number; title: string; reason: string; link: string }
interface PhotoHit { id: number; notes: string; reason: string }

function printSet(link: string) {
  // Open the set in its own tab. Printing from a hidden frame is ignored by most PDF viewers.
  window.open(link, "_blank", "noopener");
}

function todayLocal(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function CreatePost({ role }: { role: Role }) {
  const [intention, setIntention] = useState("");
  const [n, setN] = useState(5);
  const [sets, setSets] = useState<SetHit[] | null>(null);
  const [photos, setPhotos] = useState<PhotoHit[] | null>(null);
  const [setIds, setSetIds] = useState<number[]>([]);
  const [photoId, setPhotoId] = useState<number | null>(null);
  const [date, setDate] = useState(todayLocal());
  const [time, setTime] = useState("");
  const [searching, setSearching] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [made, setMade] = useState<Post | null>(null);
  const [message, setMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [draftMessage, setDraftMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [media, setMedia] = useState<MediaItem[]>([]);


  async function search() {
    setSearching(true);
    setMessage(null);
    setSetIds([]);
    setPhotoId(null);
    try {
      const [setResult, photoResult] = await Promise.allSettled([
        api.searchClassSets(intention, n),
        api.searchPhotos(intention, n),
      ]);
      const errors: string[] = [];
      if (setResult.status === "fulfilled") setSets(setResult.value);
      else errors.push(`Class sets: ${errorText(setResult.reason)}`);
      if (photoResult.status === "fulfilled") setPhotos(photoResult.value);
      else errors.push(`Photos: ${errorText(photoResult.reason)}`);
      if (errors.length > 0) setMessage({ tone: "error", text: errors.join(" ") });
    } finally {
      setSearching(false);
    }
  }

  useEffect(() => {
    api.media().then(setMedia).catch((e: unknown) => setDraftMessage({ tone: "error", text: errorText(e) }));
  }, []);

  async function cardAction(action: () => Promise<unknown>, done: string) {
    try {
      await action();
      setDraftMessage({ tone: "info", text: done });
      setMedia(await api.media());
      if (made) {
        const month = date.slice(0, 7);
        const current = (await api.posts(month)).find((p) => p.id === made.id);
        setMade(current ?? null);
      }
    } catch (e) {
      setDraftMessage({ tone: "error", text: errorText(e) });
    }
  }

  async function draft() {
    if (photoId === null) return;
    if (setIds.length === 0 && intention.trim() === "") return;
    // With no event time, no event date goes on the post either.
    const eventDate = time ? date : "";
    setDrafting(true);
    setDraftMessage(null);
    try {
      const post = setIds.length > 0
        ? await api.createClassPost({ class_set_ids: setIds, media_id: photoId, date: eventDate, time })
        : await api.createTextPost({ text: intention.trim(), media_id: photoId, date: eventDate, time });
      setMade(post);
      setDraftMessage({ tone: "info", text: "Drafted. It is in Review for approval." });
    } catch (e) {
      setDraftMessage({ tone: "error", text: `Not drafted: ${e instanceof ApiError ? e.message : errorText(e)}` });
    } finally {
      setDrafting(false);
    }
  }

  return (
    <section>
      <h2>Create post</h2>
      <p className="muted">Describe the class or the mood, and search the class sets and the photos. Choose one of each, then a date and time.</p>
      <textarea rows={2} value={intention} onChange={(e) => setIntention(e.target.value)} aria-label="Intention"
        placeholder="For example: quieting, not sleepy" />
      <div className="toolbar">
        <label>Show <input type="number" min={1} max={50} value={n} aria-label="Number of results"
          onChange={(e) => setN(Number(e.target.value))} /> best</label>
        <button className="primary" disabled={searching || intention.trim() === ""} onClick={search}>
          {searching ? "Searching…" : "Search"}
        </button>
      </div>
      {message && <Notice tone={message.tone}>{message.text}</Notice>}

      {sets && sets.length > 0 && (
        <>
          <h3>Class sets</h3>
          <ol className="list">
            {sets.map((hit) => (
              <li key={hit.id} className={`card choice ${setIds.includes(hit.id) ? "selected" : ""}`}>
                <label>
                  <input type="checkbox" checked={setIds.includes(hit.id)}
                    onChange={() => setSetIds((current) => current.includes(hit.id)
                      ? current.filter((id) => id !== hit.id) : [...current, hit.id])} />
                  <strong> {hit.title}</strong>
                </label>
                <p>{hit.reason}</p>
                <p className="actions">
                  <a className="button" href={hit.link} target="_blank" rel="noreferrer">Open the set</a>
                  <button onClick={() => printSet(hit.link)}>Print the set</button>
                </p>
              </li>
            ))}
          </ol>
        </>
      )}

      {photos && photos.length > 0 && (
        <>
          <h3>Photos</h3>
          <ol className="list">
            {photos.map((hit) => (
              <li key={hit.id} className={`card choice ${photoId === hit.id ? "selected" : ""}`}>
                <label>
                  <input type="radio" name="photo" checked={photoId === hit.id} onChange={() => setPhotoId(hit.id)} />
                  <strong> Photo {hit.id}</strong>
                </label>
                <Thumbnail id={hit.id} alt={`Photo ${hit.id}`} />
                <p>{hit.notes}</p>
                <p className="muted">{hit.reason}</p>
              </li>
            ))}
          </ol>
        </>
      )}

      <PhotoLibrary selectedId={photoId} onSelect={(id) => setPhotoId(id === -1 ? null : id)} />

      {(sets !== null || photos !== null) && (
        <div className="draft-box">
          <div className="toolbar">
            <label className="field">Date
              <input type="date" value={date} onChange={(e) => setDate(e.target.value)} aria-label="Class date" />
            </label>
            <label className="field">Time
              <input type="time" value={time} onChange={(e) => setTime(e.target.value)} aria-label="Class time" />
            </label>
          </div>
          <button className="primary"
            disabled={drafting || (setIds.length === 0 && intention.trim() === "") || photoId === null}
            onClick={draft}>
            {drafting ? "Drafting…" : "Draft the post"}
          </button>
          {draftMessage && <Notice tone={draftMessage.tone}>{draftMessage.text}</Notice>}
        </div>
      )}

      {made && (
        <PostCard post={made} role={role} media={media} onAction={cardAction} />
      )}
      {!made && photoId !== null && (
        <div className="card ig-preview">
          <h3>Preview</h3>
          <Thumbnail id={photoId} alt={`Photo ${photoId}`} />
          <p className="muted">The caption is written when you press Draft the post, from the class set or from your description.</p>
        </div>
      )}
    </section>
  );
}

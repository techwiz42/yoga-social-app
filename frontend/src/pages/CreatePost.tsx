import { useEffect, useState } from "react";
import { api, ApiError, type Post } from "../api";
import { errorText, Notice } from "../components";
import { Thumbnail } from "./Review";
import { PhotoLibrary } from "./PhotoLibrary";

interface SetHit { id: number; title: string; reason: string; link: string }
interface PhotoHit { id: number; notes: string; reason: string }

function printSet(link: string) {
  const frame = document.createElement("iframe");
  frame.style.position = "fixed";
  frame.style.width = "0";
  frame.style.height = "0";
  frame.style.border = "0";
  frame.src = link;
  frame.onload = () => {
    frame.contentWindow?.focus();
    frame.contentWindow?.print();
    setTimeout(() => frame.remove(), 60000);
  };
  document.body.appendChild(frame);
}

export function CreatePost() {
  const [intention, setIntention] = useState("");
  const [n, setN] = useState(5);
  const [sets, setSets] = useState<SetHit[] | null>(null);
  const [photos, setPhotos] = useState<PhotoHit[] | null>(null);
  const [setId, setSetId] = useState<number | null>(null);
  const [photoId, setPhotoId] = useState<number | null>(null);
  const [dates, setDates] = useState<string[]>([]);
  const [date, setDate] = useState("");
  const [time, setTime] = useState("18:00");
  const [searching, setSearching] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [made, setMade] = useState<Post | null>(null);
  const [message, setMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [draftMessage, setDraftMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);

  useEffect(() => {
    api.suggestedDates().then((d) => {
      setDates(d);
      setDate(d[0] ?? "");
    }).catch((e) => setMessage({ tone: "error", text: errorText(e) }));
  }, []);

  async function search() {
    setSearching(true);
    setMessage(null);
    setSetId(null);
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

  async function postIt() {
    if (!made) return;
    try {
      setMade(await api.postIt(made.id));
      setMessage({ tone: "info", text: "Approved. It will go out at the next publishing run." });
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : errorText(e) });
    }
  }

  async function draft() {
    if (setId === null || photoId === null) return;
    setDrafting(true);
    setDraftMessage(null);
    try {
      const post = await api.createClassPost({ class_set_id: setId, media_id: photoId, date, time });
      setMade(post);
      setDraftMessage({ tone: "info", text: "Drafted. It is in Review for approval, or press Post It." });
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
              <li key={hit.id} className={`card choice ${setId === hit.id ? "selected" : ""}`}>
                <label>
                  <input type="radio" name="set" checked={setId === hit.id} onChange={() => setSetId(hit.id)} />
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
          {dates.length > 0 && (
            <p className="muted">Regular days: {dates.map((d) => (
              <button key={d} className="chip" onClick={() => setDate(d)}>{d}</button>
            ))}</p>
          )}
          <button className="primary" disabled={drafting || setId === null || photoId === null || !date || !time}
            onClick={draft}>
            {drafting ? "Drafting…" : "Draft the post"}
          </button>
          {draftMessage && <Notice tone={draftMessage.tone}>{draftMessage.text}</Notice>}
        </div>
      )}

      {(photoId !== null || made) && (
        <div className="card ig-preview">
          <h3>Preview as it will be posted</h3>
          {made ? (
            <img
              className="thumb"
              src={`/api/posts/${made.id}/image`}
              alt={`Post preview ${made.id}`}
              onError={(event) => {
                event.currentTarget.replaceWith(Object.assign(document.createElement("video"), {
                  className: "thumb",
                  controls: true,
                  src: `/api/posts/${made.id}/video`,
                }));
              }}
            />
          ) : (
            photoId !== null && <Thumbnail id={photoId} alt={`Photo ${photoId}`} />
          )}
          {made ? (
            <>
              <p className="caption">{made.caption}</p>
              {made.hashtags.length > 0 && <p className="tags">{made.hashtags.map((t) => `#${t}`).join(" ")}</p>}
              {made.flag_reason && <p className="flag">Held: {made.flag_reason}</p>}
              {made.status === "draft" && (
                <button className="primary" onClick={postIt}>Post It</button>
              )}
            </>
          ) : (
            <p className="muted">The caption is drafted from the class set when you press Draft.</p>
          )}
        </div>
      )}
    </section>
  );
}

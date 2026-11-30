import { useEffect, useState } from "react";
import { api, ApiError, uploadMedia, type MediaItem, type Post } from "../api";
import { errorText, Notice } from "../components";

function tomorrowAtNine(): { date: string; time: string } {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  const pad = (n: number) => String(n).padStart(2, "0");
  return { date: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, time: "09:00" };
}

export function SinglePost() {
  const [media, setMedia] = useState<MediaItem[]>([]);
  const [mediaId, setMediaId] = useState<number | null>(null);
  const [caption, setCaption] = useState("");
  const [tags, setTags] = useState("");
  const [when, setWhen] = useState(tomorrowAtNine());
  const [made, setMade] = useState<Post | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.media().then(setMedia).catch((e: unknown) => setError(errorText(e)));
  }, []);

  const choices = media.filter((m) => m.score !== null || m.kind === "video");
  const [showLibrary, setShowLibrary] = useState(false);

  async function remove(id: number) {
    if (!window.confirm("Remove this photo from the library? It will no longer be offered for posts.")) return;
    try {
      await api.removeMedia(id);
      setMedia((current) => current.filter((m) => m.id !== id));
      if (mediaId === id) setMediaId(null);
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function upload(file: File) {
    setError(null);
    try {
      await uploadMedia(file);
      setMedia(await api.media());
    } catch (e) {
      setError(e instanceof ApiError ? e.message : errorText(e));
    }
  }

  async function postNow() {
    if (!made) return;
    setError(null);
    try {
      setMade(await api.postIt(made.id));
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function create() {
    if (mediaId === null) return;
    setError(null);
    try {
      const post = await api.createSinglePost({
        media_id: mediaId,
        caption,
        hashtags: tags.split(/[\s,]+/).filter(Boolean),
        date: when.date,
        time: when.time,
      });
      setMade(post);
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <section className="card">
      <h3>Single post</h3>
      <p className="muted">A post with its own photo or video and caption, not tied to a class. It goes into review as a draft.</p>
      <div className="toolbar">
        <button type="button" onClick={() => setShowLibrary(!showLibrary)}>
          {showLibrary ? "Hide photo library" : `Show photo library (${choices.length})`}
        </button>
        <label className="upload">
          Upload a photo or video
          <input
            type="file"
            accept="image/jpeg,image/png,video/mp4,video/quicktime"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void upload(file);
              e.target.value = "";
            }}
          />
        </label>
      </div>
      {showLibrary && (
        <div className="photo-grid" role="listbox" aria-label="Choose a photo or video">
          {choices.map((m) => (
            <div key={m.id} className="photo-tile">
              <button
                type="button"
                role="option"
                aria-selected={mediaId === m.id}
                className={mediaId === m.id ? "photo-choice chosen" : "photo-choice"}
                onClick={() => setMediaId(m.id)}
              >
                <img src={`/api/media/${m.id}/thumbnail`} alt={`${m.kind === "video" ? "Video" : "Photo"} ${m.id}`} loading="lazy" />
                <span className="small">{m.kind === "video" ? "Video" : "Photo"}</span>
              </button>
              <button type="button" className="small" onClick={() => remove(m.id)}>Remove</button>
            </div>
          ))}
        </div>
      )}
      <textarea rows={3} value={caption} onChange={(e) => setCaption(e.target.value)} aria-label="Caption"
        placeholder="The first sentence becomes the headline on the picture." />
      <input value={tags} onChange={(e) => setTags(e.target.value)} aria-label="Hashtags" placeholder="yoga, breathwork" />
      <div className="toolbar">
        <input type="date" value={when.date} aria-label="Date" onChange={(e) => setWhen({ ...when, date: e.target.value })} />
        <input type="time" value={when.time} aria-label="Time" onChange={(e) => setWhen({ ...when, time: e.target.value })} />
        <button className="primary" disabled={mediaId === null || caption.trim() === ""} onClick={create}>
          Create draft
        </button>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {made && (
        <div className="ig-preview">
          <h4>Preview as it will be posted</h4>
          <p className="small">Status: {made.status}</p>
          {made.status === "draft" && (
            <button className="primary" onClick={postNow}>Post It</button>
          )}
          {made.media_ids.length > 0 && media.find((m) => m.id === made.media_ids[0])?.kind === "video" && (
            <video className="thumb" controls preload="metadata" src={`/api/posts/${made.id}/video`} />
          )}
          {made.media_ids.length > 0 && media.find((m) => m.id === made.media_ids[0])?.kind !== "video" && (
            <img className="thumb" src={`/api/posts/${made.id}/image`} alt={`Post preview ${made.id}`} />
          )}
          {made.flag_reason && <p className="flag">Held: {made.flag_reason}</p>}
        </div>
      )}
    </section>
  );
}

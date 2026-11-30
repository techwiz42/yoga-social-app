import { useEffect, useState } from "react";
import { api, ApiError, uploadMedia, type MediaItem } from "../api";
import { errorText, Notice } from "../components";

export function PhotoLibrary({ selectedId, onSelect }: { selectedId: number | null; onSelect: (id: number) => void }) {
  const [media, setMedia] = useState<MediaItem[]>([]);
  const [showLibrary, setShowLibrary] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.media().then(setMedia).catch((e: unknown) => setError(errorText(e)));
  }, []);

  const choices = media.filter((m) => m.score !== null || m.kind === "video");

  async function upload(file: File) {
    setError(null);
    try {
      await uploadMedia(file);
      setMedia(await api.media());
    } catch (e) {
      setError(e instanceof ApiError ? e.message : errorText(e));
    }
  }

  async function remove(id: number) {
    if (!window.confirm("Remove this photo from the library? It will no longer be offered for posts.")) return;
    try {
      await api.removeMedia(id);
      setMedia((current) => current.filter((m) => m.id !== id));
      if (selectedId === id) onSelect(-1);
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <section className="card">
      <h3>Photo library</h3>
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
      {error && <Notice tone="error">{error}</Notice>}
      {showLibrary && (
        <div className="photo-grid" role="listbox" aria-label="Choose a photo or video">
          {choices.map((m) => (
            <div key={m.id} className="photo-tile">
              <button
                type="button"
                role="option"
                aria-selected={selectedId === m.id}
                className={selectedId === m.id ? "photo-choice chosen" : "photo-choice"}
                onClick={() => onSelect(m.id)}
              >
                <img src={`/api/media/${m.id}/thumbnail`} alt={`${m.kind === "video" ? "Video" : "Photo"} ${m.id}`} loading="lazy" />
                <span className="small">{m.kind === "video" ? "Video" : "Photo"}</span>
              </button>
              <button type="button" className="photo-remove" aria-label={`Remove photo ${m.id}`} title="Remove from library"
                onClick={() => remove(m.id)}>×</button>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

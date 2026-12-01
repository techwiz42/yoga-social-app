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

  const choices = media;

  const [progress, setProgress] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);

  /** Several files at once, one after another; each failure is reported by name. */
  async function upload(files: File[]) {
    const usable = files.filter((f) => /\.(jpe?g|png|mp4|mov)$/i.test(f.name) || f.type.startsWith("image/") || f.type.startsWith("video/"));
    if (usable.length === 0) {
      setError("Only JPEG, PNG, MP4 and MOV files can be uploaded.");
      return;
    }
    setError(null);
    const failures: string[] = [];
    for (let i = 0; i < usable.length; i++) {
      setProgress(`Uploading ${i + 1} of ${usable.length}…`);
      try {
        await uploadMedia(usable[i]);
      } catch (e) {
        failures.push(`${usable[i].name}: ${e instanceof ApiError ? e.message : errorText(e)}`);
      }
    }
    setProgress(null);
    if (failures.length > 0) setError(failures.join(" "));
    try {
      setMedia(await api.media());
    } catch (e) {
      setError(errorText(e));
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
          Upload photos or videos
          <input
            type="file"
            multiple
            accept="image/jpeg,image/png,video/mp4,video/quicktime"
            disabled={progress !== null}
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              if (files.length > 0) void upload(files);
              e.target.value = "";
            }}
          />
        </label>
        {progress && <span className="muted small">{progress}</span>}
      </div>
      <div
        className={dragging ? "drop-zone dragging" : "drop-zone"}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          const files = Array.from(e.dataTransfer.files);
          if (files.length > 0) void upload(files);
        }}
      >
        Drop photos or videos here, for example from the Photos app.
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
                <span className="small">
                  {m.kind === "video" ? "Video" : m.score === null ? "Not yet reviewed" : "Photo"}
                </span>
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

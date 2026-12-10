import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, uploadMedia, type AudioTrack, type MediaItem, type Post, type Role } from "../api";
import { errorText, Notice } from "../components";
import { VoiceOver } from "../VoiceOver";
import { Film, Pencil, Upload } from "lucide-react";
import {
  canApprove,
  canEdit,
  canSkip,
  currentMonthKey,
  formatHashtags,
  groupByDay,
  pacificParts,
  parseHashtags,
  STATUS_LABEL,
} from "../lib/posts";

/** This month and the following months, as YYYY-MM keys. */
function monthRange(now: Date, count: number): string[] {
  const [year, month] = currentMonthKey(now).split("-").map(Number);
  return Array.from({ length: count }, (_, i) => {
    const d = new Date(Date.UTC(year, month - 1 + i, 1));
    return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
  });
}

function monthLabel(key: string): string {
  const [year, month] = key.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, 1)).toLocaleString("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
}

export function Review({ role }: { role: Role }) {
  const candidates = useMemo(() => monthRange(new Date(), 13), []);
  const [months, setMonths] = useState<string[]>([candidates[0]]);
  const [month, setMonth] = useState(candidates[0]);
  const [chosen, setChosen] = useState(false);
  const [posts, setPosts] = useState<Post[] | null>(null);
  const [media, setMedia] = useState<MediaItem[]>([]);
  const [message, setMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const [loadedPosts, loadedMedia] = await Promise.all([api.posts(month), api.media()]);
      setPosts(loadedPosts);
      setMedia(loadedMedia);
    } catch (e) {
      setMessage({ tone: "error", text: errorText(e) });
    }
  }, [month]);

  useEffect(() => {
    if (chosen) return;
    let cancelled = false;
    (async () => {
      // Every month that has posts is offered; the page opens on the earliest one.
      const counts = await Promise.all(candidates.map((c) => api.posts(c).then((p) => p.length).catch(() => 0)));
      const withPosts = candidates.filter((_, i) => counts[i] > 0);
      const list = withPosts.includes(candidates[0]) ? withPosts : [candidates[0], ...withPosts];
      if (!cancelled) {
        setMonths(list);
        setMonth(withPosts[0] ?? candidates[0]);
        setChosen(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [chosen, candidates]);

  useEffect(() => {
    if (chosen) void load();
  }, [chosen, load]);

  async function act(action: () => Promise<unknown>, done: string) {
    try {
      await action();
      setMessage({ tone: "info", text: done });
      await load();
    } catch (e) {
      setMessage({ tone: "error", text: errorText(e) });
    }
  }

  if (posts === null) return <p>Loading…</p>;
  const waiting = posts.filter((p) => p.status === "draft").length;
  const approvable = posts.filter((p) => p.status === "draft" && p.scheduled_at).length;
  const groups = groupByDay(posts);

  return (
    <section>
      <div className="toolbar">
        <select value={month} onChange={(e) => setMonth(e.target.value)} aria-label="Month">
          {months.map((m) => (
            <option key={m} value={m}>{monthLabel(m)}</option>
          ))}
        </select>
        <button
          className="primary"
          disabled={approvable === 0}
          onClick={() => act(() => api.approveMonth(month), `Approved ${approvable} posts.`)}
        >
          Approve all {approvable} with a publish date
        </button>
        <button
          disabled={waiting === 0}
          onClick={() => {
            if (window.confirm(`Delete ${waiting} waiting posts for ${monthLabel(month)}? They will be removed from the lists.`))
              void act(() => api.deleteWaiting(month), `Deleted ${waiting} posts.`);
          }}
        >
          Delete all {waiting} waiting
        </button>
      </div>
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      {posts.length === 0 && <p className="muted">No posts for this month yet.</p>}
      {groups.map((group) => (
        <div key={group.day} className="day">
          <h3>{group.day === "Unscheduled" ? group.day : new Date(`${group.day}T12:00:00`).toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" })}</h3>
          {group.posts.map((post) => (
            <PostCard
              key={post.id}
              post={post}
              role={role}
              media={media}
              onAction={act}
            />
          ))}
        </div>
      ))}
    </section>
  );
}

interface CardProps {
  post: Post;
  role: Role;
  media: MediaItem[];
  onAction: (action: () => Promise<unknown>, done: string) => Promise<void>;
}

export function Thumbnail({ id, alt }: { id: number; alt: string }) {
  return <img className="thumb" src={`/api/media/${id}/thumbnail`} alt={alt} loading="lazy" />;
}

function PublishDate({ post, onAction }: { post: Post; onAction: CardProps["onAction"] }) {
  const current = post.scheduled_at ? pacificParts(post.scheduled_at) : { date: "", time: "" };
  const [date, setDate] = useState(current.date);
  const [time, setTime] = useState(current.time);
  return (
    <div className="publish-date">
      <label className="field">Publish on
        <input type="date" value={date} onChange={(e) => setDate(e.target.value)} aria-label="Publish date" />
      </label>
      <label className="field">at
        <input type="time" value={time} onChange={(e) => setTime(e.target.value)} aria-label="Publish time" />
      </label>
      <div className="field">
        <span aria-hidden="true">&nbsp;</span>
        <button
          className="good save-date"
          disabled={!date || !time}
          onClick={() => onAction(() => api.setPublishDate(post.id, date, time), "Publish date saved.")}
        >
          Save Date
        </button>
      </div>
    </div>
  );
}

// A media item the library list leaves out (a reel is hidden from the library) still belongs to its post.
function hiddenMediaItem(post: Post, id: number): MediaItem | undefined {
  const kind = post.media_kinds?.[String(id)];
  if (kind !== "photo" && kind !== "video") return undefined;
  return { id, kind, score: null, people_present: kind === "video", has_release: true, style_fit: null, notes: null };
}

function AudioPicker({ post, isPhoto, onAction }: { post: Post; isPhoto: boolean; onAction: CardProps["onAction"] }) {
  const [query, setQuery] = useState("");
  const [tracks, setTracks] = useState<AudioTrack[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [busyLabel, setBusyLabel] = useState<string | null>(null);
  const busy = busyLabel !== null;
  const [error, setError] = useState<string | null>(null);

  async function search() {
    setSearching(true);
    setError(null);
    try {
      setTracks(await api.searchAudio(query));
    } catch (e) {
      setError(errorText(e));
      setTracks(null);
    } finally {
      setSearching(false);
    }
  }

  async function change(action: () => Promise<unknown>, done: string, label: string) {
    setBusyLabel(label);
    setError(null);
    try {
      await action();
      setTracks(null);
      await onAction(async () => {}, done);
    } catch (e) {
      setError(`The music was not changed: ${errorText(e)}`);
    } finally {
      setBusyLabel(null);
    }
  }

  return (
    <div className="audio-picker">
      {post.audio_title && post.audio_preview_url && (
        <audio className="track-audio" controls preload="none" src={post.audio_preview_url} aria-label={`Preview of ${post.audio_title}`} />
      )}
      <p className="small">
        Music: {post.audio_title ?? "none"}
        {post.audio_title && (
          <button className="compact" disabled={busy}
            onClick={() => change(() => api.setAudio(post.id, null, null), "Music removed.", "Removing music…")}>
            Remove music
          </button>
        )}
      </p>
      {post.audio_title && !post.audio_preview_url && (
        <p className="muted small">Instagram offers no preview of this track, so you will not hear it here. It is added when the post is published.</p>
      )}
      {isPhoto && <p className="muted small">A picture with music is published as a Reel of up to 60 seconds.</p>}
      <div className="toolbar">
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search Instagram music"
          aria-label="Search Instagram music" />
        <button className="compact" disabled={searching || busy} onClick={search}>{searching ? "Searching…" : "Search music"}</button>
      </div>
      {busyLabel && (
        <div className="busy-modal" role="dialog" aria-modal="true" aria-live="polite" aria-label={busyLabel}>
          <div className="busy-card">
            <span className="spinner" aria-hidden="true" />
            <p>{busyLabel}</p>
          </div>
        </div>
      )}
      {error && <Notice tone="error">{error}</Notice>}
      {tracks && tracks.length === 0 && <p className="muted">No tracks found.</p>}
      {tracks && tracks.length > 0 && (
        <ul className="list">
          {tracks.map((t) => (
            <li key={t.id} className="track-row">
              {t.preview_url && (
                <audio className="track-audio" controls preload="none" src={t.preview_url} aria-label={`Preview of ${t.title}`} />
              )}
              <button className="compact" disabled={busy}
                onClick={() => change(
                  () => api.setAudio(post.id, t.id, t.title, t.preview_url || null, t.duration_seconds || null),
                  isPhoto ? "Music added; the picture is now a Reel." : "Music added.",
                  isPhoto ? "Adding music and making your Reel… this can take a minute" : "Adding music…")}>
                {t.title}{t.artist ? ` · ${t.artist}` : ""}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function VideoUpload({ post, onAttached }: { post: Post; onAttached: () => Promise<void> }) {
  const [status, setStatus] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function upload(file: File) {
    setBusy(true);
    setStatus({ tone: "info", text: `Uploading ${file.name}…` });
    try {
      const uploaded = await uploadMedia(file);
      await api.swapMedia(post.id, [uploaded.id]);
      setStatus({ tone: "info", text: `${file.name} is attached to this post.` });
      await onAttached();
    } catch (e) {
      setStatus({ tone: "error", text: `The video was not attached: ${errorText(e)}` });
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="upload-status">
      <label className="upload icon-button" aria-label="Upload a video" title="Upload a video">
        {busy ? "…" : (
          <span className="icon-pair" aria-hidden="true">
            <Upload size={16} strokeWidth={2} />
            <Film size={16} strokeWidth={2} />
          </span>
        )}
        <input
          type="file"
          accept=".mp4,.mov,video/mp4,video/quicktime"
          disabled={busy}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) void upload(file);
          }}
        />
      </label>
      {status && <Notice tone={status.tone}>{status.text}</Notice>}
    </span>
  );
}

export function PostCard({ post, media, onAction }: CardProps) {
  const [editing, setEditing] = useState(false);
  const [caption, setCaption] = useState(post.caption);
  const [tags, setTags] = useState(formatHashtags(post.hashtags));
  const [swapping, setSwapping] = useState(false);
  const [photo, setPhoto] = useState<number | null>(null);
  const video = useRef<HTMLVideoElement>(null);

  const scored = media.filter((m) => m.score !== null || m.kind === "video");
  const photos = post.media_ids
    .map((id) => media.find((m) => m.id === id) ?? hiddenMediaItem(post, id))
    .filter((m): m is MediaItem => m !== undefined);
  const first = photos[0];

  return (
    <article className={`card status-${post.status}`}>
      <header className="card-head">

        <span className="platforms">Instagram</span>
        <span className={`badge ${post.status}`}>{STATUS_LABEL[post.status]}</span>
      </header>
      {post.flag_reason && <p className="flag">Held: {post.flag_reason}</p>}
      {post.error && <p className="flag">Publish error: {post.error}</p>}

      <div className="ig-preview">
        {first?.kind === "video" && (
          <video ref={video} className="thumb" controls preload="metadata"
            src={`/api/posts/${post.id}/video?m=${first.id}&v=${post.voiceover ?? ""}&a=${encodeURIComponent(post.audio_title ?? "")}`} />
        )}
        {first && first.kind !== "video" && (
          <img
            className="thumb"
            src={`/api/posts/${post.id}/image?m=${first.id}`}
            alt={`Post preview ${post.id}`}
            loading="lazy"
            onError={(event) => {
              event.currentTarget.onerror = null;
              event.currentTarget.src = `/api/media/${first.id}/thumbnail`;
            }}
          />
        )}
        {first && first.people_present && !first.has_release && (
          <p className="flag">Someone in this photo asked not to appear, so it will not publish.
            <button onClick={() => onAction(() => api.setRelease(first.id, true), "Allowed again.")}>
              Allow again
            </button>
          </p>
        )}
        {editing ? (
          <div className="editor">
            <textarea rows={4} value={caption} onChange={(e) => setCaption(e.target.value)} aria-label="Caption" />
            <input value={tags} onChange={(e) => setTags(e.target.value)} aria-label="Hashtags" />
            <div className="actions">
              <button
                className="primary"
                onClick={async () => {
                  await onAction(() => api.editPost(post.id, caption, parseHashtags(tags)), "Caption saved.");
                  setEditing(false);
                }}
              >
                Save caption
              </button>
              <button onClick={() => setEditing(false)}>Cancel</button>
            </div>
          </div>
        ) : (
          <>
            <p className="caption">{post.caption}</p>
            {post.hashtags.length > 0 && <p className="tags">{formatHashtags(post.hashtags)}</p>}
          </>
        )}
      </div>

      {swapping && (
        <div className="swap">
          <div className="photo-grid" role="listbox" aria-label="Choose a photo">
            {scored.map((m) => (
              <button
                key={m.id}
                type="button"
                role="option"
                aria-selected={photo === m.id}
                className={photo === m.id ? "photo-choice chosen" : "photo-choice"}
                onClick={() => setPhoto(m.id)}
                title={m.notes ?? `Photo ${m.id}`}
              >
                <img src={`/api/media/${m.id}/thumbnail`} alt={`${m.kind === "video" ? "Video" : "Photo"} ${m.id}`} loading="lazy" />
                <span className="small">
                  {m.kind === "video" ? "Video" : m.style_fit !== null ? `Fit ${m.style_fit}/10` : `Score ${m.score}`}
                </span>
              </button>
            ))}
          </div>
          <button
            className="good compact"
            disabled={photo === null}
            onClick={async () => {
              if (photo === null) return;
              await onAction(() => api.swapMedia(post.id, [photo]), "Photo swapped.");
              setSwapping(false);
            }}
          >
            Use this photo
          </button>
          <button className="danger compact" onClick={() => setSwapping(false)}>Cancel</button>
        </div>
      )}

      {canEdit(post.status) && <PublishDate post={post} onAction={onAction} />}
      {canEdit(post.status) && (first?.kind === "video" || first?.kind === "photo") && (
        <AudioPicker post={post} isPhoto={first?.kind === "photo"} onAction={onAction} />
      )}
      {canEdit(post.status) && (first?.kind === "video" || first?.kind === "photo") && (
        <VoiceOver post={post} isPhoto={first.kind === "photo"} video={video}
          onChanged={(done) => onAction(async () => {}, done)} />
      )}
      <footer className="actions">
        {canEdit(post.status) && !editing && (
          <button className="icon" aria-label="Edit" title="Edit" onClick={() => setEditing(true)}>
            <Pencil size={16} strokeWidth={2} aria-hidden="true" />
          </button>
        )}
        {canEdit(post.status) && (
          <VideoUpload post={post} onAttached={() => onAction(async () => {}, "Video attached.")} />
        )}
        {canEdit(post.status) && !swapping && <button onClick={() => setSwapping(true)}>Change photo</button>}
        {canApprove(post.status) && post.scheduled_at && (
          <button className="primary" onClick={() => onAction(() => api.approve(post.id), "Approved.")}>Approve</button>
        )}
        {canApprove(post.status) && !post.scheduled_at && (
          <span className="muted">Set a publish date to approve this post.</span>
        )}
        {!["scheduled", "published"].includes(post.status) && (
          <button
            className="danger"
            onClick={() => {
              if (window.confirm("Delete this post? It will be removed from the lists and will not go out."))
                void onAction(() => api.deletePost(post.id), "Deleted.");
            }}
          >
            Delete
          </button>
        )}
        {canSkip(post.status) && <button onClick={() => onAction(() => api.skip(post.id), "Skipped.")}>Skip</button>}
      </footer>
    </article>
  );
}

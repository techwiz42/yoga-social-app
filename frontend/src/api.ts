export type Role = "owner" | "instructor";

export interface Me {
  email: string;
  role: Role;
  posting_paused: boolean;
}

export interface AudioTrack {
  id: string;
  title: string;
  artist: string;
  preview_url: string;
  duration_seconds: number;
}

export interface Post {
  id: number;
  audio_title?: string | null;
  voiceover?: string | null;
  reel_from_photo?: boolean;
  audio_preview_url?: string | null;
  status: PostStatus;
  platforms: string[];
  scheduled_at: string | null;
  caption: string;
  hashtags: string[];
  media_ids: number[];
  // Kind of each attached item, keyed by id; includes hidden items such as reels.
  media_kinds?: Record<string, "photo" | "video">;
  flag_reason: string | null;
  batch: string | null;
  post_type: string | null;
  class_date: string | null;
  error: string | null;
}

export type PostStatus = "draft" | "approved" | "skipped" | "scheduled" | "published" | "failed" | "needs_human";

export interface ClassSetHit {
  id: number;
  title: string;
  reason: string;
  link: string;
}

export interface InboxItem {
  id: number;
  kind: string;
  source_ref: string;
  detail: string;
  created_at: string;
}

export interface MediaItem {
  id: number;
  kind: "photo" | "video";
  score: number | null;
  people_present: boolean;
  has_release: boolean;
  style_fit: number | null;
  notes: string | null;
}

export interface Settings {
  voice_guide: string;
  posting_paused: boolean;
  auto_approve_days: number;
}

export interface Health {
  posting_paused: boolean;
  last_publish_run: string | null;
  open_inbox_items: number;
  claude_tokens_today: number;
  errors_last_24h: number;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function uploadMedia(file: File): Promise<{ id: number; kind: string }> {
  const form = new FormData();
  form.append("file", file);
  const response = await fetch("/api/media/upload", {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-Studio-Client": "1" },
    body: form,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const data = await response.json();
      detail = typeof data.detail === "string" ? data.detail : detail;
    } catch {
      // keep the status text
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as { id: number; kind: string };
}

export async function uploadVoiceover(postId: number, recording: Blob): Promise<void> {
  const form = new FormData();
  form.append("file", recording, "voiceover");
  const response = await fetch(`/api/posts/${postId}/voiceover`, {
    method: "PUT",
    credentials: "same-origin",
    headers: { "X-Studio-Client": "1" },
    body: form,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const data = await response.json();
      detail = typeof data.detail === "string" ? data.detail : detail;
    } catch {
      // keep the status text
    }
    throw new ApiError(response.status, detail);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: {
      "X-Studio-Client": "1",
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const data = await response.json();
      detail = typeof data.detail === "string" ? data.detail : detail;
    } catch {
      // keep the status text
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

export const api = {
  me: () => request<Me>("GET", "/api/me"),
  posts: (month: string) => request<Post[]>("GET", `/api/posts?month=${encodeURIComponent(month)}`),
  approve: (id: number) => request<Post>("POST", `/api/posts/${id}/approve`),
  skip: (id: number) => request<Post>("POST", `/api/posts/${id}/skip`),
  editPost: (id: number, caption: string, hashtags: string[]) =>
    request<Post>("PATCH", `/api/posts/${id}`, { caption, hashtags }),
  approveMonth: (month: string) => request<{ approved: number }>("POST", "/api/posts/approve-month", { month }),
  swapMedia: (id: number, mediaIds: number[]) => request<Post>("PUT", `/api/posts/${id}/media`, { media_ids: mediaIds }),
  media: () => request<MediaItem[]>("GET", "/api/media"),
  setRelease: (id: number, released: boolean) =>
    request<{ id: number; has_release: boolean }>("POST", `/api/media/${id}/release`, { released }),
  login: (email: string, password: string) => request<Me>("POST", "/api/login", { email, password }),
  logout: () => request<{ signed_out: boolean }>("POST", "/api/logout"),
  instagramStatus: () => request<{ connected: boolean; username: string | null; token_expires_at: string | null; configured: boolean }>("GET", "/api/instagram/status"),
  learnStyle: () => request<{ posts_read: number; photos_read: number }>("POST", "/api/jobs/learn-style"),
  classSets: () => request<{ id: number; title: string; summary: string }[]>("GET", "/api/class-sets"),
  suggestedDates: () => request<string[]>("GET", "/api/class-posts/suggested-dates"),
  createTextPost: (body: { text: string; media_id: number; date: string; time: string }) =>
    request<Post>("POST", "/api/posts/from-text", body),
  createClassPost: (body: { class_set_ids: number[]; media_id: number; date: string; time: string }) =>
    request<Post>("POST", "/api/class-posts", body),
  searchAudio: (q: string) => request<AudioTrack[]>("GET", `/api/audio/search?q=${encodeURIComponent(q)}`),
  setAudio: (id: number, audio_id: string | null, title: string | null, preview_url: string | null = null,
    duration_seconds: number | null = null) =>
    request<Post>("PUT", `/api/posts/${id}/audio`, { audio_id, title, preview_url, duration_seconds }),
  deleteVoiceover: (id: number) => request<Post>("DELETE", `/api/posts/${id}/voiceover`),
  setPublishDate: (id: number, date: string, time: string) =>
    request<Post>("PUT", `/api/posts/${id}/publish-date`, { date, time }),
  deletePost: (id: number) => request<{ id: number; deleted: boolean }>("DELETE", `/api/posts/${id}`),
  deleteWaiting: (month: string) => request<{ deleted: number }>("POST", "/api/posts/delete-waiting", { month }),
  removeMedia: (id: number) => request<{ id: number; removed: boolean }>("DELETE", `/api/media/${id}`),
  createSinglePost: (body: { media_id: number; caption: string; hashtags: string[]; date: string; time: string }) =>
    request<Post>("POST", "/api/posts/single", body),
  searchPhotos: (intention: string, n: number) =>
    request<{ id: number; notes: string; reason: string }[]>("POST", "/api/photos/search", { intention, n }),
  searchClassSets: (intention: string, n: number) =>
    request<ClassSetHit[]>("POST", "/api/class-sets/search", { intention, n }),
  inbox: () => request<InboxItem[]>("GET", "/api/inbox"),
  resolve: (id: number) => request<{ id: number }>("POST", `/api/inbox/${id}/resolve`),
  settings: () => request<Settings>("GET", "/api/settings"),
  saveSettings: (body: Partial<Settings>) => request<Settings>("PUT", "/api/settings", body),
  health: () => request<Health>("GET", "/api/health"),
  runDraft: () => request<{ batch: string; created: number; flagged: number; already_drafted: boolean }>("POST", "/api/jobs/draft", {}),
  runPublish: () => request<unknown>("POST", "/api/jobs/publish"),
  runComments: () => request<unknown>("POST", "/api/jobs/comments"),
};

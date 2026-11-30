import type { Post, PostStatus } from "../api";

export const PACIFIC = "America/Los_Angeles";

export const STATUS_LABEL: Record<PostStatus, string> = {
  draft: "Waiting for you",
  approved: "Approved",
  skipped: "Skipped",
  scheduled: "Scheduled",
  published: "Published",
  failed: "Failed",
  needs_human: "Held for you",
};

export function canApprove(status: PostStatus): boolean {
  return status === "draft";
}

export function canSkip(status: PostStatus): boolean {
  return status === "draft" || status === "approved" || status === "needs_human";
}

export function canEdit(status: PostStatus): boolean {
  return status === "draft" || status === "approved" || status === "needs_human";
}

export interface DayGroup {
  day: string;
  posts: Post[];
}

export function groupByDay(posts: Post[], timeZone = PACIFIC): DayGroup[] {
  const groups = new Map<string, Post[]>();
  for (const post of posts) {
    const key = post.scheduled_at ? localDay(post.scheduled_at, timeZone) : "Unscheduled";
    groups.set(key, [...(groups.get(key) ?? []), post]);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => (a === "Unscheduled" ? 1 : b === "Unscheduled" ? -1 : a.localeCompare(b)))
    .map(([day, items]) => ({ day, posts: items }));
}

/** The server sends UTC times without a zone marker; read them as UTC, whatever the browser's own zone is. */
function asInstant(iso: string): Date {
  return new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
}

export function localDay(iso: string, timeZone = PACIFIC): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(asInstant(iso));
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

export function localTime(iso: string, timeZone = PACIFIC): string {
  return new Intl.DateTimeFormat("en-US", { timeZone, hour: "numeric", minute: "2-digit" }).format(asInstant(iso));
}

export function parseHashtags(text: string): string[] {
  return text
    .split(/[\s,]+/)
    .map((tag) => tag.replace(/^#/, "").trim())
    .filter((tag) => tag.length > 0);
}

export function formatHashtags(tags: string[]): string {
  return tags.map((tag) => `#${tag}`).join(" ");
}

export function currentMonthKey(now: Date, timeZone = PACIFIC): string {
  return localDay(now.toISOString(), timeZone).slice(0, 7);
}

/** The stored publish time (UTC, sent without a zone marker) as Pacific date and time for the inputs. */
export function pacificParts(iso: string): { date: string; time: string } {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: PACIFIC, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(asInstant(iso));
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return { date: `${get("year")}-${get("month")}-${get("day")}`, time: `${get("hour")}:${get("minute")}` };
}

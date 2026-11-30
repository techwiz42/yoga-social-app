import { describe, expect, it } from "vitest";
import type { Post } from "../api";
import {
  canApprove,
  canEdit,
  canSkip,
  currentMonthKey,
  formatHashtags,
  groupByDay,
  localDay,
  localTime,
  parseHashtags,
} from "./posts";

function post(id: number, scheduled_at: string | null, status: Post["status"] = "draft"): Post {
  return {
    id, status, platforms: ["instagram"], scheduled_at, caption: "x", hashtags: [], media_ids: [1],
    flag_reason: null, batch: "2026-12", post_type: null, class_date: null, error: null,
  };
}

describe("what the instructor can do with a post", () => {
  it("only a draft can be approved", () => {
    expect(canApprove("draft")).toBe(true);
    expect(canApprove("approved")).toBe(false);
    expect(canApprove("needs_human")).toBe(false);
  });

  it("a published post can be neither skipped nor edited", () => {
    expect(canSkip("published")).toBe(false);
    expect(canEdit("published")).toBe(false);
  });

  it("a held post can be edited and skipped but not approved as is", () => {
    expect(canEdit("needs_human")).toBe(true);
    expect(canSkip("needs_human")).toBe(true);
    expect(canApprove("needs_human")).toBe(false);
  });
});

describe("grouping by day in Pacific time", () => {
  it("groups posts by their local day and sorts the days", () => {
    const groups = groupByDay([
      post(1, "2026-12-03T01:00:00Z"),
      post(2, "2026-12-02T18:00:00Z"),
      post(3, "2026-12-03T17:00:00Z"),
    ]);
    expect(groups.map((g) => g.day)).toEqual(["2026-12-02", "2026-12-03"]);
    expect(groups[0].posts.map((p) => p.id)).toEqual([1, 2]);
    expect(groups[1].posts.map((p) => p.id)).toEqual([3]);
  });

  it("uses Pacific time, so a late-evening UTC time falls on the previous local day", () => {
    expect(localDay("2026-12-03T01:00:00Z")).toBe("2026-12-02");
  });

  it("puts unscheduled posts last", () => {
    const groups = groupByDay([post(1, null), post(2, "2026-12-02T18:00:00Z")]);
    expect(groups.map((g) => g.day)).toEqual(["2026-12-02", "Unscheduled"]);
  });

  it("formats a time in Pacific", () => {
    expect(localTime("2026-12-03T02:30:00Z")).toBe("6:30 PM");
  });
});

describe("hashtags", () => {
  it("accepts commas, spaces, and leading hashes", () => {
    expect(parseHashtags("#yoga, calm  #flow")).toEqual(["yoga", "calm", "flow"]);
  });

  it("writes them back with hashes", () => {
    expect(formatHashtags(["yoga", "calm"])).toBe("#yoga #calm");
  });

  it("ignores empty entries", () => {
    expect(parseHashtags(" , # ")).toEqual([]);
  });
});

describe("the month being reviewed", () => {
  it("is the Pacific calendar month of the given moment", () => {
    expect(currentMonthKey(new Date("2026-12-01T06:00:00Z"))).toBe("2026-11");
    expect(currentMonthKey(new Date("2026-12-01T20:00:00Z"))).toBe("2026-12");
  });
});

describe("times the server sends without a zone", () => {
  it("are read as UTC, so a 6 PM Pacific post is on the right day and hour", () => {
    expect(localDay("2026-12-03T02:00:00")).toBe("2026-12-02");
    expect(localTime("2026-12-03T02:00:00")).toBe("6:00 PM");
  });
});

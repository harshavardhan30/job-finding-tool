import { afterEach, describe, expect, it, vi } from "vitest";
import { buildRecommendationsUrl, fetchRecommendations } from "./api";
import { componentRows, labelText, limitChips, MIN_SCORE_OPTIONS } from "./recommend";
import type { Match } from "./types";

const match: Match = {
  score: 82,
  label: "strong",
  components: {
    skills: { score: 0.5, note: "2 of 4 required skills" },
    role: { score: 1, note: "Title fits 'Python Developer'" },
    salary: { score: null, note: null },
    location: { score: 0.8, note: "Remote" },
  },
  matched_skills: ["Python"],
  missing_skills: [],
  missing_preferred_skills: [],
  blockers: [],
  explanation: "Strong match",
};

describe("buildRecommendationsUrl", () => {
  it("omits min_score when it is 0 and always sends sort/paging", () => {
    expect(buildRecommendationsUrl({ minScore: 0, sort: "score" })).toBe(
      "/api/v1/recommendations?sort=score&limit=20&offset=0",
    );
  });
  it("includes min_score, sort and offset", () => {
    expect(buildRecommendationsUrl({ minScore: 60, sort: "newest" }, 40, 10)).toBe(
      "/api/v1/recommendations?min_score=60&sort=newest&limit=10&offset=40",
    );
  });
});

describe("componentRows", () => {
  it("orders dimensions, rounds to percent and keeps unknown as null", () => {
    const rows = componentRows(match);
    expect(rows.map((r) => r.label)).toEqual(["Role", "Skills", "Location", "Salary"]);
    expect(rows.map((r) => r.percent)).toEqual([100, 50, 80, null]);
    expect(rows[1].note).toBe("2 of 4 required skills");
  });
});

describe("helpers", () => {
  it("labels", () => {
    expect(labelText("weak")).toBe("Weak match");
    expect(labelText("strong")).toBe("Strong match");
  });
  it("limitChips reports hidden count", () => {
    expect(limitChips(["a", "b", "c"], 2)).toEqual({ shown: ["a", "b"], hidden: 1 });
    expect(limitChips(["a"], 2)).toEqual({ shown: ["a"], hidden: 0 });
  });
  it("min score options start at any", () => {
    expect(MIN_SCORE_OPTIONS[0].value).toBe(0);
  });
});

describe("fetchRecommendations", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("requests the endpoint and returns the parsed body", async () => {
    const body = { total: 0, limit: 20, offset: 0, profile_empty: true, items: [] };
    const fn = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => body });
    vi.stubGlobal("fetch", fn);
    const result = await fetchRecommendations({ minScore: 45, sort: "score" }, 0);
    expect(fn.mock.calls[0][0]).toBe("/api/v1/recommendations?min_score=45&sort=score&limit=20&offset=0");
    expect(result.profile_empty).toBe(true);
  });

  it("surfaces backend errors", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: false, status: 500, json: async () => ({ detail: "boom" }) }),
    );
    await expect(fetchRecommendations({ minScore: 0, sort: "score" }, 0)).rejects.toThrow(
      "Backend returned 500: boom",
    );
  });
});
